from __future__ import annotations

import json
import logging
from math import cos, radians, sqrt
from statistics import median
import time
import uuid
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.services.local_provider_config import load_map_provider_config
from app.utils.poi_filter import dedupe_poi_records, normalize_poi_record, parse_location


logger = logging.getLogger(__name__)


def calculate_median_center(existing_pois: list[dict[str, Any]]) -> str | None:
    """Return lng,lat median center for an existing POI batch when enough locations exist."""

    parsed_locations = [
        parsed
        for item in existing_pois
        if (parsed := parse_location(str(item.get("location") or ""))) is not None
    ]
    if len(parsed_locations) < 3:
        return None

    lng_values = [lng for lng, _lat in parsed_locations]
    lat_values = [lat for _lng, lat in parsed_locations]
    return f"{median(lng_values):.6f},{median(lat_values):.6f}"


def build_expansion_centers(center_location: str, *, radius_meters: int, max_centers: int = 9) -> list[str]:
    """Build center + compass-offset search anchors for wider POI coverage."""

    parsed_center = parse_location(center_location)
    if parsed_center is None:
        return []

    lng, lat = parsed_center
    offset_meters = _select_expansion_offset(radius_meters)
    lat_delta = offset_meters / 111_320
    lng_delta = offset_meters / max(1.0, 111_320 * cos(radians(lat)))
    base_offsets = [
        (0.0, 0.0),
        (0.0, lat_delta),
        (0.0, -lat_delta),
        (lng_delta, 0.0),
        (-lng_delta, 0.0),
        (lng_delta, lat_delta),
        (-lng_delta, lat_delta),
        (lng_delta, -lat_delta),
        (-lng_delta, -lat_delta),
    ]

    centers: list[str] = []
    seen: set[str] = set()
    for lng_offset, lat_offset in base_offsets:
        candidate = f"{lng + lng_offset:.6f},{lat + lat_offset:.6f}"
        if candidate in seen:
            continue
        seen.add(candidate)
        centers.append(candidate)
        if len(centers) >= max_centers:
            return centers

    ring = 2
    while len(centers) < max_centers and ring <= 8:
        for x_step, y_step in _iter_grid_ring_offsets(ring):
            lng_offset = lng_delta * x_step
            lat_offset = lat_delta * y_step
            candidate = f"{lng + lng_offset:.6f},{lat + lat_offset:.6f}"
            if candidate in seen:
                continue
            seen.add(candidate)
            centers.append(candidate)
            if len(centers) >= max_centers:
                return centers
        ring += 1
    return centers


def parse_district_polyline(polyline: str) -> list[list[tuple[float, float]]]:
    """Parse AMap district polyline into one or more polygon rings."""

    polygons: list[list[tuple[float, float]]] = []
    for polygon_text in str(polyline or "").split("|"):
        points: list[tuple[float, float]] = []
        for point_text in polygon_text.split(";"):
            point_text = point_text.strip()
            if not point_text:
                continue
            parsed = parse_location(point_text)
            if parsed is None:
                continue
            points.append(parsed)
        if len(points) >= 3:
            polygons.append(points)
    return polygons


def build_district_grid_centers(
    polyline: str,
    *,
    anchor_location: str,
    grid_size_km: float = 3.0,
    max_centers: int = 625,
) -> list[str]:
    """Build stable grid centers that fall inside an administrative district boundary."""

    polygons = parse_district_polyline(polyline)
    anchor = parse_location(anchor_location)
    if not polygons or anchor is None:
        return []

    all_points = [point for polygon in polygons for point in polygon]
    min_lng = min(point[0] for point in all_points)
    max_lng = max(point[0] for point in all_points)
    min_lat = min(point[1] for point in all_points)
    max_lat = max(point[1] for point in all_points)
    mid_lat = (min_lat + max_lat) / 2
    lat_step = max(0.005, float(grid_size_km or 3.0) / 111.32)
    lng_step = max(0.005, float(grid_size_km or 3.0) / max(1.0, 111.32 * cos(radians(mid_lat))))

    centers: list[tuple[float, float]] = []
    lat = min_lat + lat_step / 2
    while lat <= max_lat:
        lng = min_lng + lng_step / 2
        while lng <= max_lng:
            candidate = (lng, lat)
            if any(_point_in_polygon(candidate, polygon) for polygon in polygons):
                centers.append(candidate)
            lng += lng_step
        lat += lat_step

    if not centers:
        return []

    anchor_lng, anchor_lat = anchor
    centers.sort(
        key=lambda point: (
            _rough_distance_score(point, (anchor_lng, anchor_lat)),
            point[1],
            point[0],
        )
    )
    deduped: list[str] = []
    seen: set[str] = set()
    for lng, lat in centers:
        text = f"{lng:.6f},{lat:.6f}"
        if text in seen:
            continue
        seen.add(text)
        deduped.append(text)
        if len(deduped) >= max(1, int(max_centers or 1)):
            break
    return deduped


