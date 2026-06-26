from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
import math
import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import GeoLBSCluster, LocalPOIAsset, LocalTask, utc_now
from app.utils.poi_deploy_pool import filter_deployable_pois
from app.utils.poi_filter import distance_meters, parse_location


CLUSTER_COOLDOWN_HOURS = 48
MAX_POIS_PER_CLUSTER = 50
MIN_POIS_PER_CLUSTER = 3
GRID_SIZE_KM = 3.0

TYPE_BUCKET_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mall", ("商场", "购物", "广场", "商业", "百货", "金街", "步行街")),
    ("metro", ("地铁", "车站", "高铁", "火车站", "客运", "交通")),
    ("office", ("写字楼", "大厦", "中心", "产业园", "科技园", "商务", "办公")),
    ("residence", ("小区", "花园", "公馆", "府", "苑", "城", "家园", "社区")),
    ("hospital", ("医院", "门诊", "诊所", "卫生")),
    ("school", ("学校", "大学", "学院", "幼儿园", "中学", "小学")),
    ("park", ("公园", "景区", "广场", "体育", "文体")),
    ("parking", ("停车", "停车场")),
)

CLUSTER_NAME_STOPWORDS = (
    "停车场",
    "地下停车场",
    "入口",
    "出口",
    "东门",
    "西门",
    "南门",
    "北门",
    "店",
)

LIFE_CIRCLE_KEYWORDS = (
    "万达",
    "宝龙",
    "吾悦",
    "苏宁",
    "金鹰",
    "大润发",
    "高铁",
    "火车站",
    "汽车站",
    "CBD",
    "医院",
    "学校",
    "大学",
    "产业园",
    "科技园",
    "公园",
    "新城",
)


def build_lbs_clusters(raw_records: list[dict[str, Any]], *, city: str, zone_tag: str) -> list[dict[str, Any]]:
    normalized = [record for record in raw_records if parse_location(str(record.get("location") or "")) is not None]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in normalized:
        grouped[_cluster_key(record)].append(record)

    clusters: list[dict[str, Any]] = []
    for index, records in enumerate(grouped.values(), start=1):
        selected_records = _select_cluster_pois(records)
        if len(selected_records) < MIN_POIS_PER_CLUSTER and len(records) >= MIN_POIS_PER_CLUSTER:
            selected_records = records[:MIN_POIS_PER_CLUSTER]
        if not selected_records:
            continue
        cluster_name = _cluster_name(selected_records, fallback=f"{zone_tag}生活圈{index:02d}")
        cluster_key = _stable_cluster_key(city=city, zone_tag=zone_tag, name=cluster_name, records=selected_records)
        clusters.append(
            {
                "cluster_key": cluster_key,
                "name": cluster_name,
                "city": city,
                "zone_tag": zone_tag,
                "center_location": _center_location(selected_records),
                "bounds": _bounds(selected_records),
                "type_mix": dict(Counter(_poi_type_bucket(record) for record in selected_records)),
                "heat_score": min(100, len(records) * 4 + len({str(item.get("source_round") or "") for item in records}) * 3),
                "poi_count": len(selected_records),
                "deployable_count": len(selected_records),
                "poi_list": selected_records,
            }
        )
    return sorted(clusters, key=lambda item: (-int(item["heat_score"]), str(item["name"])))


