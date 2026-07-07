from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.models import GeoLBSCluster
from app.services.geo_lbs_asset_pool import persist_lbs_clusters
from app.services.poi_service import (
    AmapPOIService,
    build_district_grid_centers,
    build_expansion_centers,
    calculate_median_center,
    parse_district_polyline,
    select_expansion_centers_for_batch,
)


def test_amap_poi_service_paginates_and_tags_district_pool() -> None:
    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._payload

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def get(self, url: str, params: dict) -> FakeResponse:
            if url.endswith("/place/text"):
                assert params["city"] == "Yixing"
                assert params["keywords"] == "Dingshu"
                return FakeResponse(
                    {
                        "status": "1",
                        "pois": [
                            {
                                "id": "anchor-1",
                                "name": "Dingshu Center",
                                "address": "Central Road",
                                "location": "119.825000,31.342100",
                            }
                        ],
                    }
                )
            if url.endswith("/config/district"):
                return FakeResponse({"status": "1", "districts": []})

            assert url.endswith("/place/around")
            page = params["page"]
            assert params["location"] == "119.825000,31.342100"
            assert params["radius"] == 10000
            assert params["offset"] == 50

            page_payload = {
                1: [
                    {
                        "id": "core-1",
                        "name": "Core Plaza",
                        "address": "Central Road",
                        "location": "119.825000,31.342100",
                        "distance": "320",
                    },
                    {
                        "id": "premium-1",
                        "name": "Premium Tower",
                        "address": "Garden Road",
                        "location": "119.831000,31.345000",
                        "distance": "2200",
                    },
                ],
                2: [
                    {
                        "id": "city-1",
                        "name": "City Community",
                        "address": "Outer Ring",
                        "location": "119.845000,31.355000",
                        "distance": "4200",
                    },
                    {
                        "id": "city-2",
                        "name": "City Community",
                        "address": "Outer Ring",
                        "location": "119.845000,31.355000",
                        "distance": "4200",
                    },
                ],
                3: [],
            }
            return FakeResponse({"status": "1", "pois": page_payload[page]})

    service = AmapPOIService(
        settings=Settings(
            amap_api_key="demo-key",
            amap_base_url="https://restapi.amap.com/v3/place/text",
            amap_proxy_key="",
            amap_proxy_base_url="",
        )
    )

    import app.services.poi_service as poi_service_module

    original_httpx_client = poi_service_module.httpx.Client
    poi_service_module.httpx.Client = FakeClient
    try:
        result = service.fetch_pois(city="Yixing", area_keyword="Dingshu", limit=150)
        wealth_only = service.fetch_pois(city="Yixing", area_keyword="Dingshu", limit=150, ring_id="wealth")
    finally:
        poi_service_module.httpx.Client = original_httpx_client

    assert result["center"] == "119.825000,31.342100"
    assert result["zone_tag"] == "Dingshu"
    assert len(result["all_poi_list"]) == 3
    assert len(result["poi_list"]) == 3
    assert {item["name"] for item in result["poi_list"]} == {"Core Plaza", "Premium Tower", "City Community"}
    assert {item["zone_tag"] for item in result["poi_list"]} == {"Dingshu"}
    assert len(wealth_only["poi_list"]) == 3


def test_amap_poi_service_maps_limit_error_to_business_message() -> None:
    service = AmapPOIService(
        settings=Settings(
            amap_api_key="demo-key",
            amap_base_url="https://restapi.amap.com/v3/place/text",
            amap_proxy_key="",
            amap_proxy_base_url="",
        )
    )

    error = service._map_upstream_error("CUQPS_HAS_EXCEEDED_THE_LIMIT")

    assert "额度已达上限" in str(error)


