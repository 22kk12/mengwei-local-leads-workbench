from __future__ import annotations

import time

from app.api.v1.routes import business as business_route_module


def test_business_poi_assets_marks_one_km_deployable_pool(client, monkeypatch) -> None:
    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        all_pois = [
            {"id": "near-a", "name": "A小区", "location": "117.200000,34.260000"},
            {"id": "near-b", "name": "B小区", "location": "117.200500,34.260200"},
            {"id": "far-c", "name": "C广场", "location": "117.214000,34.260000"},
            {"id": "missing-location", "name": "D中心", "location": ""},
        ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    fetch_response = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})
    assert fetch_response.status_code == 200

    assets_response = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区")
    assert assets_response.status_code == 200
    payload = assets_response.json()

    assert payload["raw_count"] == 3
    assert payload["count"] == 3
    assert payload["deployable_count"] == 2
    assert payload["min_spacing_meters"] == 1000
    assert payload["cluster_count"] >= 1
    assert payload["zone_options"][0]["count"] == 3
    assert payload["zone_options"][0]["deployable_count"] == 2
    deployable_by_name = {item["name"]: item["deployable"] for item in payload["poi_list"]}
    assert deployable_by_name == {
        "A小区": True,
        "B小区": False,
        "C广场": True,
    }


def test_business_poi_fetch_persists_assets_for_account(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-poi"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-poi-001",
            "target_city": "Yixing",
            "area_keyword": "Dingshu",
        },
    ).json()

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        assert city == "Yixing"
        assert area_keyword == "Dingshu"
        assert ring_id == "core"
        core_poi = {
            "id": "poi-001",
            "name": "Dingshu CBD",
            "address": "Central Road",
            "distance": "320",
            "location": "119.825000,31.342100",
            "ring": "core",
        }
        return {
            "city": city,
            "area_keyword": area_keyword,
            "center": "119.825000,31.342100",
            "center_name": "Dingshu Center",
            "center_location": "119.825000,31.342100",
            "poi_list": [core_poi],
            "all_poi_list": [
                core_poi,
                {
                    "id": "poi-002",
                    "name": "Tea Art Plaza",
                    "address": "Garden Road",
                    "distance": "1860",
                    "location": "119.805000,31.330000",
                    "ring": "premium",
                },
                {
                    "id": "poi-003",
                    "name": "City Garden",
                    "address": "Outer Road",
                    "distance": "4200",
                    "location": "119.845000,31.360000",
                    "ring": "guerrilla",
                },
            ],
            "core_zone": [core_poi],
            "wealth_zone": [
                {
                    "id": "poi-002",
                    "name": "Tea Art Plaza",
                    "address": "Garden Road",
                    "distance": "1860",
                    "location": "119.805000,31.330000",
                    "ring": "premium",
                }
            ],
            "city_zone": [
                {
                    "id": "poi-003",
                    "name": "City Garden",
                    "address": "Outer Road",
                    "distance": "4200",
                    "location": "119.845000,31.360000",
                    "ring": "guerrilla",
                }
            ],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    response = client.post(
        "/api/v1/business/poi/fetch",
        json={
            "account_id": account["id"],
            "city": "Yixing",
            "area_keyword": "Dingshu",
            "ring_id": "core",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert payload["center"] == "119.825000,31.342100"
    assert payload["center_name"] == "Dingshu Center"
    assert payload["poi_list"][0]["name"] == "Dingshu CBD"
    assert payload["core_zone"][0]["name"] == "Dingshu CBD"
    assert payload["wealth_zone"][0]["name"] == "Tea Art Plaza"
    assert payload["city_zone"][0]["name"] == "City Garden"
    assert payload["ring_id"] == "core"

    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["target_city"] == "Yixing"
    assert refreshed_account["area_keyword"] == "Dingshu"
    assert refreshed_account["geo_center"]["location"] == "119.825000,31.342100"
    assert len(refreshed_account["poi_data"]) == 3


def test_business_poi_fetch_returns_404_when_account_missing(client) -> None:
    response = client.post(
        "/api/v1/business/poi/fetch",
        json={
            "account_id": 999999,
            "city": "Yixing",
            "area_keyword": "Dingshu",
        },
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "SocialAccount 999999 not found"


def test_business_poi_fetch_appends_only_new_parent_pois_on_second_batch(client, monkeypatch) -> None:
    calls = {"count": 0}
    observed_source_batches: list[int | None] = []

    def fake_fetch_pois(
        *,
        city: str,
        area_keyword: str,
        ring_id: str | None = None,
        scan_rounds: int = 1,
        source_batch: int | None = None,
    ):
        calls["count"] += 1
        observed_source_batches.append(source_batch)
        if calls["count"] == 1:
            all_pois = [
                {"id": "old-a", "name": "A小区", "location": "119.820000,31.340000"},
                {"id": "old-b", "name": "B广场", "location": "119.830000,31.350000"},
                {"id": "old-c", "name": "C中心", "location": "119.840000,31.360000"},
            ]
        else:
            all_pois = [
                {"id": "new-a1", "name": "A小区一期", "location": "119.820100,31.340100"},
                {"id": "new-a2", "name": "A小区东门", "location": "119.820200,31.340100"},
                {"id": "new-d", "name": "D花园", "location": "119.850000,31.370000"},
                {"id": "new-e", "name": "E广场", "location": "119.860000,31.380000"},
            ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "119.825000,31.342100",
            "center_name": "Dingshu Center",
            "center_location": "119.825000,31.342100",
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    first_response = client.post(
        "/api/v1/business/poi/fetch",
        json={"city": "本地城市", "area_keyword": "丁蜀"},
    )
    second_response = client.post(
        "/api/v1/business/poi/fetch",
        json={"city": "本地城市", "area_keyword": "丁蜀"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    first_payload = first_response.json()
    second_payload = second_response.json()
    assert first_payload["source_batch"] == 1
    assert first_payload["batch_label"] == "丁蜀第1轮"
    assert first_payload["completed_batches"] == 1
    assert first_payload["zone_asset_count"] == 3
    assert observed_source_batches == [1, 2]
    assert second_payload["count"] == 2
    assert second_payload["source_batch"] == 2
    assert second_payload["batch_label"] == "丁蜀第2轮"
    assert second_payload["completed_batches"] == 2
    assert second_payload["zone_asset_count"] == 5
    assert second_payload["zone_deployable_count"] >= 1
    assert 0 < second_payload["coverage_rate"] <= 1

    assets_response = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=丁蜀")
    assert assets_response.status_code == 200
    payload = assets_response.json()
    assert payload["count"] == 5
    assert payload["completed_batches"] == 2
    assert payload["latest_source_batch"] == 2
    assert 0 < payload["coverage_rate"] <= 1
    assert payload["zone_options"][0]["completed_batches"] == 2
    assert payload["zone_options"][0]["latest_source_batch"] == 2
    batch_by_name = {item["name"]: item["source_batch"] for item in payload["poi_list"]}
    assert batch_by_name["A小区"] == 1
    assert batch_by_name["D花园"] == 2
    assert {item["name"] for item in payload["poi_list"]} == {"A小区", "B广场", "C中心", "D花园", "E广场"}


def test_business_city_deploy_plan_returns_recommended_rings(client, monkeypatch) -> None:
    def fake_build_city_deploy_plan(*, city: str, anchor_keyword: str | None):
        assert city == "Yixing"
        assert anchor_keyword == "Dingshu"
        return {
            "city": "Yixing",
            "anchor_keyword": "Dingshu",
            "center_name": "Dingshu Center",
            "center_location": "119.825000,31.342100",
            "city_level": "regional",
            "strategy": "Focus on the core tea culture districts first.",
            "rings": [
                {
                    "id": "core",
                    "label": "Core Ring",
                    "radius_km": 1.5,
                    "radius_meters": 1500,
                    "recommended_distance": "1-2 km",
                    "scene": "Primary traffic interception area",
                    "douyin_tip": "Prefer dense city center landmarks",
                    "is_default": True,
                },
                {
                    "id": "premium",
                    "label": "Premium Ring",
                    "radius_km": 3.5,
                    "radius_meters": 3500,
                    "recommended_distance": "2-4 km",
                    "scene": "High net-worth residential coverage",
                    "douyin_tip": "Mix in strong living districts",
                    "is_default": False,
                },
            ],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "build_city_deploy_plan", fake_build_city_deploy_plan)

    response = client.post(
        "/api/v1/business/city/deploy-plan",
        json={"city": "Yixing", "anchor_keyword": "Dingshu"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["center_name"] == "Dingshu Center"
    assert payload["center_location"] == "119.825000,31.342100"
    assert payload["rings"][0]["is_default"] is True


def test_business_poi_assets_lists_zone_options_and_items(client, monkeypatch) -> None:
    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "铜山中心",
            "center_location": "117.200000,34.260000",
            "poi_list": [],
            "all_poi_list": [
                {
                    "id": "poi-a",
                    "name": "铜山万达",
                    "address": "北京路 1 号",
                    "distance": "800",
                    "location": "117.210000,34.265000",
                },
                {
                    "id": "poi-b",
                    "name": "铜山吾悦",
                    "address": "大学路 9 号",
                    "distance": "1500",
                    "location": "117.220000,34.275000",
                },
            ],
            "core_zone": [],
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    fetch_response = client.post(
        "/api/v1/business/poi/fetch",
        json={
            "city": "本地城市",
            "area_keyword": "铜山区",
        },
    )
    assert fetch_response.status_code == 200

    assets_response = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=铜山区")
    assert assets_response.status_code == 200
    payload = assets_response.json()
    assert payload["count"] == 2
    assert payload["selected_city"] == "本地城市"
    assert payload["selected_zone_tag"] == "铜山区"
    assert payload["zone_options"][0]["zone_tag"] == "铜山区"
    assert {item["name"] for item in payload["poi_list"]} == {"铜山万达", "铜山吾悦"}


def test_business_poi_fetch_collapses_same_prefix_parent_pois(client, monkeypatch) -> None:
    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        all_pois = [
            {"id": "zj-1", "name": "中骏云景台一期", "location": "117.200000,34.260000", "type": "小区"},
            {"id": "zj-2", "name": "中骏云景台二期", "location": "117.200100,34.260100", "type": "小区"},
            {"id": "zj-3", "name": "中骏云景台东门", "location": "117.200200,34.260100", "type": "出入口"},
            {"id": "zj-4", "name": "中骏云景台地下停车场", "location": "117.200300,34.260100", "type": "停车场"},
            {"id": "zj-5", "name": "中骏云景台物业中心", "location": "117.200400,34.260100", "type": "物业"},
            {"id": "zj-6", "name": "中骏云景台1号楼", "location": "117.200500,34.260100", "type": "楼栋"},
        ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    response = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["raw_count"] == 6
    assert payload["final_parent_count"] == 1
    assert payload["prefix_dedupe_count"] >= 5
    assert payload["all_poi_list"][0]["name"] == "中骏云景台"

    assets_response = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区")
    assert assets_response.status_code == 200
    assert assets_response.json()["poi_list"][0]["name"] == "中骏云景台"


def test_business_poi_assets_delete_single_and_zone(client, monkeypatch) -> None:
    batches = [
        [
            {"id": "d-1", "name": "D花园", "location": "117.210000,34.260000"},
            {"id": "e-1", "name": "E广场", "location": "117.224000,34.260000"},
        ],
        [
            {"id": "f-1", "name": "F中心", "location": "117.238000,34.260000"},
            {"id": "g-1", "name": "G公园", "location": "117.252000,34.260000"},
        ],
    ]

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        all_pois = batches.pop(0)
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    first_fetch = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})
    assert first_fetch.status_code == 200
    assets = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区").json()["poi_list"]
    assert len(assets) == 2

    delete_response = client.delete(f"/api/v1/business/poi/{assets[0]['id']}")
    assert delete_response.status_code == 204
    after_single_delete = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区").json()
    assert after_single_delete["count"] == 1

    second_fetch = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})
    assert second_fetch.status_code == 200
    bulk_response = client.delete("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区")
    assert bulk_response.status_code == 200
    assert bulk_response.json()["deleted_count"] == 3

    after_bulk_delete = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区").json()
    assert after_bulk_delete["count"] == 0


def test_business_poi_fetch_stores_only_spacing_safe_pois(client, monkeypatch) -> None:
    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        all_pois = [
            {"id": "near-a", "name": "A小区", "location": "117.200000,34.260000"},
            {"id": "near-b", "name": "B小区", "location": "117.200500,34.260200"},
            {"id": "far-c", "name": "C广场", "location": "117.214000,34.260000"},
        ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "fetch_rounds": scan_rounds,
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    response = client.post(
        "/api/v1/business/poi/fetch",
        json={"city": "本地城市", "area_keyword": "云龙区", "scan_rounds": 3},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 3
    assert payload["stored_count"] == 3
    assert payload["cluster_count"] >= 1
    assert payload["min_spacing_meters"] == 1000
    assert payload["fetch_rounds"] == 3
    assert {item["name"] for item in payload["all_poi_list"]} == {"A小区", "B小区", "C广场"}

    assets_payload = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区").json()
    assert assets_payload["count"] == 3
    assert assets_payload["deployable_count"] == 2
    assert {item["name"] for item in assets_payload["poi_list"]} == {"A小区", "B小区", "C广场"}


def test_business_poi_fetch_accepts_more_scan_rounds(client, monkeypatch) -> None:
    observed = {}

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        observed["scan_rounds"] = scan_rounds
        all_pois = [
            {"id": f"poi-{index}", "name": f"{index}号点", "location": f"117.{200 + index:06d},34.260000"}
            for index in range(1, 6)
        ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "fetch_rounds": scan_rounds,
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    response = client.post(
        "/api/v1/business/poi/fetch",
        json={"city": "本地城市", "area_keyword": "云龙区", "scan_rounds": 25},
    )

    assert response.status_code == 200
    assert observed["scan_rounds"] == 25
    assert response.json()["fetch_rounds"] == 25


def test_business_poi_fetch_second_round_accumulates_only_far_new_pois(client, monkeypatch) -> None:
    batches = [
        [
            {"id": "old-a", "name": "A小区", "location": "117.200000,34.260000"},
            {"id": "old-c", "name": "C广场", "location": "117.214000,34.260000"},
        ],
        [
            {"id": "near-a", "name": "A花园", "location": "117.200300,34.260100"},
            {"id": "new-d", "name": "D中心", "location": "117.228000,34.260000"},
            {"id": "new-e", "name": "E公园", "location": "117.242000,34.260000"},
        ],
    ]

    def fake_fetch_pois(*, city: str, area_keyword: str, ring_id: str | None = None, scan_rounds: int = 1):
        all_pois = batches.pop(0)
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.200000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.200000,34.260000",
            "fetch_rounds": scan_rounds,
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    first_response = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})
    second_response = client.post("/api/v1/business/poi/fetch", json={"city": "本地城市", "area_keyword": "云龙区"})

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    first_payload = first_response.json()
    second_payload = second_response.json()
    assert first_payload["source_batch"] == 1
    assert second_payload["source_batch"] == 2
    assert second_payload["batch_label"] == "云龙区第2轮"
    assert second_payload["count"] == 3
    assert second_payload["completed_batches"] == 2
    assert second_payload["zone_asset_count"] == 5
    assert second_payload["zone_deployable_count"] == 4
    assert second_payload["cluster_count"] >= 1

    assets_payload = client.get("/api/v1/business/poi/assets?city=本地城市&zone_tag=云龙区").json()
    assert assets_payload["count"] == 5
    assert assets_payload["deployable_count"] == 4
    assert assets_payload["completed_batches"] == 2
    assert assets_payload["latest_source_batch"] == 2
    assert {item["source_batch"] for item in assets_payload["poi_list"]} == {1, 2}
    assert {item["name"] for item in assets_payload["poi_list"]} == {"A小区", "A花园", "C广场", "D中心", "E公园"}


def test_business_poi_fetch_job_runs_in_background(client, monkeypatch) -> None:
    def fake_fetch_pois(
        *,
        city: str,
        area_keyword: str,
        ring_id: str | None = None,
        scan_rounds: int = 1,
        source_batch: int = 1,
    ):
        all_pois = [
            {"id": "job-poi-001", "name": "云龙万达广场", "location": "117.220000,34.260000"},
            {"id": "job-poi-002", "name": "云龙写字楼", "location": "117.235000,34.260000"},
        ]
        return {
            "city": city,
            "area_keyword": area_keyword,
            "zone_tag": area_keyword,
            "center": "117.220000,34.260000",
            "center_name": "云龙中心",
            "center_location": "117.220000,34.260000",
            "fetch_rounds": scan_rounds,
            "source_batch": source_batch,
            "poi_list": all_pois,
            "all_poi_list": all_pois,
            "core_zone": all_pois,
            "wealth_zone": [],
            "city_zone": [],
        }

    monkeypatch.setattr(business_route_module.amap_poi_service, "fetch_pois", fake_fetch_pois)

    create_response = client.post(
        "/api/v1/business/poi/fetch-jobs",
        json={"city": "本地城市", "area_keyword": "云龙区", "scan_rounds": 2},
    )
    assert create_response.status_code == 202
    job_id = create_response.json()["job_id"]

    payload = None
    for _ in range(20):
        status_response = client.get(f"/api/v1/business/poi/fetch-jobs/{job_id}")
        assert status_response.status_code == 200
        payload = status_response.json()
        if payload["status"] == "succeeded":
            break
        time.sleep(0.05)

    assert payload is not None
    assert payload["status"] == "succeeded"
    assert payload["progress_percent"] == 100
    assert payload["result"]["city"] == "本地城市"
    assert payload["result"]["area_keyword"] == "云龙区"
    assert payload["result"]["count"] == 2

