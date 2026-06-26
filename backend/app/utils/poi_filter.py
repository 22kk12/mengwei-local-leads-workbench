from __future__ import annotations

from math import asin, cos, radians, sin, sqrt
import re
import unicodedata
from typing import Any


PARENT_POI_PRIORITY_TOKENS = (
    "商圈",
    "购物中心",
    "广场",
    "步行街",
    "街道",
    "小区",
    "花园",
    "公馆",
    "府",
    "院",
    "城",
    "湾",
    "里",
    "苑",
    "写字楼",
    "产业园",
    "公园",
    "学校",
    "医院",
    "地铁站",
    "中心",
)
MID_PRIORITY_TOKENS = ("酒店", "政务中心", "体育馆", "展览馆", "文化中心", "生活广场", "大厦")
LOW_PRIORITY_TOKENS = (
    "停车场",
    "地下车库",
    "车库",
    "出入口",
    "入口",
    "出口",
    "东门",
    "西门",
    "南门",
    "北门",
    "楼栋",
    "单元",
    "门牌",
    "快递柜",
    "菜鸟驿站",
    "驿站",
    "物业",
    "公厕",
    "洗手间",
    "卫生间",
    "充电桩",
    "ATM",
    "维修点",
    "门卫",
    "保安亭",
)

_SPACE_RE = re.compile(r"\s+")
_BRACKET_RE = re.compile(r"[（(][^）)]{0,24}[）)]")
_CHINESE_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_PREFIX_SAFE_CHAR_RE = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")
_STORE_SUFFIX_RE = re.compile(r"(?:旗舰店|直营店|加盟店|分店|门店|店)$")
_GENERIC_PLACEHOLDERS = {"某某", "xx", "XX", "xxx", "XXX", "未知", "无名"}
_PREFIX_MERGE_DISTANCE_THRESHOLD_METERS = 1000.0

_SIMPLE_SUFFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?:第?[一二三四五六七八九十]+期|\d+\s*期)$"),
    re.compile(r"(?:东区|西区|南区|北区|一区|二区|三区|四区|五区|[A-Za-z]区)$"),
    re.compile(r"(?:东门|西门|南门|北门|出入口|入口|出口)$"),
    re.compile(r"(?:地下停车场|停车场|地下车库|车库)$"),
    re.compile(r"(?:物业服务中心|物业管理处|物业中心|物业)$"),
    re.compile(r"(?:沿街商铺|底商|商铺)$"),
    re.compile(r"\d+\s*[A-Za-z]?\s*(?:栋|幢|单元|室)$"),
    re.compile(r"\d+\s*号楼$"),
    re.compile(r"(?:快递柜|菜鸟驿站|驿站|门卫|保安亭)$"),
)
_PARENT_AWARE_SUFFIX_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"[A-Za-z]\s*座$"),
    re.compile(r"(?:幼儿园|会所)$"),
)


def clean_poi_list(raw_pois: list[str]) -> list[str]:
    """Return unique parent-level POI names sorted by mounting quality."""

    records = [
        normalized
        for item in raw_pois
        if (normalized := normalize_poi_record({"name": item}, city="", zone_tag="")) is not None
    ]
    return [item["name"] for item in dedupe_poi_records(records)]


def normalize_poi_parent_name(name: str) -> str:
    """Collapse sub-landmarks such as phases, gates and buildings to a parent POI."""

    current = _normalize_poi_name(name)
    if not current:
        return ""

    current = _BRACKET_RE.sub("", current).strip()
    current = current.strip("-—·、，, ")

    for _ in range(8):
        stripped = _strip_one_suffix(current)
        if stripped == current:
            break
        current = stripped.strip("-—·、，, ")

    if _is_generic_placeholder(current):
        return ""
    return current


def get_poi_prefix_key(name: str, prefix_len: int = 4) -> str:
    """Build a strong dedupe key from the cleaned parent POI name."""

    if prefix_len <= 0:
        return ""

    parent_name = normalize_poi_parent_name(name)
    cleaned = _normalize_prefix_source(parent_name or name)
    if not cleaned:
        return ""

    chinese_chars = _CHINESE_CHAR_RE.findall(cleaned)
    if chinese_chars:
        if len(chinese_chars) >= prefix_len:
            return "".join(chinese_chars[:prefix_len])
        return cleaned

    return cleaned[:6].lower()


def calculate_poi_quality_score(name: str, poi_type: str = "", *, raw_name: str | None = None) -> int:
    parent_name = normalize_poi_parent_name(name) or _normalize_poi_name(name)
    raw = _normalize_poi_name(raw_name or name)
    text = f"{parent_name} {poi_type}"
    score = 50

    if any(token in text for token in PARENT_POI_PRIORITY_TOKENS):
        score += 40
    if any(token in text for token in MID_PRIORITY_TOKENS):
        score += 20
    if any(token in raw for token in LOW_PRIORITY_TOKENS):
        score -= 35
    if parent_name != raw:
        score -= 10
    if len(parent_name) <= 2:
        score -= 20
    return max(0, min(100, score))