def select_centers_for_batch(centers: list[str], *, scan_rounds: int, source_batch: int = 1) -> list[str]:
    scan_round_count = max(1, min(int(scan_rounds or 1), 25))
    batch_index = max(1, int(source_batch or 1))
    if not centers:
        return []
    start_index = ((batch_index - 1) * scan_round_count) % len(centers)
    selected: list[str] = []
    for offset in range(scan_round_count):
        selected.append(centers[(start_index + offset) % len(centers)])
    return selected


def select_expansion_centers_for_batch(
    center_location: str,
    *,
    radius_meters: int,
    scan_rounds: int,
    source_batch: int = 1,
    max_batches: int = 25,
) -> list[str]:
    """Return a stable slice of district search cells for one asset collection batch."""

    scan_round_count = max(1, min(int(scan_rounds or 1), 25))
    batch_index = max(1, int(source_batch or 1))
    total_centers = min(625, scan_round_count * max(1, min(int(max_batches or 1), 25)))
    centers = build_expansion_centers(
        center_location,
        radius_meters=radius_meters,
        max_centers=total_centers,
    )
    if not centers:
        return []
    return select_centers_for_batch(centers, scan_rounds=scan_round_count, source_batch=batch_index)


def _point_in_polygon(point: tuple[float, float], polygon: list[tuple[float, float]]) -> bool:
    x, y = point
    inside = False
    j = len(polygon) - 1
    for i, current in enumerate(polygon):
        xi, yi = current
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (
            x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi
        )
        if intersects:
            inside = not inside
        j = i
    return inside


def _rough_distance_score(point: tuple[float, float], anchor: tuple[float, float]) -> float:
    lng, lat = point
    anchor_lng, anchor_lat = anchor
    lng_scale = max(0.01, cos(radians((lat + anchor_lat) / 2)))
    return sqrt(((lng - anchor_lng) * lng_scale) ** 2 + (lat - anchor_lat) ** 2)


def _select_expansion_offset(radius_meters: int) -> int:
    if radius_meters <= 1000:
        return 500
    if radius_meters <= 3000:
        return 1200
    if radius_meters <= 6000:
        return 2500
    return 5500


def _iter_grid_ring_offsets(ring: int) -> list[tuple[int, int]]:
    offsets: list[tuple[int, int]] = []
    for x_step in range(-ring, ring + 1):
        for y_step in range(-ring, ring + 1):
            if max(abs(x_step), abs(y_step)) != ring:
                continue
            offsets.append((x_step, y_step))
    return sorted(offsets, key=lambda item: (abs(item[0]) + abs(item[1]), abs(item[0]), item[0], item[1]))


class POIServiceConfigurationError(RuntimeError):
    """Raised when the map service is not configured."""


class POIServiceError(RuntimeError):
    """Raised when the upstream map service cannot return usable POIs."""