def persist_lbs_clusters(
    db: Session,
    *,
    license_id: int | None,
    city: str,
    zone_tag: str,
    clusters: list[dict[str, Any]],
) -> dict[str, int]:
    existing_clusters = {
        cluster.cluster_key: cluster
        for cluster in db.scalars(
            select(GeoLBSCluster).where(
                GeoLBSCluster.license_id == license_id,
                GeoLBSCluster.city == city,
                GeoLBSCluster.zone_tag == zone_tag,
            )
        )
    }
    saved_clusters = 0
    linked_pois = 0
    now = utc_now()

    for cluster_data in clusters:
        cluster_key = str(cluster_data["cluster_key"])
        cluster = existing_clusters.get(cluster_key)
        if cluster is None:
            cluster = GeoLBSCluster(
                license_id=license_id,
                city=city,
                zone_tag=zone_tag,
                cluster_key=cluster_key,
                name=str(cluster_data["name"]),
            )
            db.add(cluster)
            db.flush()
            existing_clusters[cluster_key] = cluster
        cluster.name = str(cluster_data["name"])
        cluster.center_location = str(cluster_data.get("center_location") or "") or None
        cluster.bounds = dict(cluster_data.get("bounds") or {})
        cluster.type_mix = dict(cluster_data.get("type_mix") or {})
        cluster.raw_payload = {
            "grid_size_km": GRID_SIZE_KM,
            "selection_rule": "cluster_then_type_diversity",
        }
        cluster.poi_count = int(cluster_data.get("poi_count") or 0)
        cluster.deployable_count = int(cluster_data.get("deployable_count") or 0)
        cluster.heat_score = int(cluster_data.get("heat_score") or 0)
        cluster.status = "active"
        cluster.last_scanned_at = now
        saved_clusters += 1

        poi_names = {str(item.get("name") or "") for item in cluster_data.get("poi_list") or [] if item.get("name")}
        if poi_names:
            for asset in db.scalars(
                select(LocalPOIAsset).where(
                    LocalPOIAsset.license_id == license_id,
                    LocalPOIAsset.city == city,
                    LocalPOIAsset.zone_tag == zone_tag,
                    LocalPOIAsset.name.in_(poi_names),
                )
            ):
                asset.cluster_id = cluster.id
                payload = dict(asset.raw_payload or {})
                payload["cluster_id"] = cluster.id
                payload["cluster_key"] = cluster.cluster_key
                payload["cluster_name"] = cluster.name
                payload["poi_type_bucket"] = _poi_type_bucket(payload)
                asset.raw_payload = payload
                linked_pois += 1

    return {"cluster_count": saved_clusters, "linked_poi_count": linked_pois}


def build_lbs_asset_summary(db: Session, *, license_id: int | None, city: str, zone_tag: str) -> dict[str, Any]:
    clusters = list(
        db.scalars(
            select(GeoLBSCluster)
            .where(
                GeoLBSCluster.license_id == license_id,
                GeoLBSCluster.city == city,
                GeoLBSCluster.zone_tag == zone_tag,
            )
            .order_by(GeoLBSCluster.heat_score.desc(), GeoLBSCluster.id.asc())
        )
    )
    poi_count = int(
        db.scalar(
            select(func.count())
            .select_from(LocalPOIAsset)
            .where(
                LocalPOIAsset.license_id == license_id,
                LocalPOIAsset.city == city,
                LocalPOIAsset.zone_tag == zone_tag,
            )
        )
        or 0
    )
    now = utc_now()
    cooldown_count = len([cluster for cluster in clusters if cluster.cooldown_until and cluster.cooldown_until > now])
    deployable_count = sum(cluster.deployable_count for cluster in clusters if not cluster.cooldown_until or cluster.cooldown_until <= now)
    return {
        "city": city,
        "zone_tag": zone_tag,
        "cluster_count": len(clusters),
        "completed_cluster_count": len([cluster for cluster in clusters if cluster.deployable_count > 0]),
        "asset_count": poi_count,
        "deployable_count": deployable_count,
        "cooldown_count": cooldown_count,
        "quality_score": _quality_score(clusters, poi_count=poi_count, cooldown_count=cooldown_count),
        "clusters": [_cluster_to_dict(cluster) for cluster in clusters],
    }


def choose_lbs_candidate_for_task(
    db: Session,
    *,
    license_id: int | None,
    account_id: int | None,
    city: str,
    zone_tag: str,
) -> dict[str, Any] | None:
    now = utc_now()
    clusters = list(
        db.scalars(
            select(GeoLBSCluster)
            .where(
                GeoLBSCluster.license_id == license_id,
                GeoLBSCluster.city == city,
                GeoLBSCluster.zone_tag == zone_tag,
                GeoLBSCluster.status == "active",
            )
            .order_by(GeoLBSCluster.cooldown_until.asc().nullsfirst(), GeoLBSCluster.usage_count.asc(), GeoLBSCluster.heat_score.desc())
        )
    )
    for cluster in clusters:
        if cluster.cooldown_until is not None and cluster.cooldown_until > now:
            continue
        candidate = _choose_poi_in_cluster(db, license_id=license_id, cluster=cluster)
        if candidate is None:
            continue
        cluster.usage_count += 1
        cluster.last_used_at = now
        cluster.cooldown_until = now + timedelta(hours=CLUSTER_COOLDOWN_HOURS)
        candidate.usage_count += 1
        candidate.last_used_at = now
        return _asset_to_candidate(candidate, cluster=cluster, dispatch_strategy="cluster_rotation")
    return None


