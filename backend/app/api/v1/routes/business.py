from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import DBSession, OptionalCurrentLicense
from app.db.session import MasterSessionLocal, get_session_factory_for_license
from app.models import (
    GeoLBSCluster,
    LocalPOIAsset,
    LicenseCode,
    POIScanJob,
    POI_SCAN_JOB_STATUS_FAILED,
    POI_SCAN_JOB_STATUS_QUEUED,
    POI_SCAN_JOB_STATUS_RUNNING,
    POI_SCAN_JOB_STATUS_SUCCEEDED,
    SocialAccount,
)
from app.schemas.business_poi import (
    BusinessPOIFetchRequest,
    BusinessPOIFetchResponse,
    BusinessPOIScanJobCreateResponse,
    BusinessPOIScanJobStatusResponse,
    CityDeployPlanRequest,
    CityDeployPlanResponse,
    POIAssetDeleteResponse,
    POIAssetItem,
    POIAssetListResponse,
    POIAssetZoneOption,
)
from app.services import AmapPOIService, POIServiceConfigurationError, POIServiceError
from app.services.geo_lbs_asset_pool import build_lbs_asset_summary, build_lbs_clusters, persist_lbs_clusters
from app.utils.poi_deploy_pool import DEFAULT_MIN_POI_SPACING_METERS, filter_deployable_pois, mark_deployable_pois
from app.utils.poi_filter import dedupe_poi_records, normalize_poi_record


router = APIRouter(prefix="/business", tags=["business"])
logger = logging.getLogger(__name__)
amap_poi_service = AmapPOIService()
poi_scan_tasks: set[asyncio.Task[None]] = set()
ZONE_DEPLOYABLE_TARGET = 150
MIN_RECOMMENDED_ZONE_BATCHES = 6
MAX_RECOMMENDED_ZONE_BATCHES = 25


def _asset_to_poi_record(asset: LocalPOIAsset) -> dict:
    raw_payload = dict(asset.raw_payload or {})
    source_batch = _record_source_batch(raw_payload, fallback=getattr(asset, "source_batch", 1))
    batch_label = str(getattr(asset, "batch_label", "") or raw_payload.get("batch_label") or _build_batch_label(asset.zone_tag, source_batch))
    raw_payload["asset_id"] = asset.id
    raw_payload.setdefault("id", asset.poi_id)
    raw_payload.setdefault("poi_id", asset.poi_id)
    raw_payload.setdefault("raw_name", raw_payload.get("raw_name") or asset.name)
    raw_payload["name"] = asset.name
    raw_payload["location"] = asset.location or raw_payload.get("location") or ""
    raw_payload["type"] = asset.poi_type or raw_payload.get("type") or ""
    raw_payload["city"] = asset.city
    raw_payload["zone_tag"] = asset.zone_tag
    raw_payload["cluster_id"] = asset.cluster_id
    raw_payload["usage_count"] = getattr(asset, "usage_count", 0)
    raw_payload["source_batch"] = source_batch
    raw_payload["batch_label"] = batch_label
    return raw_payload


def _build_batch_label(zone_tag: str, source_batch: int) -> str:
    return f"{zone_tag}第{source_batch}轮"


def _record_source_batch(record: dict, *, fallback: int = 1) -> int:
    try:
        return max(1, int(record.get("source_batch") or fallback or 1))
    except (TypeError, ValueError):
        return 1


def _next_source_batch(existing_records: list[dict]) -> int:
    source_batches: list[int] = []
    for record in existing_records:
        try:
            source_batches.append(int(record.get("source_batch") or 0))
        except (TypeError, ValueError):
            continue
    return (max(source_batches) if source_batches else 0) + 1


def _completed_batch_summary(records: list[dict]) -> tuple[int, int]:
    batches = {
        _record_source_batch(record)
        for record in records
        if _record_source_batch(record) > 0
    }
    if not batches:
        return 0, 0
    return len(batches), max(batches)