class AmapPOIService:
    """Fetch district-level POI assets for local SEO distribution."""

    PROXY_CALLBACK = "jsonp_proxy"
    PROXY_APPNAME = "https%3A%2F%2Famap.bangban.cc%2Fdt.html"
    PROXY_USER_AGENT = "Mozilla/5.0"
    PROXY_X_REQUESTED_WITH = "com.bangban.cc"

    OFFICIAL_TEXT_SEARCH_URL = "https://restapi.amap.com/v3/place/text"
    OFFICIAL_AROUND_SEARCH_URL = "https://restapi.amap.com/v3/place/around"
    OFFICIAL_DISTRICT_SEARCH_URL = "https://restapi.amap.com/v3/config/district"

    AROUND_RADIUS_METERS = 10000
    AROUND_PAGE_SIZE = 50
    AROUND_MAX_PAGES = 3
    AROUND_TYPES = "商务住宅|楼宇|小区"

    REQUEST_TIMEOUT = 20.0
    REQUEST_RETRIES = 3

    MEGA_CITIES = {"北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "武汉", "苏州", "南京"}
    STRONG_CITIES = {"无锡", "本地城市", "常州", "宁波", "嘉兴", "东莞", "佛山", "青岛", "厦门", "合肥"}

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def amap_api_key(self) -> str:
        return load_map_provider_config().amap_api_key

    @property
    def amap_proxy_key(self) -> str:
        return load_map_provider_config().amap_proxy_key

    @property
    def amap_proxy_base_url(self) -> str:
        return load_map_provider_config().amap_proxy_base_url

    def ensure_configured(self) -> None:
        if self.amap_proxy_key.strip() and self.amap_proxy_base_url.strip():
            return
        if self.amap_api_key.strip():
            return
        raise POIServiceConfigurationError("区域资产采集服务未配置，请先补充地图密钥。")

    def fetch_pois(
        self,
        *,
        city: str,
        area_keyword: str,
        limit: int = 150,
        ring_id: str | None = None,
        scan_rounds: int = 1,
        source_batch: int = 1,
    ) -> dict[str, Any]:
        city_name = city.strip()
        area_name = area_keyword.strip()
        if not city_name or not area_name:
            raise POIServiceError("请先输入目标城市和区域关键词。")

        self.ensure_configured()
        anchor = self._resolve_anchor(city=city_name, area_keyword=area_name)
        scan_round_count = max(1, min(int(scan_rounds or 1), 25))
        batch_number = max(1, int(source_batch or 1))
        district_polyline = self._resolve_district_polyline(city=city_name, area_keyword=area_name)
        grid_centers = build_district_grid_centers(
            district_polyline or "",
            anchor_location=anchor["location"],
            grid_size_km=3.0,
            max_centers=625,
        )
        selected_centers = select_centers_for_batch(
            grid_centers,
            scan_rounds=scan_round_count,
            source_batch=batch_number,
        )
        scan_mode = "district_grid" if selected_centers else "center_expansion"
        if not selected_centers:
            selected_centers = select_expansion_centers_for_batch(
                anchor["location"],
                radius_meters=self.AROUND_RADIUS_METERS,
                scan_rounds=scan_round_count,
                source_batch=batch_number,
            ) or [anchor["location"]]
        around_raw: list[dict[str, Any]] = []
        for center_index, center_location in enumerate(selected_centers, start=1):
            batch = self._search_around_pages(
                city=city_name,
                area_keyword=area_name,
                center_location=center_location,
                limit=max(1, limit),
            )
            for raw_item in batch:
                if isinstance(raw_item, dict):
                    copied = dict(raw_item)
                    copied.setdefault("source_center", center_location)
                    copied.setdefault("source_round", ((batch_number - 1) * scan_round_count) + center_index)
                    copied.setdefault("source_batch", batch_number)
                    around_raw.append(copied)

        normalized = self._normalize_around_pois(
            around_raw,
            city=city_name,
            area_keyword=area_name,
            center_location=anchor["location"],
        )
        if not normalized:
            normalized = self._normalize_anchor_as_poi(anchor, area_keyword=area_name)

        all_poi_list = normalized[: max(1, limit * len(selected_centers))]

        return {
            "city": city_name,
            "area_keyword": area_name,
            "zone_tag": area_name,
            "ring_id": ring_id,
            "center": anchor["location"],
            "center_name": anchor["name"],
            "center_location": anchor["location"],
            "fetch_rounds": len(selected_centers),
            "source_batch": batch_number,
            "scan_mode": scan_mode,
            "district_grid_count": len(grid_centers),
            "search_centers": selected_centers,
            "poi_list": all_poi_list,
            "all_poi_list": all_poi_list,
            "core_zone": all_poi_list,
            "wealth_zone": [],
            "city_zone": [],
        }

    def build_city_deploy_plan(self, *, city: str, anchor_keyword: str | None = None) -> dict[str, Any]:
        city_name = city.strip()
        keyword = (anchor_keyword or city_name).strip()
        if not city_name:
            raise POIServiceError("请先输入目标城市。")

        self.ensure_configured()
        anchor = self._resolve_anchor(city=city_name, area_keyword=keyword)
        city_level, strategy, rings = self._infer_city_strategy(city_name)
        return {
            "city": city_name,
            "anchor_keyword": anchor_keyword.strip() if anchor_keyword else None,
            "center_name": anchor["name"],
            "center_location": anchor["location"],
            "city_level": city_level,
            "strategy": strategy,
            "rings": rings,
        }

    def _resolve_anchor(self, *, city: str, area_keyword: str) -> dict[str, str]:
        last_error: Exception | None = None
        for keyword in self._build_anchor_keywords(city=city, area_keyword=area_keyword):
            candidates: list[dict[str, str]] = []
            if self.amap_proxy_key.strip() and self.amap_proxy_base_url.strip():
                try:
                    candidates = self._search_text_via_proxy(city=city, area_keyword=keyword, limit=10)
                except POIServiceError as exc:
                    last_error = exc
                    if not self.amap_api_key.strip():
                        continue
                    logger.warning("AMap 代理文本搜索失败，回退官方接口: %s", exc)

            if not candidates and self.amap_api_key.strip():
                try:
                    candidates = self._search_text_via_official(city=city, area_keyword=keyword, limit=10)
                except POIServiceError as exc:
                    last_error = exc
                    continue

            if candidates:
                return candidates[0]

        if last_error is not None:
            raise POIServiceError("当前区域没有匹配到可用地标，请更换关键词后重试。") from last_error
        raise POIServiceError("当前区域没有匹配到可用地标，请更换关键词后重试。")

    def _resolve_district_polyline(self, *, city: str, area_keyword: str) -> str | None:
        candidates = [area_keyword, f"{city}{area_keyword}"]
        seen: set[str] = set()
        for keyword in candidates:
            keyword = keyword.strip()
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            if self.amap_proxy_key.strip() and self.amap_proxy_base_url.strip():
                try:
                    polyline = self._search_district_polyline_via_proxy(keyword=keyword)
                    if polyline:
                        return polyline
                except POIServiceError as exc:
                    if not self.amap_api_key.strip():
                        logger.warning("AMap 代理行政区边界查询失败，使用中心扩散回退: %s", exc)
                        continue
                    logger.warning("AMap 代理行政区边界查询失败，回退官方接口: %s", exc)

            if self.amap_api_key.strip():
                try:
                    polyline = self._search_district_polyline_via_official(keyword=keyword)
                    if polyline:
                        return polyline
                except POIServiceError as exc:
                    logger.warning("AMap 行政区边界查询失败，使用中心扩散回退: %s", exc)
                    continue
        return None

    def _search_district_polyline_via_official(self, *, keyword: str) -> str | None:
        payload = self._request_json_with_retries(
            url=self.OFFICIAL_DISTRICT_SEARCH_URL,
            params={
                "key": self.amap_api_key,
                "keywords": keyword,
                "subdistrict": 0,
                "extensions": "all",
            },
            channel_name="AMap 行政区边界查询",
        )
        if payload.get("status") != "1":
            raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
        return self._extract_district_polyline(payload)

    def _search_district_polyline_via_proxy(self, *, keyword: str) -> str | None:
        payload = self._request_proxy_json_with_retries(
            path="/v3/config/district",
            params={
                **self._build_proxy_common_query(),
                "keywords": keyword,
                "subdistrict": 0,
                "extensions": "all",
            },
            channel_name="AMap 代理行政区边界查询",
        )
        if payload.get("status") != "1" or str(payload.get("infocode") or "") not in {"", "10000"}:
            raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
        return self._extract_district_polyline(payload)

    def _extract_district_polyline(self, payload: dict[str, Any]) -> str | None:
        districts = payload.get("districts") or []
        if not isinstance(districts, list):
            return None
        for district in districts:
            if not isinstance(district, dict):
                continue
            polyline = str(district.get("polyline") or "").strip()
            if polyline:
                return polyline
        return None

    def _search_text_via_official(self, *, city: str, area_keyword: str, limit: int) -> list[dict[str, str]]:
        payload = self._request_json_with_retries(
            url=self.OFFICIAL_TEXT_SEARCH_URL,
            params={
                "key": self.amap_api_key,
                "keywords": area_keyword,
                "city": city,
                "citylimit": "true",
                "offset": max(1, min(limit, 50)),
                "page": 1,
                "extensions": "base",
            },
            channel_name="AMap 文本搜索",
        )
        if payload.get("status") != "1":
            raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
        return self._normalize_text_pois(payload.get("pois"))

    def _search_text_via_proxy(self, *, city: str, area_keyword: str, limit: int) -> list[dict[str, str]]:
        payload = self._request_proxy_json_with_retries(
            path="/v3/place/text",
            params={
                **self._build_proxy_common_query(),
                "keywords": area_keyword,
                "city": city,
                "citylimit": "true",
                "offset": max(1, min(limit, 50)),
                "page": 1,
                "extensions": "base",
            },
            channel_name="AMap 代理文本搜索",
        )
        if payload.get("status") != "1" or str(payload.get("infocode") or "") != "10000":
            raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
        return self._normalize_text_pois(payload.get("pois"))

    def _search_around_pages(
        self,
        *,
        city: str,
        area_keyword: str,
        center_location: str,
        limit: int,
    ) -> list[dict[str, Any]]:
        max_pages = min(self.AROUND_MAX_PAGES, max(1, (limit + self.AROUND_PAGE_SIZE - 1) // self.AROUND_PAGE_SIZE))
        merged: list[dict[str, Any]] = []

        for page in range(1, max_pages + 1):
            params = {
                "location": center_location,
                "radius": self.AROUND_RADIUS_METERS,
                "types": self.AROUND_TYPES,
                "keywords": area_keyword,
                "city": city,
                "citylimit": "true",
                "sortrule": "distance",
                "offset": self.AROUND_PAGE_SIZE,
                "page": page,
                "extensions": "base",
            }

            if self.amap_proxy_key.strip() and self.amap_proxy_base_url.strip():
                try:
                    payload = self._request_proxy_json_with_retries(
                        path="/v3/place/around",
                        params={**self._build_proxy_common_query(), **params},
                        channel_name=f"AMap 代理周边搜索 p{page}",
                    )
                    if payload.get("status") != "1" or str(payload.get("infocode") or "") != "10000":
                        raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
                except POIServiceError as exc:
                    if not self.amap_api_key.strip():
                        raise
                    logger.warning("AMap 代理周边搜索失败，回退官方接口 p%s: %s", page, exc)
                    payload = self._request_json_with_retries(
                        url=self.OFFICIAL_AROUND_SEARCH_URL,
                        params={"key": self.amap_api_key, **params},
                        channel_name=f"AMap 周边搜索 p{page}",
                    )
                    if payload.get("status") != "1":
                        raise self._map_upstream_error(str(payload.get("info") or "upstream error"))
            else:
                payload = self._request_json_with_retries(
                    url=self.OFFICIAL_AROUND_SEARCH_URL,
                    params={"key": self.amap_api_key, **params},
                    channel_name=f"AMap 周边搜索 p{page}",
                )
                if payload.get("status") != "1":
                    raise self._map_upstream_error(str(payload.get("info") or "upstream error"))

            pois = payload.get("pois", []) or []
            if not pois:
                break
            merged.extend(pois)

        return merged

    def _request_json_with_retries(self, *, url: str, params: dict[str, Any], channel_name: str) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self.REQUEST_RETRIES + 1):
            try:
                with httpx.Client(timeout=self.REQUEST_TIMEOUT, trust_env=False) as client:
                    response = client.get(url, params=params)
                    response.raise_for_status()
                    payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError("response payload must be a JSON object")
                return payload
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                logger.warning("%s 第 %s/%s 次请求失败: %s", channel_name, attempt, self.REQUEST_RETRIES, exc)
                if attempt < self.REQUEST_RETRIES:
                    time.sleep(0.4 * attempt)

        logger.exception("%s 最终请求失败", channel_name)
        raise POIServiceError("区域资产采集服务暂时不可用，请稍后重试。") from last_error

    def _request_proxy_json_with_retries(self, *, path: str, params: dict[str, Any], channel_name: str) -> dict[str, Any]:
        base_url = self.amap_proxy_base_url.rstrip("/")
        last_error: Exception | None = None
        for attempt in range(1, self.REQUEST_RETRIES + 1):
            try:
                with httpx.Client(timeout=self.REQUEST_TIMEOUT, trust_env=False) as client:
                    response = client.get(
                        f"{base_url}{path}",
                        params=params,
                        headers=self._build_proxy_headers(),
                    )
                    response.raise_for_status()
                    payload = self._parse_proxy_body(response.text)
                if not isinstance(payload, dict):
                    raise ValueError("response payload must be a JSON object")
                return payload
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                logger.warning("%s 第 %s/%s 次请求失败: %s", channel_name, attempt, self.REQUEST_RETRIES, exc)
                if attempt < self.REQUEST_RETRIES:
                    time.sleep(0.4 * attempt)

        logger.exception("%s 最终请求失败", channel_name)
        raise POIServiceError("区域资产采集服务暂时不可用，请稍后重试。") from last_error

    def _normalize_text_pois(self, raw_pois: Any) -> list[dict[str, str]]:
        normalized: list[dict[str, str]] = []
        seen: set[str] = set()
        for raw_poi in raw_pois or []:
            if not isinstance(raw_poi, dict):
                continue
            name = str(raw_poi.get("name") or "").strip()
            location = str(raw_poi.get("location") or "").strip()
            if not name or not location:
                continue
            unique_key = f"{name}::{location}"
            if unique_key in seen:
                continue
            seen.add(unique_key)
            normalized.append(
                {
                    "id": str(raw_poi.get("id") or "").strip(),
                    "name": name,
                    "address": str(raw_poi.get("address") or "").strip(),
                    "location": location,
                }
            )
        return normalized

    def _normalize_around_pois(
        self,
        raw_pois: Any,
        *,
        city: str,
        area_keyword: str,
        center_location: str,
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []

        for raw_poi in raw_pois or []:
            if not isinstance(raw_poi, dict):
                continue

            name = str(raw_poi.get("name") or "").strip()
            location = str(raw_poi.get("location") or "").strip()
            if not name or not location:
                continue

            distance_value = self._parse_distance(raw_poi.get("distance"))
            candidate = normalize_poi_record(
                {
                    "id": str(raw_poi.get("id") or "").strip(),
                    "name": name,
                    "raw_name": name,
                    "address": str(raw_poi.get("address") or "").strip(),
                    "distance": str(distance_value) if distance_value is not None else "",
                    "type": str(raw_poi.get("type") or "").strip(),
                    "location": location,
                    "keyword": area_keyword,
                    "zone_tag": area_keyword,
                    "ring": "area",
                    "zone_key": "area_pool",
                },
                city=city,
                zone_tag=area_keyword,
            )
            if candidate is not None:
                normalized.append(candidate)

        return dedupe_poi_records(normalized, city=city, zone_tag=area_keyword)

    def _normalize_anchor_as_poi(self, anchor: dict[str, str], *, area_keyword: str) -> list[dict[str, Any]]:
        return [
            {
                "id": anchor.get("id", ""),
                "name": anchor["name"],
                "address": anchor.get("address", ""),
                "distance": "0",
                "type": "",
                "location": anchor["location"],
                "keyword": area_keyword,
                "zone_tag": area_keyword,
                "ring": "area",
                "zone_key": "area_pool",
            }
        ]

    def _parse_distance(self, raw_distance: Any) -> int | None:
        try:
            value = int(str(raw_distance).strip())
        except (TypeError, ValueError):
            return None
        return value if value >= 0 else None

    def _parse_location(self, raw_location: str) -> tuple[float, float] | None:
        text = str(raw_location or "").strip()
        if "," not in text:
            return None
        x_str, y_str = text.split(",", 1)
        try:
            return float(x_str), float(y_str)
        except ValueError:
            return None

    def _infer_city_strategy(self, city: str) -> tuple[str, str, list[dict[str, Any]]]:
        if city in self.MEGA_CITIES:
            return "超一线城市", "优先覆盖核心消费圈，再向高净值生活区扩散。", [
                self._build_ring("core", "核心承接圈", 1.5, "0 - 1.5 公里", True),
                self._build_ring("premium", "高净值圈", 3.0, "1.5 - 3 公里"),
                self._build_ring("guerrilla", "游击扩散圈", 5.0, "3 公里以上"),
            ]
        if city in self.STRONG_CITIES:
            return "强同城城市", "围绕主城消费带连续覆盖，再向生活区渗透。", [
                self._build_ring("core", "核心承接圈", 1.5, "0 - 1.5 公里", True),
                self._build_ring("premium", "高净值圈", 3.0, "1.5 - 3 公里"),
                self._build_ring("guerrilla", "游击扩散圈", 4.5, "3 公里以上"),
            ]
        return "区域型城市", "先吃透区域中心，再向外围生活区稳步扩散。", [
            self._build_ring("core", "核心承接圈", 1.5, "0 - 1.5 公里", True),
            self._build_ring("premium", "高净值圈", 3.0, "1.5 - 3 公里"),
            self._build_ring("guerrilla", "游击扩散圈", 5.0, "3 公里以上"),
        ]

    def _build_ring(self, ring_id: str, label: str, radius_km: float, recommended_distance: str, is_default: bool = False) -> dict[str, Any]:
        return {
            "id": ring_id,
            "label": label,
            "radius_km": radius_km,
            "radius_meters": int(radius_km * 1000),
            "recommended_distance": recommended_distance,
            "scene": f"适合围绕{label}做连续曝光与地标挂载。",
            "douyin_tip": f"发布时优先挂载{label}内的地标，最近刷到更稳。",
            "is_default": is_default,
        }

    def _build_anchor_keywords(self, *, city: str, area_keyword: str) -> list[str]:
        candidates = [
            area_keyword,
            f"{city}{area_keyword}",
            area_keyword.replace("市", "").replace("区", "").replace("县", "").strip(),
        ]
        deduped: list[str] = []
        seen: set[str] = set()
        for item in candidates:
            keyword = item.strip()
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            deduped.append(keyword)
        return deduped

    def _build_proxy_common_query(self) -> dict[str, str]:
        return {
            "platform": "JS",
            "s": "rsv3",
            "logversion": "2.0",
            "key": self.amap_proxy_key,
            "sdkversion": "2.3.5.6",
            "appname": self.PROXY_APPNAME,
            "language": "zh_cn",
            "csid": uuid.uuid4().hex,
            "callback": self.PROXY_CALLBACK,
        }

    def _build_proxy_headers(self) -> dict[str, str]:
        return {
            "Referer": f"https://amap.bangban.cc/dt.html?time={int(time.time())}",
            "User-Agent": self.PROXY_USER_AGENT,
            "X-Requested-With": self.PROXY_X_REQUESTED_WITH,
        }

    def _parse_proxy_body(self, text: str) -> dict[str, Any]:
        body = text.strip()
        if body.startswith(("{", "[")):
            parsed = json.loads(body)
        elif "(" in body and body.endswith(")"):
            parsed = json.loads(body[body.find("(") + 1 : -1].strip())
        else:
            raise ValueError("response body is neither JSON nor JSONP")
        if not isinstance(parsed, dict):
            raise ValueError("response payload must be a JSON object")
        return parsed

    def _map_upstream_error(self, info: str) -> POIServiceError:
        normalized = info.upper()
        if "INVALID_USER_KEY" in normalized or "USERKEY" in normalized or "KEY" in normalized:
            return POIServiceError("地图密钥无效，请检查高德 Web 服务 Key。")
        if "EXCEEDED_THE_LIMIT" in normalized or "LIMIT" in normalized:
            return POIServiceError("区域资产采集额度已达上限，请更换或升级地图密钥。")
        return POIServiceError("区域资产采集暂时失败，请稍后重试。")
