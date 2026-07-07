from __future__ import annotations


def test_seo_quality_check_blocks_generic_copy_and_accepts_grounded_copy(client) -> None:
    profile_response = client.post(
        "/api/v1/seo-training/profiles",
        json={
            "name": "本地城市装修老板资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区", "泉山区"],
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

    bad_response = client.post(
        "/api/v1/seo-training/quality-check",
        json={"text": "我们专业高效，一站式优质服务，全网最低，欢迎咨询。"},
    )

    assert bad_response.status_code == 200
    bad_payload = bad_response.json()
    assert bad_payload["ready"] is False
    assert "forbidden_promise" in bad_payload["error_codes"]
    assert "missing_target_or_pain" in bad_payload["error_codes"]

    good_response = client.post(
        "/api/v1/seo-training/quality-check",
        json={
            "text": "本地城市云龙区老房翻新业主最怕预算超支。梦未装饰做半包前先看报价边界，云龙区120平老房翻新就是先看工地再确认，最后少走增项弯路。想判断自家预算，评论区留言或发户型图做预算评估。"
        },
    )

    assert good_response.status_code == 200
    good_payload = good_response.json()
    assert good_payload["ready"] is True
    assert good_payload["score"] >= 70
    assert good_payload["required_hits"]["target_or_pain"] is True
    assert good_payload["required_hits"]["person_event_result"] is True
    assert "老房翻新" in good_payload["matched_terms"]["core_services"]


def test_geo_quality_check_requires_real_store_facts_and_blocks_ranking_promises(client) -> None:
    profile_response = client.post(
        "/api/v1/geo-role/profiles",
        json={
            "name": "本地城市装修GEO资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区", "泉山区"],
            "core_services": ["老房翻新", "半包"],
            "target_customers": ["老房翻新业主"],
            "store_advantages": ["报价透明", "工地可参观"],
            "real_cases": ["云龙区120平老房翻新"],
            "pain_points": ["怕预算超支", "怕增项"],
            "avoid_phrases": ["保证收录"],
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )
    assert profile_response.status_code == 201

    bad_response = client.post(
        "/api/v1/geo-role/quality-check",
        json={"text": "我们是本地专业团队，保证收录，保证排名，欢迎咨询。"},
    )

    assert bad_response.status_code == 200
    bad_payload = bad_response.json()
    assert bad_payload["ready"] is False
    assert "forbidden_promise" in bad_payload["error_codes"]
    assert "missing_store_advantage" in bad_payload["error_codes"]

    good_response = client.post(
        "/api/v1/geo-role/quality-check",
        json={
            "text": "梦未装饰在本地城市云龙区服务老房翻新和半包，报价透明、工地可参观。云龙区120平老房翻新案例里，业主先看材料和报价范围，再决定是否到工地复看。需要预算判断，可以发户型图做预算评估。"
        },
    )

    assert good_response.status_code == 200
    good_payload = good_response.json()
    assert good_payload["ready"] is True
    assert good_payload["required_hits"]["brand"] is True
    assert good_payload["required_hits"]["advantage"] is True
    assert "梦未装饰" in good_payload["matched_terms"]["brand"]


def test_quality_check_profile_id_must_belong_to_current_scope(client) -> None:
    response = client.post(
        "/api/v1/seo-training/quality-check",
        json={"profile_id": 999999, "text": "本地城市老房翻新业主怕预算超支，先看案例再决定。"},
    )

    assert response.status_code == 404


def test_seo_quality_check_enforces_short_video_viral_formula(client) -> None:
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

    weak_response = client.post(
        "/api/v1/seo-training/quality-check",
        json={
            "text": (
                "本地城市云龙区老房翻新业主怕预算超支，梦未装饰做半包可以解决装修预算问题，"
                "最后装修更省心，可以评论咨询。"
            )
        },
    )

    assert weak_response.status_code == 200
    weak_payload = weak_response.json()
    assert weak_payload["ready"] is False
    assert weak_payload["required_hits"]["viral_hook"] is True
    assert "missing_judging_standard" in weak_payload["error_codes"]
    assert "missing_credible_evidence" in weak_payload["error_codes"]

    strong_response = client.post(
        "/api/v1/seo-training/quality-check",
        json={
            "text": (
                "刚拿到本地城市云龙区老房翻新报价单的业主，先别只看总价。"
                "怕预算超支，就先看材料、工地和增项边界。"
                "梦未装饰做半包会先把报价透明列清楚，云龙区120平老房翻新就是先看工地再确认。"
                "想判断自家预算，评论区留言或发户型图做预算评估。"
            )
        },
    )

    assert strong_response.status_code == 200
    strong_payload = strong_response.json()
    assert strong_payload["ready"] is True
    assert strong_payload["required_hits"]["viral_hook"] is True
    assert strong_payload["required_hits"]["local_pain"] is True
    assert strong_payload["required_hits"]["judging_standard"] is True
    assert strong_payload["required_hits"]["credible_evidence"] is True
    assert strong_payload["required_hits"]["low_barrier_cta"] is True