def _coverage_progress_stats(
    *,
    total_grid_centers: int,
    completed_batches: int,
    per_batch_centers: int,
    fallback_total_batches: int = 0,
) -> dict[str, int | float]:
    total_grid_centers = max(0, int(total_grid_centers or 0))
    completed_batches = max(0, int(completed_batches or 0))
    per_batch_centers = max(1, int(per_batch_centers or 1))
    fallback_total_batches = max(0, int(fallback_total_batches or 0))
    if total_grid_centers > 0:
        completed_grid_centers = min(total_grid_centers, completed_batches * per_batch_centers)
        coverage_rate = round(completed_grid_centers / total_grid_centers, 4)
    else:
        completed_grid_centers = completed_batches
        denominator = max(1, fallback_total_batches)
        coverage_rate = round(min(1.0, completed_batches / denominator), 4)
    return {
        "total_grid_centers": total_grid_centers,
        "completed_grid_centers": completed_grid_centers,
        "coverage_rate": coverage_rate,
    }


def _build_zone_batch_stats(
    *,
    zone_tag: str,
    source_batch: int,
    existing_records: list[dict],
    new_records: list[dict],
) -> dict[str, int | str]:
    zone_records = existing_records + new_records
    completed_batch_ids = {
        _record_source_batch(record)
        for record in zone_records
        if _record_source_batch(record) > 0
    }
    completed_batch_ids.add(source_batch)
    completed_batches = len(completed_batch_ids)
    _, deployable_count = mark_deployable_pois(
        zone_records,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
    )
    recommended_total_batches = max(MIN_RECOMMENDED_ZONE_BATCHES, source_batch)
    if deployable_count < ZONE_DEPLOYABLE_TARGET:
        recommended_total_batches = max(recommended_total_batches, min(MAX_RECOMMENDED_ZONE_BATCHES, source_batch + 1))
    recommended_total_batches = min(MAX_RECOMMENDED_ZONE_BATCHES, recommended_total_batches)
    remaining_batches = max(0, recommended_total_batches - completed_batches)
    coverage_status = "ready" if deployable_count >= ZONE_DEPLOYABLE_TARGET else "scanning"
    if coverage_status != "ready" and remaining_batches == 0:
        coverage_status = "needs_more_sampling"
    return {
        "source_batch": source_batch,
        "batch_label": _build_batch_label(zone_tag, source_batch),
        "completed_batches": completed_batches,
        "recommended_total_batches": recommended_total_batches,
        "remaining_batches": remaining_batches,
        "coverage_status": coverage_status,
        "zone_asset_count": len(zone_records),
        "zone_deployable_count": deployable_count,
    }


def _attach_batch_label(item: dict, *, zone_tag: str, source_batch: int) -> dict:
    payload = dict(item)
    payload["source_batch"] = source_batch
    payload["batch_label"] = _build_batch_label(zone_tag, source_batch)
    return payload


def _normalize_new_poi_batch(
    raw_items: list[dict],
    *,
    existing_records: list[dict],
    city: str,
    zone_tag: str,
    source_batch: int,
) -> list[dict]:
    normalized = [
        item
        for raw_item in raw_items
        if (
            item := normalize_poi_record(
                raw_item,
                city=city,
                zone_tag=zone_tag,
                source_batch=source_batch,
            )
        )
        is not None
    ]
    return dedupe_poi_records(
        normalized,
        existing_records=existing_records,
        city=city,
        zone_tag=zone_tag,
    )


def _normalize_new_poi_batch_with_stats(
    raw_items: list[dict],
    *,
    existing_records: list[dict],
    city: str,
    zone_tag: str,
    source_batch: int,
) -> tuple[list[dict], dict[str, int]]:
    normalized = [
        item
        for raw_item in raw_items
        if (
            item := normalize_poi_record(
                raw_item,
                city=city,
                zone_tag=zone_tag,
                source_batch=source_batch,
            )
        )
        is not None
    ]
    deduped = dedupe_poi_records(
        normalized,
        existing_records=existing_records,
        city=city,
        zone_tag=zone_tag,
    )
    return deduped, _build_poi_cleaning_stats(
        raw_count=len(raw_items),
        normalized_records=normalized,
        deduped_records=deduped,
        existing_records=existing_records,
        city=city,
        zone_tag=zone_tag,
    )


