from __future__ import annotations


def test_seo_batch_preview_and_create_block_low_quality_copy(client, workspace_tmp_path) -> None:
    profile_response = client.post(
        "/api/v1/seo-training/profiles",
        json={
            "name": "本地城市装修老板资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区"],
            "core_services": ["老房翻新", "半包"],
            "target_customers": ["老房翻新业主"],
            "store_advantages": ["报价透明", "工地可参观"],
            "real_cases": ["云龙区120平老房翻新"],
            "pain_points": ["怕预算超支", "怕增项"],
            "avoid_phrases": ["全网最低", "保证排名"],
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )
    assert profile_response.status_code == 201

    video_file = workspace_tmp_path / "bad-copy.mp4"
    video_file.write_bytes(b"bad-copy-video")
    payload = {
        "content_quality_mode": "seo",
        "seo_training_profile_id": profile_response.json()["id"],
        "obfuscated_video_path": str(video_file),
        "city": "本地城市",
        "zone_tag": "云龙区",
        "target_poi_id": "poi-1",
        "target_poi_name": "云龙万达",
        "fission_texts": ["我们专业高效，一站式优质服务，全网最低，欢迎咨询。"],
    }

    preview_response = client.post("/api/v1/tasks/preview_batch", json=payload)
    assert preview_response.status_code == 200
    preview = preview_response.json()
    assert preview["ready"] is False
    assert any("质检未通过" in item for item in preview["missing"])

    create_response = client.post("/api/v1/tasks/create_batch", json=payload)
    assert create_response.status_code == 422
    detail = create_response.json()["detail"]
    assert detail["code"] == "content_quality_failed"
    assert detail["mode"] == "seo"
    assert client.get("/api/v1/local-tasks").json() == []


def test_seo_batch_create_accepts_grounded_copy(client, workspace_tmp_path) -> None:
    client.post(
        "/api/v1/seo-training/profiles",
        json={
            "name": "本地城市装修老板资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区"],
            "core_services": ["老房翻新", "半包"],
            "target_customers": ["老房翻新业主"],
            "store_advantages": ["报价透明", "工地可参观"],
            "real_cases": ["云龙区120平老房翻新"],
            "pain_points": ["怕预算超支", "怕增项"],
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )

    video_file = workspace_tmp_path / "good-copy.mp4"
    video_file.write_bytes(b"good-copy-video")
    response = client.post(
        "/api/v1/tasks/create_batch",
        json={
            "content_quality_mode": "seo",
            "obfuscated_video_path": str(video_file),
            "city": "本地城市",
            "zone_tag": "云龙区",
            "target_poi_id": "poi-1",
            "target_poi_name": "云龙万达",
            "fission_texts": [
                "本地城市云龙区老房翻新业主最怕预算超支。梦未装饰做半包前先看报价边界，云龙区120平老房翻新就是先看工地再确认，最后少走增项弯路。想判断自家预算，评论区留言或发户型图做预算评估。"
            ],
        },
    )

    assert response.status_code == 201
    assert response.json()["created_count"] == 1


def test_seo_batch_create_blocks_copy_without_viral_formula(client, workspace_tmp_path) -> None:
    profile_response = client.post(
        "/api/v1/seo-training/profiles",
        json={
            "name": "本地城市装修老板资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区"],
            "core_services": ["老房翻新", "半包"],
            "target_customers": ["老房翻新业主"],
            "store_advantages": ["报价透明", "工地可参观"],
            "real_cases": ["云龙区120平老房翻新"],
            "pain_points": ["怕预算超支", "怕增项"],
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )
    assert profile_response.status_code == 201

    video_file = workspace_tmp_path / "weak-formula-copy.mp4"
    video_file.write_bytes(b"weak-formula-video")
    response = client.post(
        "/api/v1/tasks/create_batch",
        json={
            "content_quality_mode": "seo",
            "seo_training_profile_id": profile_response.json()["id"],
            "obfuscated_video_path": str(video_file),
            "city": "本地城市",
            "zone_tag": "云龙区",
            "target_poi_id": "poi-1",
            "target_poi_name": "云龙万达",
            "fission_texts": [
                "本地城市云龙区老房翻新业主怕预算超支，梦未装饰做半包可以解决装修预算问题，最后装修更省心，可以评论咨询。"
            ],
        },
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "content_quality_failed"
    assert "爆款公式" in "；".join(detail["messages"])


def test_geo_source_publish_plan_disables_low_quality_content(client) -> None:
    generate_response = client.post(
        "/api/v1/geo/doubao-source-center/generate-content",
        json={
            "basic_info": {
                "brand_name": "梦未装饰",
                "industry_type": "本地装修",
                "city": "本地城市",
                "service_areas": ["云龙区"],
                "core_services": ["老房翻新", "半包"],
                "target_audience": "老房翻新业主",
                "advantages": "报价透明、工地可参观",
                "contact_method": "发户型图做预算评估",
            },
            "platforms": ["toutiao"],
            "generation_count": 1,
        },
    )
    assert generate_response.status_code == 200
    item = generate_response.json()["items"][0]
    assert "quality_ready" in item
    assert item["quality_score"] >= 0

    item["quality_ready"] = False
    item["quality_error_codes"] = ["missing_store_advantage"]
    plan_response = client.post("/api/v1/geo/doubao-source-center/publish-plan", json={"items": [item]})

    assert plan_response.status_code == 200
    planned = plan_response.json()["items"][0]
    assert planned["status"] == "disabled"
    assert "质检未通过" in planned["failure_reason"]

