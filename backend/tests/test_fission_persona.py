from __future__ import annotations

from app.api.v1.routes import fission as fission_route_module
from app.services import FissionCopilot
from app.services.llm_service import LLMService


def test_social_account_defaults_to_normal_account_level(client) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-default-account-level",
            "display_name": "default-level-account",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
        },
    )

    assert account.status_code == 201
    assert account.json()["persona_config"]["account_level"] == "normal_account"


def test_social_account_persona_patch_persists_account_level(client) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-patch-account-level",
            "display_name": "patch-level-account",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
        },
    ).json()

    patched = client.patch(
        f"/api/v1/social-accounts/{account['id']}",
        json={
            "persona_config": {
                "role_identity": "local designer",
                "speaking_tone": "direct",
                "visual_style": "shop",
                "catchphrase": "send floor plan first",
                "industry_type": "renovation",
                "target_audience": "home owners",
                "store_features": "transparent quote",
                "account_level": "main_account",
            }
        },
    )

    assert patched.status_code == 200
    refreshed = client.get(f"/api/v1/social-accounts/{account['id']}")
    assert refreshed.status_code == 200
    assert refreshed.json()["persona_config"]["account_level"] == "main_account"


def test_social_account_persona_patch_preserves_runtime_fields(client) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-patch-preserve-runtime",
            "display_name": "patch-preserve-runtime",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "persona_config": {
                "role_identity": "",
                "speaking_tone": "",
                "visual_style": "default",
                "catchphrase": "",
                "cooldown_reason": "login state invalid",
            },
        },
    ).json()

    patched = client.patch(
        f"/api/v1/social-accounts/{account['id']}",
        json={
            "persona_config": {
                "role_identity": "local designer",
                "account_level": "main_account",
                "account_level_source": "manual",
            }
        },
    )

    assert patched.status_code == 200
    persona = patched.json()["persona_config"]
    assert persona["role_identity"] == "local designer"
    assert persona["account_level"] == "main_account"
    assert persona["account_level_source"] == "manual"
    assert persona["cooldown_reason"] == "login state invalid"


def test_fission_director_script_endpoint_supports_account_personas(client, monkeypatch) -> None:
    first_account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-persona-1",
            "display_name": "designer-account",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
        },
    ).json()
    second_account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-persona-2",
            "display_name": "foreman-account",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
        },
    ).json()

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
        assert keyword == "xuzhou renovation"
        assert city == "Xuzhou"
        assert zone_tag == "Tongshan"
        assert video_duration_hint == 15
        assert target_platform == "douyin"
        assert content_type == "short_video_script"
        assert [item["account_id"] for item in account_personas] == [first_account["id"], second_account["id"]]
        assert [item["display_name"] for item in account_personas] == ["designer-account", "foreman-account"]
        assert matrix["subject"] == ["renovation price traps"]
        return {
            "keyword": keyword,
            "city": city,
            "zone_tag": zone_tag,
            "script_variants": [
                {
                    "variant_id": "variant_01",
                    "account_id": first_account["id"],
                    "post_text": "designer copy",
                    "seo_tags": ["designer", "tongshan"],
                    "subtitle_text": "designer subtitle",
                    "timeline_script": [
                        {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "designer hook"},
                        {"start_sec": 2, "end_sec": 8, "action": "add_subtitle", "content": "designer proof"},
                        {"start_sec": 8, "end_sec": 15, "action": "add_cta", "content": "designer cta"},
                    ],
                },
                {
                    "variant_id": "variant_02",
                    "account_id": second_account["id"],
                    "post_text": "foreman copy",
                    "seo_tags": ["foreman", "tongshan"],
                    "subtitle_text": "foreman subtitle",
                    "timeline_script": [
                        {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "foreman hook"},
                        {"start_sec": 2, "end_sec": 8, "action": "add_subtitle", "content": "foreman proof"},
                        {"start_sec": 8, "end_sec": 15, "action": "add_cta", "content": "foreman cta"},
                    ],
                },
            ],
        }

    monkeypatch.setattr(
        fission_route_module.llm_service,
        "generate_persona_director_script_batch",
        fake_generate_persona_director_script_batch,
    )

    response = client.post(
        "/api/fission/director-script",
        json={
            "keyword": "xuzhou renovation",
            "city": "Xuzhou",
            "zone_tag": "Tongshan",
            "account_ids": [first_account["id"], second_account["id"]],
            "video_duration_hint": 15,
            "scene": ["owners are scared of hidden price add-ons"],
            "subject": ["renovation price traps"],
            "suffix": ["must check before paying"],
            "advantage": ["see the real store and inspect the itemized quote"],
            "call_to_action": ["comment quote to get the comparison sheet"],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["keyword"] == "xuzhou renovation"
    assert len(payload["script_variants"]) == 2
    assert payload["script_variants"][0]["account_id"] == first_account["id"]
    assert payload["script_variants"][1]["account_id"] == second_account["id"]
    assert payload["script_variants"][0]["timeline_script"][0]["action"] == "add_text_card"
    assert payload["script_variants"][1]["timeline_script"][2]["action"] == "add_cta"


def test_social_account_persona_patch_persists_and_is_used_by_director_script(client, monkeypatch) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-persona-patch",
            "display_name": "本地城市设计师号",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
        },
    ).json()

    patched = client.patch(
        f"/api/v1/social-accounts/{account['id']}",
        json={
            "persona_config": {
                "role_identity": "本地城市老房改造设计师",
                "speaking_tone": "直接、讲预算细节",
                "visual_style": "shop",
                "catchphrase": "先看户型图",
                "industry_type": "本地装修",
                "target_audience": "老房翻新业主",
                "store_features": "报价透明、工地可参观",
            }
        },
    )
    assert patched.status_code == 200

    refreshed = client.get(f"/api/v1/social-accounts/{account['id']}")
    assert refreshed.status_code == 200
    assert refreshed.json()["persona_config"]["role_identity"] == "本地城市老房改造设计师"
    assert refreshed.json()["persona_config"]["store_features"] == "报价透明、工地可参观"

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
                    "post_text": "先看户型图，本地城市老房改造预算要拆开看。",
                    "seo_tags": ["本地城市装修", "老房改造"],
                    "subtitle_text": "先看户型图",
                    "timeline_script": [
                        {"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "先看户型图"},
                        {"start_sec": 2, "end_sec": 8, "action": "add_subtitle", "content": "报价透明"},
                        {"start_sec": 8, "end_sec": 12, "action": "add_cta", "content": "发户型图估预算"},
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
            "keyword": "本地城市装修",
            "city": "本地城市",
            "zone_tag": "云龙区",
            "account_ids": [account["id"]],
            "scene": ["老房翻新怕增项"],
            "subject": ["装修报价"],
            "suffix": ["先看这一条"],
            "advantage": ["报价透明、工地可参观"],
            "call_to_action": ["发送户型图做预算评估"],
        },
    )

    assert response.status_code == 200
    persona_config = captured_personas[0]["persona_config"]
    assert persona_config["role_identity"] == "本地城市老房改造设计师"
    assert persona_config["industry_type"] == "本地装修"
    assert persona_config["target_audience"] == "老房翻新业主"
    assert persona_config["store_features"] == "报价透明、工地可参观"