def test_amap_poi_service_prefers_proxy_channel_and_parses_jsonp() -> None:
    class FakeResponse:
        def __init__(self, text: str) -> None:
            self.text = text

        def raise_for_status(self) -> None:
            return None

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def get(self, url: str, params: dict, headers: dict) -> FakeResponse:
            assert headers["X-Requested-With"] == "com.bangban.cc"
            if url.endswith("/v3/place/text"):
                return FakeResponse(
                    'jsonp_proxy({"status":"1","infocode":"10000","info":"OK","pois":['
                    '{"id":"anchor-1","name":"Tea Art Plaza","address":"Garden Road","location":"119.825000,31.342100"}]})'
                )
            return FakeResponse(
                'jsonp_proxy({"status":"1","infocode":"10000","info":"OK","pois":['
                '{"id":"poi-1","name":"Tea Art Plaza","address":"Garden Road","location":"119.825000,31.342100","distance":"380"}]})'
            )

    service = AmapPOIService(
        settings=Settings(
            amap_api_key="",
            amap_proxy_key="proxy-demo-key",
            amap_proxy_base_url="https://amap.bangban.cc/_AMapService",
        )
    )

    import app.services.poi_service as poi_service_module

    original_httpx_client = poi_service_module.httpx.Client
    poi_service_module.httpx.Client = FakeClient
    try:
        result = service.fetch_pois(city="Yixing", area_keyword="Dingshu", limit=50)
    finally:
        poi_service_module.httpx.Client = original_httpx_client

    assert result["center_name"] == "Tea Art Plaza"
    assert result["center_location"] == "119.825000,31.342100"
    assert len(result["core_zone"]) == 1
    assert result["core_zone"][0]["name"] == "Tea Art Plaza"


def test_amap_poi_service_normalizes_around_pois_to_parent_records() -> None:
    service = AmapPOIService(
        settings=Settings(
            amap_api_key="demo-key",
            amap_proxy_key="",
            amap_proxy_base_url="",
        )
    )

    normalized = service._normalize_around_pois(
        [
            {
                "id": "poi-a1",
                "name": "中骏云景台一期",
                "address": "云景路",
                "location": "119.820000,31.340000",
                "distance": "100",
                "type": "商务住宅;住宅区;住宅小区",
            },
            {
                "id": "poi-a2",
                "name": "中骏云景台东门",
                "address": "云景路",
                "location": "119.820200,31.340100",
                "distance": "120",
                "type": "出入口",
            },
            {
                "id": "poi-b",
                "name": "万达广场",
                "address": "中心路",
                "location": "119.830000,31.350000",
                "distance": "900",
                "type": "购物服务;购物中心",
            },
        ],
        city="本地城市",
        area_keyword="丁蜀",
        center_location="119.825000,31.342100",
    )

    assert {item["name"] for item in normalized} == {"中骏云景台", "万达广场"}
    assert all(item["parent_name"] == item["name"] for item in normalized)
    assert all(item["normalized_name"] for item in normalized)
    assert all(item["dedupe_key"] for item in normalized)
    assert all(isinstance(item["quality_score"], int) for item in normalized)


def test_calculate_median_center_uses_existing_poi_locations() -> None:
    center = calculate_median_center(
        [
            {"location": "119.810000,31.330000"},
            {"location": "119.830000,31.350000"},
            {"location": "119.820000,31.340000"},
        ]
    )

    assert center == "119.820000,31.340000"


def test_build_expansion_centers_spreads_search_points_around_center() -> None:
    centers = build_expansion_centers("119.820000,31.340000", radius_meters=3000)

    assert centers[0] == "119.820000,31.340000"
    assert len(centers) == 9
    assert len(set(centers)) == 9


def test_build_expansion_centers_can_cover_many_search_cells() -> None:
    centers = build_expansion_centers("119.820000,31.340000", radius_meters=10000, max_centers=25)

    assert centers[0] == "119.820000,31.340000"
    assert len(centers) == 25
    assert len(set(centers)) == 25


def test_build_district_grid_centers_uses_polygon_boundary() -> None:
    polyline = "119.800000,31.300000;119.900000,31.300000;119.900000,31.390000;119.800000,31.390000"
    polygons = parse_district_polyline(polyline)
    centers = build_district_grid_centers(
        polyline,
        anchor_location="119.850000,31.345000",
        grid_size_km=3.0,
        max_centers=20,
    )

    assert len(polygons) == 1
    assert centers
    assert len(centers) == len(set(centers))
    assert centers[0].startswith("119.84") or centers[0].startswith("119.85")
    assert all(119.8 < float(center.split(",")[0]) < 119.9 for center in centers)
    assert all(31.3 < float(center.split(",")[1]) < 31.39 for center in centers)