def _filter_new_deployable_records(new_records: list[dict], existing_records: list[dict]) -> list[dict]:
    deployable_pool = filter_deployable_pois(
        existing_records + new_records,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
    )
    existing_keys = {_poi_spacing_key(record) for record in existing_records}
    deployable_keys = {_poi_spacing_key(record) for record in deployable_pool}
    return [record for record in new_records if _poi_spacing_key(record) in deployable_keys and _poi_spacing_key(record) not in existing_keys]


def _poi_spacing_key(record: dict) -> str:
    return "|".join(
        [
            str(record.get("asset_id") or record.get("id") or record.get("poi_id") or ""),
            str(record.get("name") or record.get("parent_name") or ""),
            str(record.get("location") or ""),
        ]
    )

def _build_poi_cleaning_stats(
    *,
    raw_count: int,
    normalized_records: list[dict],
    deduped_records: list[dict],
    existing_records: list[dict],
    city: str,
    zone_tag: str,
) -> dict[str, int]:
    existing_normalized = [
        item
        for record in existing_records
        if (item := normalize_poi_record(record, city=city, zone_tag=zone_tag)) is not None
    ]
    existing_prefixes = {str(item.get("prefix_key") or "") for item in existing_normalized if item.get("prefix_key")}
    seen_prefixes: set[str] = set()
    prefix_dedupe_count = 0
    for item in normalized_records:
        prefix_key = str(item.get("prefix_key") or "")
        if not prefix_key:
            continue
        if prefix_key in existing_prefixes or prefix_key in seen_prefixes:
            prefix_dedupe_count += 1
        seen_prefixes.add(prefix_key)

    cleaned_count = len(normalized_records)
    final_parent_count = len(deduped_records)
    return {
        "raw_count": raw_count,
        "cleaned_count": cleaned_count,
        "duplicate_removed_count": max(0, cleaned_count - final_parent_count),
        "prefix_dedupe_count": prefix_dedupe_count,
        "fine_grained_removed_count": max(0, raw_count - cleaned_count),
        "final_parent_count": final_parent_count,
    }


def _filter_response_zone_items(
    raw_items: list[dict],
    *,
    allowed_parent_names: set[str],
    city: str,
    zone_tag: str,
    source_batch: int,
) -> list[dict]:
    normalized = _normalize_new_poi_batch(
        raw_items,
        existing_records=[],
        city=city,
        zone_tag=zone_tag,
        source_batch=source_batch,
    )
    return [
        _attach_batch_label(item, zone_tag=zone_tag, source_batch=source_batch)
        for item in normalized
        if item.get("parent_name") in allowed_parent_names
    ]


def _apply_poi_license_filter(statement, current_license: OptionalCurrentLicense):
    if current_license:
        return statement.where(LocalPOIAsset.license_id == current_license.id)
    return statement.where(LocalPOIAsset.license_id.is_(None))


def _apply_account_license_filter(statement, current_license: OptionalCurrentLicense):
    if current_license:
        return statement.where(SocialAccount.license_id == current_license.id)
    return statement.where(SocialAccount.license_id.is_(None))


def _remove_poi_data_from_accounts(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    *,
    city: str,
    zone_tag: str,
    poi_id: str | None = None,
    name: str | None = None,
) -> None:
    statement = select(SocialAccount).where(
        SocialAccount.target_city == city,
        SocialAccount.area_keyword == zone_tag,
    )
    statement = _apply_account_license_filter(statement, current_license)
    for account in db.scalars(statement):
        filtered = []
        for item in account.poi_data or []:
            if str(item.get("city") or city) != city or str(item.get("zone_tag") or zone_tag) != zone_tag:
                filtered.append(item)
                continue
            if poi_id is None and name is None:
                continue
            if poi_id and str(item.get("poi_id") or item.get("id") or "") == poi_id:
                continue
            if name and str(item.get("parent_name") or item.get("name") or "") == name:
                continue
            filtered.append(item)
        account.poi_data = filtered