def test_fission_copilot_generates_account_bound_variants() -> None:
    copilot = FissionCopilot()

    batch = copilot.generate_persona_director_script_batch(
        "xuzhou renovation",
        {
            "scene": ["owners fear quote traps"],
            "subject": ["renovation price traps"],
            "suffix": ["must check before paying"],
            "advantage": ["real local store and transparent quote list"],
            "call_to_action": ["comment quote to get the template"],
        },
        city="Xuzhou",
        zone_tag="Tongshan",
        video_duration_hint=15,
        account_personas=[
            {
                "account_id": 101,
                "display_name": "designer-account",
                "persona_config": {
                    "role_identity": "designer",
                    "speaking_tone": "calm and premium",
                    "catchphrase": "layout first",
                },
            },
            {
                "account_id": 102,
                "display_name": "foreman-account",
                "persona_config": {
                    "role_identity": "foreman",
                    "speaking_tone": "direct and grounded",
                    "catchphrase": "inspect on site",
                },
            },
        ],
    )

    assert len(batch["script_variants"]) == 2
    assert batch["script_variants"][0]["account_id"] == 101
    assert batch["script_variants"][1]["account_id"] == 102
    assert batch["script_variants"][0]["post_text"] != batch["script_variants"][1]["post_text"]


def test_fission_copilot_forces_catchphrase_into_opening_or_cta() -> None:
    copilot = FissionCopilot()

    batch = copilot.generate_persona_director_script_batch(
        "xuzhou renovation",
        {
            "scene": ["owners fear quote traps"],
            "subject": ["renovation price traps"],
            "suffix": ["must check before paying"],
            "advantage": ["real local store and transparent quote list"],
            "call_to_action": ["comment quote to get the template"],
        },
        city="Xuzhou",
        zone_tag="Tongshan",
        video_duration_hint=15,
        account_personas=[
            {
                "account_id": 201,
                "display_name": "builder-account",
                "persona_config": {
                    "role_identity": "工长",
                    "speaking_tone": "直接、接地气",
                    "catchphrase": "先看现场",
                },
            }
        ],
    )

    first_variant = batch["script_variants"][0]
    opening_line = first_variant["post_text"].splitlines()[0]
    timeline_opening = first_variant["timeline_script"][0]["content"]

    assert "先看现场" in opening_line or "先看现场" in first_variant["post_text"].splitlines()[-1]
    assert "先看现场" in timeline_opening


def test_persona_director_prompt_uses_dynamic_saas_context() -> None:
    service = LLMService()

    messages = service._build_persona_director_messages(
        keyword="同城礼品选购",
        matrix={
            "scene": ["送礼前不知道怎么选"],
            "subject": ["同城礼品怎么挑"],
            "suffix": ["选前先看"],
            "advantage": ["到店上手体验更稳"],
            "call_to_action": ["评论区留用途，我给你发清单"],
        },
        city="本地城市",
        zone_tag="丁蜀",
        video_duration_hint=15,
        account_profile={
            "account_id": 301,
            "persona_config": {
                "role_identity": "佛系静雅的本地产品掌柜",
                "speaking_tone": "慢、稳、有分寸",
                "visual_style": "calm",
                "catchphrase": "慢慢看壶",
                "industry_type": "本地产品",
                "target_audience": "同城送礼人群",
                "store_features": "可到店试壶、老客复购、手作现货",
            },
        },
    )

    combined_prompt = "\n".join(message["content"] for message in messages)

    assert "本地产品" in combined_prompt
    assert "同城送礼人群" in combined_prompt
    assert "可到店试壶、老客复购、手作现货" in combined_prompt
    assert "佛系静雅的本地产品掌柜" in combined_prompt
    assert "短视频爆点运营公式" in combined_prompt
    assert "爆点开头 -> 本地痛点 -> 可信证据 -> 行动入口" in combined_prompt
    for forbidden in ("装修", "工地", "设计师", "包工头"):
        assert forbidden not in combined_prompt