def mark_cluster_publish_result(db: Session, task: LocalTask, *, success: bool) -> None:
    payload = dict(task.target_poi_payload or {})
    cluster_id = payload.get("cluster_id")
    if not cluster_id:
        return
    cluster = db.get(GeoLBSCluster, int(cluster_id))
    if cluster is None:
        return
    if success:
        cluster.mount_success_count += 1
        cluster.video_success_count += 1
    else:
        cluster.mount_failure_count += 1


def _choose_poi_in_cluster(db: Session, *, license_id: int | None, cluster: GeoLBSCluster) -> LocalPOIAsset | None:
    records = list(
        db.scalars(
            select(LocalPOIAsset)
            .where(
                LocalPOIAsset.license_id == license_id,
                LocalPOIAsset.cluster_id == cluster.id,
            )
            .order_by(LocalPOIAsset.usage_count.asc(), LocalPOIAsset.last_used_at.asc().nullsfirst(), LocalPOIAsset.id.asc())
        )
    )
    if not records:
        return None
    deployable_records = filter_deployable_pois([_asset_record(asset) for asset in records], min_spacing_meters=300)
    deployable_names = {str(item.get("name") or "") for item in deployable_records}
    for asset in records:
        if asset.name in deployable_names:
            return asset
    return records[0]


def _asset_record(asset: LocalPOIAsset) -> dict[str, Any]:
    return {
        "id": asset.poi_id or str(asset.id),
        "name": asset.name,
        "address": asset.address or "",
        "location": asset.location or "",
        "city": asset.city,
        "zone_tag": asset.zone_tag,
    }


def _asset_to_candidate(asset: LocalPOIAsset, *, cluster: GeoLBSCluster, dispatch_strategy: str) -> dict[str, Any]:
    payload = dict(asset.raw_payload or {})
    payload.update(_asset_record(asset))
    payload.update(
        {
            "cluster_id": cluster.id,
            "cluster_key": cluster.cluster_key,
            "cluster_name": cluster.name,
            "cluster_cooldown_hours": CLUSTER_COOLDOWN_HOURS,
            "dispatch_strategy": dispatch_strategy,
        }
    )
    return payload


def _cluster_to_dict(cluster: GeoLBSCluster) -> dict[str, Any]:
    success_total = cluster.mount_success_count + cluster.mount_failure_count
    success_rate = round(cluster.mount_success_count / success_total, 4) if success_total else 0.0
    return {
        "id": cluster.id,
        "cluster_key": cluster.cluster_key,
        "name": cluster.name,
        "city": cluster.city,
        "zone_tag": cluster.zone_tag,
        "center_location": cluster.center_location,
        "bounds": dict(cluster.bounds or {}),
        "type_mix": dict(cluster.type_mix or {}),
        "poi_count": cluster.poi_count,
        "deployable_count": cluster.deployable_count,
        "heat_score": cluster.heat_score,
        "status": cluster.status,
        "last_scanned_at": cluster.last_scanned_at,
        "last_used_at": cluster.last_used_at,
        "cooldown_until": cluster.cooldown_until,
        "usage_count": cluster.usage_count,
        "mount_success_rate": success_rate,
    }


def _select_cluster_pois(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in sorted(records, key=_poi_quality_sort_key):
        by_type[_poi_type_bucket(record)].append(record)

    while len(selected) < MAX_POIS_PER_CLUSTER and by_type:
        progressed = False
        for bucket in list(by_type):
            bucket_records = by_type[bucket]
            if not bucket_records:
                by_type.pop(bucket, None)
                continue
            candidate = bucket_records.pop(0)
            if _is_cluster_similar_duplicate(candidate, selected):
                continue
            selected.append(candidate)
            progressed = True
            if len(selected) >= MAX_POIS_PER_CLUSTER:
                break
        if not progressed:
            break
    return selected


def _cluster_key(record: dict[str, Any]) -> str:
    seed = _life_circle_seed(record)
    if seed:
        return f"circle:{seed}"
    location = parse_location(str(record.get("location") or ""))
    if location is None:
        return "unknown"
    lng, lat = location
    lat_bucket = math.floor(lat / (GRID_SIZE_KM / 111.32))
    lng_bucket = math.floor(lng / (GRID_SIZE_KM / max(1.0, 111.32 * math.cos(math.radians(lat)))))
    return f"grid:{lng_bucket}:{lat_bucket}"


def _life_circle_seed(record: dict[str, Any]) -> str:
    text = f"{record.get('parent_name') or ''} {record.get('name') or ''} {record.get('address') or ''}"
    for keyword in LIFE_CIRCLE_KEYWORDS:
        if keyword in text:
            return keyword
    cleaned = _clean_cluster_seed(str(record.get("parent_name") or record.get("name") or ""))
    if len(cleaned) >= 2 and any(word in text for word in ("广场", "中心", "大厦", "花园", "公馆", "小区")):
        return cleaned[:6]
    return ""


def _stable_cluster_key(*, city: str, zone_tag: str, name: str, records: list[dict[str, Any]]) -> str:
    seed = _clean_cluster_seed(name) or _cluster_key(records[0])
    return re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff_-]+", "_", f"{city}_{zone_tag}_{seed}")[:96]