def test_select_expansion_centers_for_batch_uses_next_grid_slice() -> None:
    first_batch = select_expansion_centers_for_batch(
        "119.820000,31.340000",
        radius_meters=10000,
        scan_rounds=3,
        source_batch=1,
    )
    second_batch = select_expansion_centers_for_batch(
        "119.820000,31.340000",
        radius_meters=10000,
        scan_rounds=3,
        source_batch=2,
    )
    all_centers = build_expansion_centers("119.820000,31.340000", radius_meters=10000, max_centers=6)

    assert first_batch == all_centers[:3]
    assert second_batch == all_centers[3:6]
    assert set(first_batch).isdisjoint(second_batch)


def test_amap_poi_service_uses_district_grid_for_later_batches() -> None:
    calls: list[dict] = []
    district_polyline = "119.800000,31.300000;119.920000,31.300000;119.920000,31.420000;119.800000,31.420000"

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self._payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._payload

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def get(self, url: str, params: dict) -> FakeResponse:
            calls.append({"url": url, "params": dict(params)})
            if url.endswith("/place/text"):
                return FakeResponse(
                    {
                        "status": "1",
                        "pois": [
                            {
                                "id": "anchor-1",
                                "name": "Dingshu Center",
                                "address": "Central Road",
                                "location": "119.850000,31.345000",
                            }
                        ],
                    }
                )
            if url.endswith("/config/district"):
                return FakeResponse({"status": "1", "districts": [{"polyline": district_polyline}]})
            assert url.endswith("/place/around")
            location = params["location"]
            return FakeResponse(
                {
                    "status": "1",
                    "pois": [
                        {
                            "id": f"poi-{len(calls)}",
                            "name": f"Grid POI {len(calls)}",
                            "address": "",
                            "location": location,
                            "distance": "0",
                        }
                    ],
                }
            )

    service = AmapPOIService(
        settings=Settings(
            amap_api_key="demo-key",
            amap_proxy_key="",
            amap_proxy_base_url="",
        )
    )

    import app.services.poi_service as poi_service_module

    original_httpx_client = poi_service_module.httpx.Client
    poi_service_module.httpx.Client = FakeClient
    try:
        first = service.fetch_pois(city="Yixing", area_keyword="Dingshu", limit=20, scan_rounds=2, source_batch=1)
        second = service.fetch_pois(city="Yixing", area_keyword="Dingshu", limit=20, scan_rounds=2, source_batch=2)
    finally:
        poi_service_module.httpx.Client = original_httpx_client

    assert first["scan_mode"] == "district_grid"
    assert second["scan_mode"] == "district_grid"
    assert first["district_grid_count"] >= 4
    assert first["search_centers"]
    assert second["search_centers"]
    assert set(first["search_centers"]).isdisjoint(second["search_centers"])
    assert first["district_grid_count"] >= len(first["search_centers"])


def test_persist_lbs_clusters_reuses_duplicate_keys_in_same_batch() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)
    db_session = SessionLocal()
    clusters = [
        {
            "cluster_key": "Xuzhou_Yunlong_Wanda",
            "name": "Wanda生活圈",
            "center_location": "117.200000,34.260000",
            "bounds": {},
            "type_mix": {},
            "poi_count": 1,
            "deployable_count": 1,
            "heat_score": 10,
            "poi_list": [],
        },
        {
            "cluster_key": "Xuzhou_Yunlong_Wanda",
            "name": "Wanda生活圈",
            "center_location": "117.201000,34.261000",
            "bounds": {},
            "type_mix": {},
            "poi_count": 2,
            "deployable_count": 2,
            "heat_score": 20,
            "poi_list": [],
        },
    ]

    try:
        result = persist_lbs_clusters(
            db_session,
            license_id=None,
            city="Xuzhou",
            zone_tag="Yunlong",
            clusters=clusters,
        )
        db_session.commit()

        saved = db_session.query(GeoLBSCluster).filter_by(city="Xuzhou", zone_tag="Yunlong").all()
        assert result["cluster_count"] == 2
        assert len(saved) == 1
        assert saved[0].deployable_count == 2
    finally:
        db_session.close()