@router.get("/poi/assets", response_model=POIAssetListResponse)
def list_business_poi_assets(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    city: str | None = Query(default=None),
    zone_tag: str | None = Query(default=None),
) -> POIAssetListResponse:
    zone_statement = select(LocalPOIAsset.city, LocalPOIAsset.zone_tag, func.count(LocalPOIAsset.id))
    if current_license:
        zone_statement = zone_statement.where(LocalPOIAsset.license_id == current_license.id)
    zone_rows = db.execute(
        zone_statement.group_by(LocalPOIAsset.city, LocalPOIAsset.zone_tag).order_by(
            LocalPOIAsset.city.asc(),
            LocalPOIAsset.zone_tag.asc(),
        )
    ).all()
    zone_options = []
    for row in zone_rows:
        zone_records = _load_zone_asset_records(
            db,
            current_license,
            city=str(row[0]),
            zone_tag=str(row[1]),
        )
        _, deployable_count = mark_deployable_pois(
            zone_records,
            min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
        )
        completed_batches, latest_source_batch = _completed_batch_summary(zone_records)
        summary = build_lbs_asset_summary(
            db,
            license_id=current_license.id if current_license else None,
            city=str(row[0]),
            zone_tag=str(row[1]),
        )
        zone_coverage = _coverage_progress_stats(
            total_grid_centers=int(summary["cluster_count"]),
            completed_batches=completed_batches,
            per_batch_centers=max(1, deployable_count or len(zone_records) or 1),
            fallback_total_batches=max(1, int(summary["cluster_count"]) or completed_batches or 1),
        )
        zone_options.append(
            POIAssetZoneOption(
                city=row[0],
                zone_tag=row[1],
                count=row[2],
                deployable_count=deployable_count,
                completed_batches=completed_batches,
                latest_source_batch=latest_source_batch,
                **zone_coverage,
                cluster_count=int(summary["cluster_count"]),
                cooldown_count=int(summary["cooldown_count"]),
                quality_score=int(summary["quality_score"]),
            )
        )

    query = select(LocalPOIAsset).order_by(LocalPOIAsset.name.asc(), LocalPOIAsset.id.asc())
    if current_license:
        query = query.where(LocalPOIAsset.license_id == current_license.id)
    if city:
        query = query.where(LocalPOIAsset.city == city)
    if zone_tag:
        query = query.where(LocalPOIAsset.zone_tag == zone_tag)

    records = list(db.scalars(query))
    normalized_records = (
        dedupe_poi_records([_asset_to_poi_record(record) for record in records], city=city, zone_tag=zone_tag)
        if city and zone_tag
        else [_asset_to_poi_record(record) for record in records]
    )
    marked_records, deployable_count = mark_deployable_pois(
        normalized_records,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
    )
    cluster_names = _load_cluster_names(db, [int(record.get("cluster_id") or 0) for record in marked_records])
    completed_batches, latest_source_batch = _completed_batch_summary(marked_records)
    poi_list = [
        POIAssetItem(
            id=int(record.get("asset_id") or 0),
            city=str(record.get("city") or ""),
            zone_tag=str(record.get("zone_tag") or ""),
            poi_id=str(record.get("poi_id") or record.get("id") or ""),
            name=str(record.get("parent_name") or record.get("cleaned_name") or record.get("name") or ""),
            address=str(record.get("address") or "") or None,
            location=str(record.get("location") or "") or None,
            deployable=bool(record.get("deployable")),
            source_batch=_record_source_batch(record),
            batch_label=str(record.get("batch_label") or "") or None,
            cluster_id=int(record.get("cluster_id")) if record.get("cluster_id") else None,
            cluster_name=cluster_names.get(int(record.get("cluster_id") or 0)),
            usage_count=int(record.get("usage_count") or 0),
        )
        for record in marked_records
    ]
    summary = (
        build_lbs_asset_summary(
            db,
            license_id=current_license.id if current_license else None,
            city=city,
            zone_tag=zone_tag,
        )
        if city and zone_tag
        else {
            "cluster_count": 0,
            "completed_cluster_count": 0,
            "asset_count": len(records),
            "cooldown_count": 0,
            "quality_score": 0,
            "clusters": [],
        }
    )
    coverage_stats = _coverage_progress_stats(
        total_grid_centers=int(summary["cluster_count"]),
        completed_batches=completed_batches,
        per_batch_centers=max(1, deployable_count or len(marked_records) or 1),
        fallback_total_batches=max(1, int(summary["cluster_count"]) or completed_batches or 1),
    )

    return POIAssetListResponse(
        zone_options=zone_options,
        selected_city=city,
        selected_zone_tag=zone_tag,
        count=len(poi_list),
        raw_count=len(normalized_records),
        deployable_count=deployable_count,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
        cluster_count=int(summary["cluster_count"]),
        completed_cluster_count=int(summary["completed_cluster_count"]),
        asset_count=int(summary["asset_count"]),
        completed_batches=completed_batches,
        latest_source_batch=latest_source_batch,
        **coverage_stats,
        cooldown_count=int(summary["cooldown_count"]),
        quality_score=int(summary["quality_score"]),
        clusters=list(summary["clusters"]),
        poi_list=poi_list,
    )