def _clean_cluster_seed(name: str) -> str:
    cleaned = str(name or "").strip()
    for word in CLUSTER_NAME_STOPWORDS:
        cleaned = cleaned.replace(word, "")
    cleaned = re.sub(r"[\s·\-_/（）()]+", "", cleaned)
    if len(cleaned) > 10:
        cleaned = cleaned[:10]
    return cleaned


def _cluster_name(records: list[dict[str, Any]], *, fallback: str) -> str:
    names = [str(item.get("parent_name") or item.get("name") or "").strip() for item in records]
    cleaned_names = [_clean_cluster_seed(name) for name in names if _clean_cluster_seed(name)]
    if not cleaned_names:
        return fallback
    seed = Counter(cleaned_names).most_common(1)[0][0]
    suffix = "生活圈"
    if any(_poi_type_bucket(record) == "metro" for record in records):
        suffix = "交通圈"
    elif any(_poi_type_bucket(record) == "hospital" for record in records):
        suffix = "医疗圈"
    elif any(_poi_type_bucket(record) == "residence" for record in records):
        suffix = "居住圈"
    return f"{seed}{suffix}"


def _poi_type_bucket(record: dict[str, Any]) -> str:
    text = f"{record.get('type') or ''} {record.get('name') or ''} {record.get('address') or ''}"
    for bucket, keywords in TYPE_BUCKET_KEYWORDS:
        if any(keyword in text for keyword in keywords):
            return bucket
    return "other"


def _poi_quality_sort_key(record: dict[str, Any]) -> tuple[int, int, str]:
    bucket = _poi_type_bucket(record)
    bucket_rank = 0 if bucket in {"mall", "metro", "office", "residence", "hospital", "school"} else 1
    name = str(record.get("name") or "")
    fine_grained_penalty = 1 if any(word in name for word in CLUSTER_NAME_STOPWORDS) else 0
    return (bucket_rank, fine_grained_penalty, name)


def _is_cluster_similar_duplicate(candidate: dict[str, Any], selected: list[dict[str, Any]]) -> bool:
    candidate_seed = _clean_cluster_seed(str(candidate.get("name") or ""))
    candidate_type = _poi_type_bucket(candidate)
    candidate_location = str(candidate.get("location") or "")
    for record in selected:
        if candidate_seed and candidate_seed == _clean_cluster_seed(str(record.get("name") or "")):
            return True
        if candidate_type == _poi_type_bucket(record):
            distance = distance_meters(candidate_location, str(record.get("location") or ""))
            if distance is not None and distance < 250:
                return True
    return False


def _center_location(records: list[dict[str, Any]]) -> str | None:
    points = [parse_location(str(record.get("location") or "")) for record in records]
    valid_points = [point for point in points if point is not None]
    if not valid_points:
        return None
    lng = sum(point[0] for point in valid_points) / len(valid_points)
    lat = sum(point[1] for point in valid_points) / len(valid_points)
    return f"{lng:.6f},{lat:.6f}"


def _bounds(records: list[dict[str, Any]]) -> dict[str, float]:
    points = [parse_location(str(record.get("location") or "")) for record in records]
    valid_points = [point for point in points if point is not None]
    if not valid_points:
        return {}
    lng_values = [point[0] for point in valid_points]
    lat_values = [point[1] for point in valid_points]
    return {
        "min_lng": min(lng_values),
        "max_lng": max(lng_values),
        "min_lat": min(lat_values),
        "max_lat": max(lat_values),
    }


def _quality_score(clusters: list[GeoLBSCluster], *, poi_count: int, cooldown_count: int) -> int:
    cluster_score = min(40, len(clusters) * 5)
    poi_score = min(30, poi_count // 8)
    diversity = len({key for cluster in clusters for key in (cluster.type_mix or {}).keys()})
    diversity_score = min(20, diversity * 3)
    cooldown_penalty = min(20, cooldown_count * 2)
    return max(0, min(100, cluster_score + poi_score + diversity_score - cooldown_penalty))
