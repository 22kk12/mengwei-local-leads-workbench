from __future__ import annotations

from app.utils.poi_filter import (
    build_poi_mount_search_candidates,
    clean_poi_list,
    dedupe_poi_records,
    get_poi_prefix_key,
    normalize_poi_parent_name,
)


def test_get_poi_prefix_key_uses_first_four_chinese_chars_after_parent_cleaning() -> None:
    assert get_poi_prefix_key("中骏云景台一期") == "中骏云景"
    assert get_poi_prefix_key("中骏云景台地下停车场") == "中骏云景"
    assert get_poi_prefix_key("ABCD-Center", prefix_len=4) == "abcdce"


def test_normalize_poi_parent_name_collapses_residential_sub_landmarks() -> None:
    raw_names = [
        "中骏云景台一期",
        "中骏云景台二期",
        "中骏云景台东门",
        "中骏云景台地下停车场",
        "中骏云景台1栋",
    ]

    assert {normalize_poi_parent_name(name) for name in raw_names} == {"中骏云景台"}


def test_normalize_poi_parent_name_collapses_commercial_building_suffixes() -> None:
    raw_names = [
        "绿地中央广场A座",
        "绿地中央广场B座",
        "绿地中央广场地下停车场",
        "绿地中央广场东门",
    ]

    assert {normalize_poi_parent_name(name) for name in raw_names} == {"绿地中央广场"}


def test_dedupe_poi_records_keeps_one_parent_for_nearby_sub_landmarks() -> None:
    records = [
        {"id": "a1", "name": "中骏云景台一期", "location": "119.820000,31.340000"},
        {"id": "a2", "name": "中骏云景台二期", "location": "119.820500,31.340200"},
        {"id": "a3", "name": "中骏云景台东门", "location": "119.820300,31.340100"},
        {"id": "a4", "name": "中骏云景台地下停车场", "location": "119.820200,31.340100"},
        {"id": "a5", "name": "中骏云景台1栋", "location": "119.820100,31.340100"},
    ]

    deduped = dedupe_poi_records(records, city="本地城市", zone_tag="丁蜀")

    assert len(deduped) == 1
    assert deduped[0]["parent_name"] == "中骏云景台"
    assert deduped[0]["name"] == "中骏云景台"
    assert deduped[0]["prefix_key"] == "中骏云景"


def test_dedupe_poi_records_merges_same_first_four_chinese_prefix() -> None:
    records = [
        {"id": "b1", "name": "保利云上东区", "location": "117.210000,34.260000"},
        {"id": "b2", "name": "保利云上西区", "location": "117.210500,34.260100"},
        {"id": "b3", "name": "保利云上南门", "location": "117.210200,34.260200"},
        {"id": "b4", "name": "保利云上地下停车场", "location": "117.210100,34.260100"},
    ]

    deduped = dedupe_poi_records(records, city="本地城市", zone_tag="云龙区")

    assert len(deduped) == 1
    assert deduped[0]["prefix_key"] == "保利云上"


def test_dedupe_poi_records_does_not_merge_different_parent_landmarks() -> None:
    records = [
        {"id": "a1", "name": "中骏云景台", "location": "119.820000,31.340000"},
        {"id": "a2", "name": "中骏世界城", "location": "119.821000,31.340500"},
        {"id": "a3", "name": "中骏天荟", "location": "119.822000,31.341000"},
    ]

    deduped = dedupe_poi_records(records, city="本地城市", zone_tag="丁蜀")

    assert {item["parent_name"] for item in deduped} == {"中骏云景台", "中骏世界城", "中骏天荟"}


def test_dedupe_poi_records_does_not_merge_same_prefix_across_far_locations() -> None:
    records = [
        {"id": "far-1", "name": "保利云上府", "location": "117.210000,34.260000"},
        {"id": "far-2", "name": "保利云上里", "location": "117.230000,34.280000"},
    ]

    deduped = dedupe_poi_records(records, city="本地城市", zone_tag="云龙区")

    assert len(deduped) == 2


def test_dedupe_poi_records_does_not_merge_same_prefix_across_zone_tags() -> None:
    yunlong = dedupe_poi_records(
        [{"id": "y-1", "name": "万达广场东区", "location": "117.210000,34.260000"}],
        city="本地城市",
        zone_tag="云龙区",
    )
    tongshan = dedupe_poi_records(
        [{"id": "t-1", "name": "万达广场西区", "location": "117.210200,34.260100"}],
        city="本地城市",
        zone_tag="铜山区",
    )

    assert len(yunlong) == 1
    assert len(tongshan) == 1
    assert yunlong[0]["dedupe_key"] != tongshan[0]["dedupe_key"]


def test_dedupe_poi_records_merges_commercial_sub_landmarks_by_prefix() -> None:
    records = [
        {"id": "g1", "name": "绿地中央广场A座", "location": "117.220000,34.270000"},
        {"id": "g2", "name": "绿地中央广场B座", "location": "117.220100,34.270100"},
        {"id": "g3", "name": "绿地中央广场东门", "location": "117.220200,34.270200"},
        {"id": "g4", "name": "绿地中央广场地下停车场", "location": "117.220100,34.270100"},
    ]

    deduped = dedupe_poi_records(records, city="本地城市", zone_tag="云龙区")

    assert len(deduped) == 1
    assert deduped[0]["parent_name"] == "绿地中央广场"


def test_clean_poi_list_keeps_parent_landmarks() -> None:
    raw_pois = ["万达广场", "吾悦广场", "绿地中央广场", "中骏云景台", "金茂府"]

    assert set(clean_poi_list(raw_pois)) == {"万达广场", "吾悦广场", "绿地中央广场", "中骏云景台", "金茂府"}


def test_clean_poi_list_filters_polluted_sub_landmarks() -> None:
    raw_pois = ["某某地下停车场", "某某1号楼", "某某东门", "某某物业中心", "某某菜鸟驿站"]

    assert clean_poi_list(raw_pois) == []


def test_dedupe_poi_records_skips_existing_parent_in_second_batch() -> None:
    existing = [
        {"id": "old-a", "name": "A小区", "location": "119.820000,31.340000"},
        {"id": "old-b", "name": "B广场", "location": "119.830000,31.350000"},
        {"id": "old-c", "name": "C中心", "location": "119.840000,31.360000"},
    ]
    new_batch = [
        {"id": "new-a1", "name": "A小区一期", "location": "119.820100,31.340100"},
        {"id": "new-a2", "name": "A小区东门", "location": "119.820200,31.340100"},
        {"id": "new-d", "name": "D花园", "location": "119.850000,31.370000"},
        {"id": "new-e", "name": "E广场", "location": "119.860000,31.380000"},
    ]

    deduped = dedupe_poi_records(
        new_batch,
        existing_records=existing,
        city="本地城市",
        zone_tag="丁蜀",
    )

    assert {item["parent_name"] for item in deduped} == {"D花园", "E广场"}


def test_build_poi_mount_search_candidates_degrades_from_parent_to_area_terms() -> None:
    candidates = build_poi_mount_search_candidates(
        {
            "name": "中骏云景台一期东门",
            "business_area": "城南商圈",
            "street": "丁蜀街道",
            "district": "本地城市市",
        },
        city="本地城市",
        zone_tag="丁蜀",
    )

    assert candidates == ["中骏云景台", "城南商圈", "丁蜀街道", "本地城市市", "丁蜀"]