def _load_cluster_names(db: DBSession, cluster_ids: list[int]) -> dict[int, str]:
    ids = [cluster_id for cluster_id in set(cluster_ids) if cluster_id > 0]
    if not ids:
        return {}
    return {cluster.id: cluster.name for cluster in db.scalars(select(GeoLBSCluster).where(GeoLBSCluster.id.in_(ids)))}


def _load_zone_asset_records(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    *,
    city: str,
    zone_tag: str,
) -> list[dict]:
    query = (
        select(LocalPOIAsset)
        .where(LocalPOIAsset.city == city, LocalPOIAsset.zone_tag == zone_tag)
        .order_by(LocalPOIAsset.name.asc(), LocalPOIAsset.id.asc())
    )
    query = _apply_poi_license_filter(query, current_license)
    records = list(db.scalars(query))
    return dedupe_poi_records([_asset_to_poi_record(record) for record in records], city=city, zone_tag=zone_tag)


@router.delete("/poi/assets", response_model=POIAssetDeleteResponse)
def delete_business_poi_assets_by_zone(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    city: str = Query(min_length=2, max_length=64),
    zone_tag: str = Query(min_length=2, max_length=64),
) -> POIAssetDeleteResponse:
    query = select(LocalPOIAsset).where(
        LocalPOIAsset.city == city,
        LocalPOIAsset.zone_tag == zone_tag,
    )
    query = _apply_poi_license_filter(query, current_license)
    records = list(db.scalars(query))
    for record in records:
        db.delete(record)
    cluster_query = select(GeoLBSCluster).where(
        GeoLBSCluster.city == city,
        GeoLBSCluster.zone_tag == zone_tag,
    )
    if current_license:
        cluster_query = cluster_query.where(GeoLBSCluster.license_id == current_license.id)
    else:
        cluster_query = cluster_query.where(GeoLBSCluster.license_id.is_(None))
    for cluster in db.scalars(cluster_query):
        db.delete(cluster)
    _remove_poi_data_from_accounts(db, current_license, city=city, zone_tag=zone_tag)
    db.commit()
    return POIAssetDeleteResponse(deleted_count=len(records), city=city, zone_tag=zone_tag)