def normalize_poi_record(
    raw_poi: dict[str, Any],
    *,
    city: str,
    zone_tag: str,
    source_batch: int | None = None,
) -> dict[str, Any] | None:
    raw_name = _normalize_poi_name(str(raw_poi.get("raw_name") or raw_poi.get("name") or ""))
    parent_name = normalize_poi_parent_name(raw_name)
    if not raw_name or not parent_name:
        return None

    location = _normalize_poi_name(str(raw_poi.get("location") or ""))
    poi_type = _normalize_poi_name(str(raw_poi.get("type") or raw_poi.get("poi_type") or ""))
    quality_score = calculate_poi_quality_score(parent_name, poi_type, raw_name=raw_name)
    grid_key = build_grid_key(location)

    normalized = dict(raw_poi)
    normalized.update(
        {
            "id": str(raw_poi.get("id") or raw_poi.get("poi_id") or "").strip(),
            "name": parent_name,
            "raw_name": raw_name,
            "cleaned_name": parent_name,
            "normalized_name": _normalize_compare_key(parent_name),
            "parent_name": parent_name,
            "prefix_key": get_poi_prefix_key(parent_name),
            "dedupe_key": build_dedupe_key(city=city, zone_tag=zone_tag, parent_name=parent_name),
            "quality_score": quality_score,
            "source_batch": source_batch if source_batch is not None else raw_poi.get("source_batch"),
            "grid_key": grid_key,
            "location": location,
            "type": poi_type,
        }
    )
    return normalized


def dedupe_poi_records(
    poi_records: list[dict[str, Any]],
    *,
    existing_records: list[dict[str, Any]] | None = None,
    city: str = "",
    zone_tag: str = "",
    distance_threshold_meters: float = 300.0,
) -> list[dict[str, Any]]:
    """Deduplicate by parent name first, then prefer higher-quality parent POIs."""

    existing = [
        normalized
        for item in existing_records or []
        if (normalized := normalize_poi_record(item, city=city, zone_tag=zone_tag)) is not None
    ]

    selected: list[dict[str, Any]] = []
    for record in poi_records:
        normalized = normalize_poi_record(record, city=city, zone_tag=zone_tag) or record
        parent_name = str(normalized.get("parent_name") or normalized.get("name") or "").strip()
        if not parent_name:
            continue
        if _matches_existing_parent(normalized, existing, distance_threshold_meters):
            continue
        if _matches_existing_prefix(normalized, existing, _PREFIX_MERGE_DISTANCE_THRESHOLD_METERS):
            continue

        duplicate_index = _find_selected_duplicate_index(
            normalized,
            selected,
            parent_distance_threshold_meters=distance_threshold_meters,
            prefix_distance_threshold_meters=_PREFIX_MERGE_DISTANCE_THRESHOLD_METERS,
        )
        if duplicate_index is None:
            selected.append(normalized)
            continue

        if _poi_sort_key(normalized) < _poi_sort_key(selected[duplicate_index]):
            selected[duplicate_index] = normalized

    return _sort_for_quality_and_coverage(selected)


