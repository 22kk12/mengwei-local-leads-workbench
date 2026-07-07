from __future__ import annotations

from app.api.v1.routes import fission as fission_route_module
from app.services.llm_service import LLMConfigurationError


def _create_training_profile(client, headers: dict[str, str] | None = None) -> dict:
    response = client.post(
        "/api/v1/seo-training/profiles",
        headers=headers or {},
        json={
            "name": "本地城市装修老板资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区", "泉山区"],
            "core_services": ["老房翻新", "半包", "全案设计"],
            "target_customers": ["老房翻新业主", "准备装修的新房业主"],
            "store_advantages": ["报价透明", "工地可参观", "本地真实案例"],
            "real_cases": ["云龙区 120 平老房翻新，业主先看工地再定半包"],
            "pain_points": ["怕预算超支", "怕增项", "怕施工落不了地"],
            "avoid_phrases": ["全网最低", " guaranteed ranking "],
            "seo_prompt_rules": "按什么人-什么事-什么结果来写，口语化，营销味不要重。",
            "geo_prompt_rules": "只讲真实门店优势、真实案例和服务边界。",
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_geo_role_profile(client, headers: dict[str, str] | None = None) -> dict:
    response = client.post(
        "/api/v1/geo-role/profiles",
        headers=headers or {},
        json={
            "name": "本地城市装修GEO资料",
            "industry_type": "本地装修",
            "brand_name": "梦未装饰",
            "city": "本地城市",
            "service_areas": ["云龙区", "泉山区"],
            "core_services": ["老房翻新", "半包", "全案设计"],
            "target_customers": ["老房翻新业主", "准备装修的新房业主"],
            "store_advantages": ["报价透明", "工地可参观", "本地真实案例"],
            "real_cases": ["云龙区 120 平老房翻新，业主先看工地再定半包"],
            "pain_points": ["怕预算超支", "怕增项", "怕施工落不了地"],
            "avoid_phrases": ["保证收录", "全网最低"],
            "geo_prompt_rules": "只讲真实门店优势、真实案例和服务边界。",
            "contact_method": "发户型图做预算评估",
            "is_active": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_seo_training_profile_crud_and_active_profile(client) -> None:
    profile = _create_training_profile(client)

    active_response = client.get("/api/v1/seo-training/active")
    assert active_response.status_code == 200
    assert active_response.json()["id"] == profile["id"]
    assert active_response.json()["brand_name"] == "梦未装饰"

    patched = client.patch(
        f"/api/v1/seo-training/profiles/{profile['id']}",
        json={"store_advantages": ["报价透明", "工地可参观", "设计师全程跟进"]},
    )
    assert patched.status_code == 200
    assert patched.json()["store_advantages"] == ["报价透明", "工地可参观", "设计师全程跟进"]

    listed = client.get("/api/v1/seo-training/profiles")
    assert listed.status_code == 200
    assert listed.json()[0]["name"] == "本地城市装修老板资料"


def test_fission_assist_uses_active_training_profile_when_llm_unavailable(client, monkeypatch) -> None:
    _create_training_profile(client)

    async def fake_generate_fission_matrix(*args, **kwargs):
        raise LLMConfigurationError("unit test no key")

    monkeypatch.setattr(fission_route_module.llm_service, "generate_fission_matrix", fake_generate_fission_matrix)

    response = client.post("/api/v1/fission/assist", json={"keyword": "装修"})

    assert response.status_code == 200
    payload = response.json()
    combined = str(payload)
    assert "本地城市" in combined
    assert "老房翻新" in combined
    assert "预算超支" in combined
    assert "云龙区 120 平老房翻新" in combined
    assert "本地产品" not in combined


def test_fission_director_script_passes_training_context_to_persona_generation(client, monkeypatch) -> None:
    profile = _create_training_profile(client)
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-training-profile",
            "display_name": "本地城市设计师号",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
        },
    ).json()
    captured_personas: list[dict[str, object]] = []

    async def fake_generate_persona_director_script_batch(
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        account_personas: list[dict[str, object]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> dict[str, object]:
        captured_personas.extend(account_personas)
        return {
            "keyword": keyword,
            "city": city,
            "zone_tag": zone_tag,
            "script_variants": [
                {
                    "variant_id": "variant_01",
                    "account_id": account["id"],
                    "post_text": "梦未装饰只讲真实预算和工地。",
                    "seo_tags": ["本地城市装修", "老房翻新"],
                    "subtitle_text": "老房翻新先看预算边界",
                    "timeline_script": [
                        {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "先别急着签"},
                        {"start_sec": 2, "end_sec": 8, "action": "add_subtitle", "content": "看预算和工地"},
                        {"start_sec": 8, "end_sec": 12, "action": "add_cta", "content": "发户型图评估"},
                    ],
                }
            ],
        }

    monkeypatch.setattr(
        fission_route_module.llm_service,
        "generate_persona_director_script_batch",
        fake_generate_persona_director_script_batch,
    )

    response = client.post(
        "/api/v1/fission/director-script",
        json={
            "keyword": "装修",
            "city": "本地城市",
            "zone_tag": "云龙区",
            "account_ids": [account["id"]],
            "training_profile_id": profile["id"],
            "scene": ["刚拿房怕预算超支"],
            "subject": ["老房翻新怎么避坑"],
            "suffix": ["先看预算边界"],
            "advantage": ["工地可参观"],
            "call_to_action": ["发户型图评估"],
        },
    )

    assert response.status_code == 200
    assert captured_personas
    training_context = captured_personas[0]["training_profile"]
    assert isinstance(training_context, dict)
    assert training_context["brand_name"] == "梦未装饰"
    assert "怕预算超支" in training_context["pain_points"]


def test_geo_keyword_expand_uses_active_geo_role_profile(client) -> None:
    _create_training_profile(client)
    _create_geo_role_profile(client)

    response = client.post(
        "/api/v1/geo/keyword-expand",
        json={
            "target_ai": "doubao",
            "geo_role_profile_id": None,
            "basic_info": {"industry_type": "本地装修"},
        },
    )

    assert response.status_code == 200
    payload = response.json()
    combined = str(payload)
    assert "本地城市装修公司怎么选" in combined
    assert "本地城市云龙区装修公司" in combined
    assert "老房翻新" in combined
    assert "预算超支" in combined
    assert "云龙区 120 平老房翻新" in combined