@router.delete("/poi/assets/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
@router.delete("/poi/{asset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_business_poi_asset(
    asset_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> Response:
    query = select(LocalPOIAsset).where(LocalPOIAsset.id == asset_id)
    query = _apply_poi_license_filter(query, current_license)
    asset = db.scalar(query)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"POI asset {asset_id} not found")

    city = asset.city
    zone_tag = asset.zone_tag
    poi_id = asset.poi_id
    name = asset.name
    db.delete(asset)
    _remove_poi_data_from_accounts(db, current_license, city=city, zone_tag=zone_tag, poi_id=poi_id, name=name)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/city/deploy-plan", response_model=CityDeployPlanResponse)
def build_city_deploy_plan(payload: CityDeployPlanRequest) -> CityDeployPlanResponse:
    """Return recommended city deployment rings for local video distribution."""

    try:
        plan = amap_poi_service.build_city_deploy_plan(
            city=payload.city,
            anchor_keyword=payload.anchor_keyword,
        )
    except POIServiceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except POIServiceError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    return CityDeployPlanResponse(**plan)


@router.post("/poi/fetch", response_model=BusinessPOIFetchResponse)
def fetch_business_poi(
    payload: BusinessPOIFetchRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> BusinessPOIFetchResponse:
    """Fetch city-keyword POIs for radar visualization and optionally persist them onto an account."""

    return _execute_business_poi_fetch(db, current_license, payload)


@router.post("/poi/fetch-jobs", response_model=BusinessPOIScanJobCreateResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_business_poi_fetch_job(
    payload: BusinessPOIFetchRequest,
    request: Request,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> BusinessPOIScanJobCreateResponse:
    if payload.account_id is not None:
        account_statement = select(SocialAccount).where(SocialAccount.id == payload.account_id)
        if current_license:
            account_statement = account_statement.where(SocialAccount.license_id == current_license.id)
        if db.scalar(account_statement) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"SocialAccount {payload.account_id} not found",
            )

    job = POIScanJob(
        license_id=current_license.id if current_license else None,
        account_id=payload.account_id,
        city=payload.city,
        area_keyword=payload.area_keyword,
        ring_id=payload.ring_id,
        scan_rounds=payload.scan_rounds,
        status=POI_SCAN_JOB_STATUS_QUEUED,
        progress_percent=1,
        message="地标资产扫描已进入后台队列",
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    session_factory = getattr(request.app.state, "testing_session_factory", None)
    task = asyncio.create_task(
        _run_business_poi_fetch_job(
            job.id,
            license_id=current_license.id if current_license else None,
            session_factory_override=session_factory,
        ),
        name=f"poi-scan-job-{job.id}",
    )
    poi_scan_tasks.add(task)
    task.add_done_callback(poi_scan_tasks.discard)
    return BusinessPOIScanJobCreateResponse(
        job_id=job.id,
        status=job.status,
        message=job.message,
    )


@router.get("/poi/fetch-jobs/{job_id}", response_model=BusinessPOIScanJobStatusResponse)
def get_business_poi_fetch_job(
    job_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> BusinessPOIScanJobStatusResponse:
    query = select(POIScanJob).where(POIScanJob.id == job_id)
    if current_license:
        query = query.where(POIScanJob.license_id == current_license.id)
    else:
        query = query.where(POIScanJob.license_id.is_(None))
    job = db.scalar(query)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"POI scan job {job_id} not found")

    result = None
    if job.status == POI_SCAN_JOB_STATUS_SUCCEEDED and job.result_payload:
        result = BusinessPOIFetchResponse.model_validate(job.result_payload)
    return BusinessPOIScanJobStatusResponse(
        job_id=job.id,
        status=job.status,
        progress_percent=job.progress_percent,
        message=job.message,
        error_message=job.error_message,
        result=result,
    )


async def _run_business_poi_fetch_job(job_id: int, *, license_id: int | None, session_factory_override=None) -> None:
    session_factory = (
        session_factory_override
        or (get_session_factory_for_license(license_id) if license_id is not None else MasterSessionLocal)
    )

    def run_sync() -> None:
        with session_factory() as db:
            job = db.get(POIScanJob, job_id)
            if job is None:
                return
            job.status = POI_SCAN_JOB_STATUS_RUNNING
            job.progress_percent = 8
            job.message = "正在请求地图服务并筛选可用地标"
            db.commit()

            payload = BusinessPOIFetchRequest(
                account_id=job.account_id,
                city=job.city,
                area_keyword=job.area_keyword,
                ring_id=job.ring_id,
                scan_rounds=job.scan_rounds,
            )
            current_license = db.get(LicenseCode, license_id) if license_id is not None else None
            try:
                result = _execute_business_poi_fetch(db, current_license, payload)
            except Exception as exc:
                db.rollback()
                failed_job = db.get(POIScanJob, job_id)
                if failed_job is not None:
                    failed_job.status = POI_SCAN_JOB_STATUS_FAILED
                    failed_job.progress_percent = 100
                    failed_job.message = "地标资产扫描失败"
                    failed_job.error_message = str(exc)
                    db.commit()
                logger.exception("POI scan job failed job_id=%s", job_id)
                return

            finished_job = db.get(POIScanJob, job_id)
            if finished_job is not None:
                finished_job.status = POI_SCAN_JOB_STATUS_SUCCEEDED
                finished_job.progress_percent = 100
                finished_job.message = "地标资产扫描完成"
                finished_job.error_message = None
                finished_job.result_payload = result.model_dump(mode="json")
                db.commit()

    await asyncio.to_thread(run_sync)


def _execute_business_poi_fetch(
    db: Session,
    current_license: OptionalCurrentLicense,
    payload: BusinessPOIFetchRequest,
) -> BusinessPOIFetchResponse:

    account = None
    if payload.account_id is not None:
        account_statement = select(SocialAccount).where(SocialAccount.id == payload.account_id)
        if current_license:
            account_statement = account_statement.where(SocialAccount.license_id == current_license.id)
        account = db.scalar(account_statement)
        if account is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"SocialAccount {payload.account_id} not found",
            )

    existing_statement = select(LocalPOIAsset).where(
        LocalPOIAsset.license_id == (current_license.id if current_license else None),
        LocalPOIAsset.city == payload.city,
        LocalPOIAsset.zone_tag == payload.area_keyword,
    )
    existing_assets = list(db.scalars(existing_statement))
    existing_records = [_asset_to_poi_record(asset) for asset in existing_assets]
    source_batch = _next_source_batch(existing_records)
    batch_label = _build_batch_label(payload.area_keyword, source_batch)

    try:
        try:
            poi_bundle = amap_poi_service.fetch_pois(
                city=payload.city,
                area_keyword=payload.area_keyword,
                ring_id=payload.ring_id,
                scan_rounds=payload.scan_rounds,
                source_batch=source_batch,
            )
        except TypeError as exc:
            if "source_batch" in str(exc):
                poi_bundle = amap_poi_service.fetch_pois(
                    city=payload.city,
                    area_keyword=payload.area_keyword,
                    ring_id=payload.ring_id,
                    scan_rounds=payload.scan_rounds,
                )
            elif "scan_rounds" in str(exc):
                poi_bundle = amap_poi_service.fetch_pois(
                    city=payload.city,
                    area_keyword=payload.area_keyword,
                    ring_id=payload.ring_id,
                )
            else:
                raise
    except POIServiceConfigurationError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except POIServiceError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    all_poi_list, cleaning_stats = _normalize_new_poi_batch_with_stats(
        list(poi_bundle["all_poi_list"]),
        existing_records=existing_records,
        city=payload.city,
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
    )
    cluster_candidates = build_lbs_clusters(
        existing_records + all_poi_list,
        city=payload.city,
        zone_tag=payload.area_keyword,
    )
    cluster_selected_names = {
        str(item.get("name") or "")
        for cluster in cluster_candidates
        for item in cluster.get("poi_list", [])
        if item.get("name")
    }
    clustered_poi_list = [item for item in all_poi_list if str(item.get("name") or "") in cluster_selected_names]
    all_poi_list = [
        _attach_batch_label(item, zone_tag=payload.area_keyword, source_batch=source_batch)
        for item in clustered_poi_list
    ]
    spacing_removed_count = max(0, cleaning_stats["final_parent_count"] - len(all_poi_list))
    allowed_parent_names = {str(item.get("parent_name") or item.get("name") or "") for item in all_poi_list}
    poi_list = _filter_response_zone_items(
        list(poi_bundle["poi_list"]),
        allowed_parent_names=allowed_parent_names,
        city=payload.city,
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
    )
    core_zone = _filter_response_zone_items(
        list(poi_bundle["core_zone"]),
        allowed_parent_names=allowed_parent_names,
        city=payload.city,
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
    )
    wealth_zone = _filter_response_zone_items(
        list(poi_bundle["wealth_zone"]),
        allowed_parent_names=allowed_parent_names,
        city=payload.city,
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
    )
    city_zone = _filter_response_zone_items(
        list(poi_bundle["city_zone"]),
        allowed_parent_names=allowed_parent_names,
        city=payload.city,
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
    )

    for item in all_poi_list:
        db.add(
            LocalPOIAsset(
                license_id=current_license.id if current_license else None,
                city=payload.city,
                zone_tag=payload.area_keyword,
                poi_id=str(item.get("id") or item.get("poi_id") or ""),
                name=str(item.get("name") or ""),
                address=str(item.get("address") or "") or None,
                location=str(item.get("location") or "") or None,
                poi_type=str(item.get("type") or "") or None,
                source_batch=source_batch,
                batch_label=batch_label,
                raw_payload=dict(item),
            )
        )

    db.flush()
    cluster_stats = persist_lbs_clusters(
        db,
        license_id=current_license.id if current_license else None,
        city=payload.city,
        zone_tag=payload.area_keyword,
        clusters=cluster_candidates,
    )

    if account is not None:
        account.target_city = payload.city
        account.area_keyword = payload.area_keyword
        account.geo_center = {
            "name": poi_bundle["center_name"],
            "location": poi_bundle["center_location"],
            "cluster_count": cluster_stats["cluster_count"],
        }
        account.poi_data = [_asset_to_poi_record(asset) for asset in existing_assets] + all_poi_list
    db.commit()
    if account is not None:
        db.refresh(account)

    summary = build_lbs_asset_summary(
        db,
        license_id=current_license.id if current_license else None,
        city=payload.city,
        zone_tag=payload.area_keyword,
    )
    batch_stats = _build_zone_batch_stats(
        zone_tag=payload.area_keyword,
        source_batch=source_batch,
        existing_records=existing_records,
        new_records=all_poi_list,
    )
    coverage_stats = _coverage_progress_stats(
        total_grid_centers=int(poi_bundle.get("district_grid_count") or 0),
        completed_batches=int(batch_stats["completed_batches"]),
        per_batch_centers=int(poi_bundle.get("fetch_rounds") or payload.scan_rounds),
        fallback_total_batches=int(batch_stats["recommended_total_batches"]),
    )

    return BusinessPOIFetchResponse(
        account_id=payload.account_id,
        city=payload.city,
        area_keyword=payload.area_keyword,
        zone_tag=str(poi_bundle.get("zone_tag") or payload.area_keyword),
        ring_id=payload.ring_id,
        center=poi_bundle["center"],
        center_name=poi_bundle["center_name"],
        center_location=poi_bundle["center_location"],
        count=len(all_poi_list),
        stored_count=len(all_poi_list),
        **batch_stats,
        spacing_removed_count=spacing_removed_count,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
        fetch_rounds=int(poi_bundle.get("fetch_rounds") or payload.scan_rounds),
        scan_mode=str(poi_bundle.get("scan_mode") or "center_expansion"),
        district_grid_count=int(poi_bundle.get("district_grid_count") or 0),
        **coverage_stats,
        **cleaning_stats,
        cluster_count=int(summary["cluster_count"]),
        completed_cluster_count=int(summary["completed_cluster_count"]),
        asset_count=int(summary["asset_count"]),
        cooldown_count=int(summary["cooldown_count"]),
        quality_score=int(summary["quality_score"]),
        clusters=list(summary["clusters"]),
        poi_list=poi_list,
        all_poi_list=all_poi_list,
        core_zone=core_zone,
        wealth_zone=wealth_zone,
        city_zone=city_zone,
    )