def build_poi_mount_search_candidates(
    poi: str | dict[str, Any],
    *,
    city: str | None = None,
    zone_tag: str | None = None,
    max_candidates: int = 5,
) -> list[str]:
    """Build safe fallback search terms without touching publisher execution flow."""

    payload = {"name": poi} if isinstance(poi, str) else dict(poi)
    raw_name = str(payload.get("name") or payload.get("raw_name") or "")
    candidates = [
        normalize_poi_parent_name(raw_name),
        str(payload.get("business_area") or payload.get("businessArea") or "").strip(),
        str(payload.get("street") or payload.get("township") or "").strip(),
        str(payload.get("district") or payload.get("adname") or "").strip(),
        zone_tag or str(payload.get("zone_tag") or "").strip(),
        city or str(payload.get("city") or "").strip(),
    ]

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        normalized = _normalize_poi_name(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
        if len(deduped) >= max_candidates:
            break
    return deduped


def build_dedupe_key(*, city: str, zone_tag: str, parent_name: str) -> str:
    return "|".join(
        [
            _normalize_compare_key(city),
            _normalize_compare_key(zone_tag),
            _normalize_compare_key(parent_name),
        ]
    )


def build_grid_key(location: str, *, precision: int = 2) -> str:
    parsed = parse_location(location)
    if parsed is None:
        return ""
    lng, lat = parsed
    return f"{round(lat, precision):.{precision}f}:{round(lng, precision):.{precision}f}"


def parse_location(raw_location: str) -> tuple[float, float] | None:
    text = str(raw_location or "").strip()
    if "," not in text:
        return None
    lng_text, lat_text = text.split(",", 1)
    try:
        return float(lng_text), float(lat_text)
    except ValueError:
        return None


def distance_meters(first_location: str, second_location: str) -> float | None:
    first = parse_location(first_location)
    second = parse_location(second_location)
    if first is None or second is None:
        return None
    lng1, lat1 = first
    lng2, lat2 = second
    radius_meters = 6_371_000.0
    d_lat = radians(lat2 - lat1)
    d_lng = radians(lng2 - lng1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return 2 * radius_meters * asin(sqrt(a))


def _strip_one_suffix(value: str) -> str:
    for pattern in _SIMPLE_SUFFIX_PATTERNS:
        stripped = pattern.sub("", value)
        if stripped != value:
            return stripped

    for pattern in _PARENT_AWARE_SUFFIX_PATTERNS:
        stripped = pattern.sub("", value)
        if stripped != value and _looks_like_parent_landmark(stripped) and not _is_generic_placeholder(stripped):
            return stripped
    return value


def _matches_existing_parent(
    candidate: dict[str, Any],
    existing: list[dict[str, Any]],
    distance_threshold_meters: float,
) -> bool:
    for record in existing:
        if _should_merge_by_parent(candidate, record, distance_threshold_meters):
            return True
    return False


def _matches_existing_prefix(
    candidate: dict[str, Any],
    existing: list[dict[str, Any]],
    distance_threshold_meters: float,
) -> bool:
    for record in existing:
        if _should_merge_by_prefix(candidate, record, distance_threshold_meters):
            return True
    return False


def _find_selected_duplicate_index(
    candidate: dict[str, Any],
    selected: list[dict[str, Any]],
    *,
    parent_distance_threshold_meters: float,
    prefix_distance_threshold_meters: float,
) -> int | None:
    for index, record in enumerate(selected):
        if _should_merge_by_parent(candidate, record, parent_distance_threshold_meters):
            return index
        if _should_merge_by_prefix(candidate, record, prefix_distance_threshold_meters):
            return index
    return None


def _should_merge_by_parent(
    candidate: dict[str, Any],
    record: dict[str, Any],
    distance_threshold_meters: float,
) -> bool:
    parent_name = str(candidate.get("parent_name") or "")
    if not parent_name or parent_name != str(record.get("parent_name") or ""):
        return False
    return _locations_allow_merge(candidate, record, distance_threshold_meters)


def _should_merge_by_prefix(
    candidate: dict[str, Any],
    record: dict[str, Any],
    distance_threshold_meters: float,
) -> bool:
    prefix_key = str(candidate.get("prefix_key") or "")
    if not prefix_key or prefix_key != str(record.get("prefix_key") or ""):
        return False
    return _locations_allow_merge(candidate, record, distance_threshold_meters)


def _locations_allow_merge(
    candidate: dict[str, Any],
    record: dict[str, Any],
    distance_threshold_meters: float,
) -> bool:
    distance = distance_meters(str(candidate.get("location") or ""), str(record.get("location") or ""))
    return distance is None or distance <= distance_threshold_meters


def _poi_sort_key(record: dict[str, Any]) -> tuple[int, int, int, str]:
    name = str(record.get("name") or "")
    no_location = 0 if parse_location(str(record.get("location") or "")) is not None else 1
    return (-int(record.get("quality_score") or 0), len(name), no_location, name)


def _sort_for_quality_and_coverage(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(records, key=_poi_sort_key)
    by_grid: dict[str, list[dict[str, Any]]] = {}
    for record in ordered:
        grid = str(record.get("grid_key") or "_no_grid")
        by_grid.setdefault(grid, []).append(record)

    diversified: list[dict[str, Any]] = []
    while any(by_grid.values()):
        for grid in sorted(by_grid, key=lambda key: (key == "_no_grid", key)):
            bucket = by_grid[grid]
            if bucket:
                diversified.append(bucket.pop(0))
    return diversified


def _normalize_poi_name(raw_poi: str) -> str:
    return _SPACE_RE.sub(" ", str(raw_poi or "")).strip()


def _normalize_prefix_source(raw_poi: str) -> str:
    current = unicodedata.normalize("NFKC", str(raw_poi or ""))
    current = _BRACKET_RE.sub("", current)
    current = _PREFIX_SAFE_CHAR_RE.sub("", current)
    for _ in range(3):
        stripped = _STORE_SUFFIX_RE.sub("", current)
        if stripped == current:
            break
        current = stripped
    return current.strip().lower()


def _normalize_compare_key(value: str) -> str:
    return _normalize_poi_name(value).replace(" ", "").lower()


def _looks_like_parent_landmark(value: str) -> bool:
    return any(token in value for token in PARENT_POI_PRIORITY_TOKENS)


def _is_generic_placeholder(value: str) -> bool:
    normalized = _normalize_poi_name(value)
    return not normalized or normalized in _GENERIC_PLACEHOLDERS or len(normalized) < 3
