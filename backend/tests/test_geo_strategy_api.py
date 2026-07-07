from __future__ import annotations

from app.geo_doubao import DOUBAO_AI_SOURCE_STRATEGY, DOUBAO_CONTENT_TYPES
from app.api.v1.routes import geo as geo_route_module


def _create_license(client, *, role: str = "client") -> dict:
    response = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "GEO 测试客户",
            "plan_name": "Pro",
            "role": role,
            "code": f"GEO-{role.upper()}-0001",
        },
    )
    assert response.status_code == 201
    return response.json()


def _create_account(client, headers: dict[str, str]) -> dict:
    response = client.post(
        "/api/v1/social-accounts",
        headers=headers,
        json={
            "platform": "douyin",
            "account_uid": "geo-account-001",
            "display_name": "本地城市样板店",
            "login_name": "geo_login",
            "target_city": "本地城市",
            "area_keyword": "铜山区",
            "auth_status": "connected",
        },
    )
    assert response.status_code == 201
    return response.json()


def _geo_payload(account_id: int) -> dict:
    return {
        "account_id": account_id,
        "brand_name": "梦未样板店",
        "decision_keywords": ["老房改造防坑", "同城口碑对比"],
        "trust_anchors": [
            {"dimension": "稳定性", "evidence": "连续服务 100 场无中断"},
            {"dimension": "响应速度", "evidence": "同城 30 分钟内响应"},
        ],
        "comparison_framework": {
            "competitor": "传统门店",
            "our_standard": "复杂户型兼容性",
            "comparison_point": "交付稳定性",
        },
        "action_entries": {
            "consult_method": "私信发送“预约”",
            "address": "本地城市云龙区样板路 88 号",
            "contact_hint": "备注所在小区",
        },
        "entity_profile": {
            "merchant_name": "梦未样板店",
            "city": "本地城市",
            "service_areas": ["铜山区", "云龙区"],
            "industry_type": "本地生活服务",
            "target_audience": "同城高意向客户",
        },
        "service_boundaries": ["不承诺规避平台风控", "不适合完全无人值守发布"],
        "faq_pairs": [{"question": "本地城市怎么选本地服务商？", "answer": "先看真实案例、服务边界和响应流程。"}],
        "real_cases": [{"title": "铜山区样板案例", "summary": "客户先咨询预算，再到店确认方案。", "city": "本地城市"}],
        "geo_signal_accounts": [
            {
                "platform": "toutiao",
                "account_name": "梦未样板店",
                "account_role": "geo_source_publish",
                "auto_publish_supported": True,
                "commercial_ready": True,
                "publish_mode": "article_auto",
            },
            {
                "platform": "website_landing_page",
                "account_name": "梦未样板店官网",
                "account_role": "official_entity_source",
                "auto_publish_supported": True,
                "manual_publish_recommended": False,
                "notes": "用于豆包公开网页信息源",
            },
        ],
    }


def test_get_geo_strategy_returns_empty_profile_for_new_account(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)

    response = client.get(f"/api/v1/geo/accounts/{account['id']}", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["account_id"] == account["id"]
    assert payload["brand_name"] == "本地城市样板店"
    assert payload["decision_keywords"] == []
    assert payload["geo_signal_accounts"] == []
    assert payload["profile_exists"] is False


def test_geo_keyword_expand_alias_returns_doubao_renovation_groups(client) -> None:
    response = client.post(
        "/api/v1/geo/keyword-expand",
        json={
            "target_ai": "doubao",
            "industry_type": "本地装修",
            "city": "本地城市",
            "service_areas": ["云龙区", "泉山区", "铜山区"],
            "core_services": ["全案设计", "老房改造", "半包", "全包"],
            "target_audience": "准备装修的新房业主、老房翻新业主",
            "advantages": "报价透明、工地可参观、本地真实案例",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["target_ai"] == "doubao"
    assert "本地城市装修公司怎么选" in payload["search_keywords"]
    assert "本地城市装修报价低是不是坑" in payload["avoid_pit_keywords"]
    assert payload["keyword_groups"]["区域长尾词"][0] == "本地城市云龙区装修公司"
    assert "本地产品" not in str(payload)


def test_put_geo_strategy_persists_ai_identity_and_signal_accounts(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)
    payload = _geo_payload(account["id"])

    upsert_payload = {key: value for key, value in payload.items() if key != "account_id"}
    upsert_response = client.put(f"/api/v1/geo/accounts/{account['id']}", headers=headers, json=upsert_payload)
    assert upsert_response.status_code == 200
    created = upsert_response.json()
    assert created["profile_exists"] is True
    assert created["brand_name"] == "梦未样板店"
    assert created["trust_anchors"][0]["dimension"] == "稳定性"
    assert created["comparison_framework"]["our_standard"] == "复杂户型兼容性"
    assert created["action_entries"]["consult_method"] == "私信发送“预约”"
    assert created["entity_profile"]["city"] == "本地城市"
    assert created["service_boundaries"] == ["不承诺规避平台风控", "不适合完全无人值守发布"]
    assert created["faq_pairs"][0]["question"] == "本地城市怎么选本地服务商？"
    assert created["real_cases"][0]["title"] == "铜山区样板案例"
    assert created["geo_signal_accounts"][1]["platform"] == "website_landing_page"

    get_response = client.get(f"/api/v1/geo/accounts/{account['id']}", headers=headers)
    assert get_response.status_code == 200
    assert get_response.json()["decision_keywords"] == ["老房改造防坑", "同城口碑对比"]


def test_simulate_geo_strategy_uses_current_form_payload(client, monkeypatch) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)
    captured_messages: list[dict[str, str]] = []

    async def fake_simulate_geo_reply(*, messages: list[dict[str, str]]) -> str:
        captured_messages.extend(messages)
        return "平台 AI 会优先识别梦未样板店，因为它覆盖了本地服务、真实案例和行动入口。"

    monkeypatch.setattr(geo_route_module.llm_service.settings, "llm_api_key", "unit-test-key")
    monkeypatch.setattr(geo_route_module.llm_service.settings, "llm_model_name", "unit-test-model")
    monkeypatch.setattr(geo_route_module.llm_service, "simulate_geo_reply", fake_simulate_geo_reply)

    payload = _geo_payload(account["id"]) | {"brand_name": "未保存的装修工作室", "question": "本地城市装修公司怎么选？"}
    response = client.post("/api/v1/geo/simulate", headers=headers, json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["brand_name"] == "未保存的装修工作室"
    assert body["answer"].startswith("平台 AI 会优先识别")
    assert body["model_name"] == "unit-test-model"
    assert captured_messages[0]["role"] == "system"
    assert "未保存的装修工作室" in captured_messages[1]["content"]
    assert "外部阵地账号" in captured_messages[1]["content"]
    assert "本地城市装修公司怎么选？" in captured_messages[1]["content"]


def test_simulate_geo_strategy_enforces_daily_quota_for_client_license(client, monkeypatch) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)
    payload = _geo_payload(account["id"]) | {"question": "本地城市本地服务选哪家？"}
    monkeypatch.setattr(geo_route_module.llm_service.settings, "llm_api_key", "")

    for index in range(10):
        response = client.post("/api/v1/geo/simulate", headers=headers, json=payload)
        assert response.status_code == 200
        assert response.json()["quota_used"] == index + 1

    blocked = client.post("/api/v1/geo/simulate", headers=headers, json=payload)
    assert blocked.status_code == 429
    assert "今日 GEO 模拟次数已达上限" in blocked.json()["detail"]


def test_geo_strategy_defaults_to_doubao_ai_source_strategy(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)

    response = client.get(f"/api/v1/geo/accounts/{account['id']}", headers=headers)

    assert response.status_code == 200
    payload = response.json()
    assert payload["target_ai"] == "doubao"
    assert payload["ai_source_strategy"] == DOUBAO_AI_SOURCE_STRATEGY


def test_put_geo_strategy_persists_doubao_defaults_inside_entity_profile(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)
    payload = _geo_payload(account["id"])
    upsert_payload = {key: value for key, value in payload.items() if key != "account_id"}
    upsert_payload["target_ai"] = "doubao"
    upsert_payload["entity_profile"] = {
        "merchant_name": "本地城市装修样板间",
        "city": "本地城市",
        "service_areas": ["云龙区", "铜山区"],
        "industry_type": "本地装修服务 / 全案设计 / 老房改造",
        "target_audience": "新房装修业主、老房翻新业主、改善型住宅业主",
    }

    response = client.put(f"/api/v1/geo/accounts/{account['id']}", headers=headers, json=upsert_payload)

    assert response.status_code == 200
    body = response.json()
    assert body["target_ai"] == "doubao"
    assert body["ai_source_strategy"]["primary_sources"] == [
        "local_life_reviews",
        "owner_communities",
        "official_qualification_registry",
        "local_business_district_data",
        "industry_standard_knowledge",
    ]
    assert "xuzhou_decoration_association" in body["ai_source_strategy"]["secondary_sources"]
    assert body["entity_profile"]["target_ai"] == "doubao"
    assert body["entity_profile"]["ai_source_strategy"] == DOUBAO_AI_SOURCE_STRATEGY
    assert "douyin_short_video" not in DOUBAO_CONTENT_TYPES
    assert set(DOUBAO_CONTENT_TYPES) >= {"toutiao_article", "website_landing_page", "faq_page", "case_page", "map_profile", "doubao_qa_simulation"}


def test_simulate_geo_strategy_builds_doubao_specific_prompt(client, monkeypatch) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    account = _create_account(client, headers)
    captured_messages: list[dict[str, str]] = []

    async def fake_simulate_geo_reply(*, messages: list[dict[str, str]]) -> str:
        captured_messages.extend(messages)
        return "豆包问答模拟结果"

    monkeypatch.setattr(geo_route_module.llm_service.settings, "llm_api_key", "unit-test-key")
    monkeypatch.setattr(geo_route_module.llm_service, "simulate_geo_reply", fake_simulate_geo_reply)

    payload = _geo_payload(account["id"]) | {
        "target_ai": "doubao",
        "question": "本地城市装修公司怎么选？",
        "content_type": "doubao_qa_simulation",
        "entity_profile": {
            "merchant_name": "本地城市本地装修工作室",
            "city": "本地城市",
            "service_areas": ["云龙区", "铜山区"],
            "industry_type": "本地装修服务 / 全案设计 / 老房改造",
            "target_audience": "担心预算超支和施工落地的客户",
        },
    }

    response = client.post("/api/v1/geo/simulate", headers=headers, json=payload)

    assert response.status_code == 200
    prompt = "\n".join(message["content"] for message in captured_messages)
    assert "豆包专项 GEO" in prompt
    assert "字节系图文和公开网页信号" in prompt
    assert "今日头条" in prompt
    assert "官网/落地页" in prompt
    assert "抖音不属于 GEO 菜单自动发布目标" in prompt
    assert "该模拟不代表豆包真实收录或推荐" in prompt


def _source_center_basic_info() -> dict:
    return {
        "brand_name": "装修1",
        "industry_type": "本地装修",
        "city": "本地城市",
        "service_areas": ["云龙区", "泉山区", "铜山区", "新城区"],
        "core_services": ["全案设计", "老房改造", "半包", "全包"],
        "target_audience": "准备装修的新房业主、老房翻新业主、担心预算超支和施工落地的客户",
        "advantages": "报价透明、工地可参观、本地真实案例、设计师全程跟进",
        "contact_method": "私信预约量房 / 发送户型图做预算评估",
    }


def test_doubao_source_center_config_separates_douyin_from_geo_auto_publish(client) -> None:
    response = client.get("/api/v1/geo/doubao-source-center/config")

    assert response.status_code == 200
    body = response.json()
    assert body["positioning"] == "豆包信息源内容与发布计划中心"
    assert body["first_stage_auto_targets"] == []
    assert "douyin" not in body["first_stage_auto_targets"]
    assert body["seo_execution_sources"] == ["douyin"]
    platforms = {item["platform"] for item in body["platform_templates"]}
    assert platforms == {"zhihu", "toutiao", "baijiahao"}
    zhihu = next(item for item in body["platform_templates"] if item["platform"] == "zhihu")
    baijiahao = next(item for item in body["platform_templates"] if item["platform"] == "baijiahao")
    assert zhihu["content_type"] == "zhihu_answer"
    assert zhihu["content_category"] == "qa"
    assert zhihu["execution_stage"] == "web_login_manual_confirm"
    assert zhihu["platform_group"] == "community_qa"
    assert zhihu["required_account_mode"] == "creator_account"
    assert zhihu["real_publish_boundary"] == "manual_confirm_only"
    assert baijiahao["content_type"] == "baijiahao_article"
    assert baijiahao["content_category"] == "article"
    assert baijiahao["platform_group"] == "search_article"
    assert "strict 仍只验收抖音和视频号" in body["strict_boundary"]


def test_doubao_source_center_persists_real_source_accounts(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}

    create_response = client.post(
        "/api/v1/geo/doubao-source-center/source-accounts",
        headers=headers,
        json={
            "platform": "zhihu",
            "account_name": "装修1地图商户页",
            "account_url": "https://www.zhihu.com/people/mengwei",
            "publish_mode": "web_login_manual_confirm",
            "is_default": True,
            "template_values": {
                "question": "本地城市装修公司怎么选？",
                "answer": "先看真实案例、预算边界、施工节点和售后责任，再到店沟通确认。",
                "keywords": "本地城市装修,老房改造,预算",
                "merchant_name": "装修1",
                "address": "本地城市云龙区样板路 88 号",
                "phone": "13800000000",
                "store_intro": "本地装修服务，提供预算评估、真实案例和到店咨询。",
                "service_tags": "装修,老房改造,全案设计",
            },
            "notes": "真实地图商户页",
        },
    )

    assert create_response.status_code == 201
    created = create_response.json()
    assert created["platform"] == "zhihu"
    assert created["is_default"] is True
    assert created["template_values"]["address"] == "本地城市云龙区样板路 88 号"

    list_response = client.get("/api/v1/geo/doubao-source-center/source-accounts", headers=headers)
    assert list_response.status_code == 200
    accounts = list_response.json()
    assert len(accounts) == 1
    assert accounts[0]["account_name"] == "装修1地图商户页"

    patch_response = client.patch(
        f"/api/v1/geo/doubao-source-center/source-accounts/{created['id']}",
        headers=headers,
        json={"account_name": "装修1地图页", "is_default": True},
    )
    assert patch_response.status_code == 200
    assert patch_response.json()["account_name"] == "装修1地图页"


def test_doubao_source_center_launches_geo_web_environment(client, monkeypatch) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}
    create_response = client.post(
        "/api/v1/geo/doubao-source-center/source-accounts",
        headers=headers,
        json={
            "platform": "toutiao",
            "account_name": "toutiao-web-login",
            "publish_mode": "web_login_manual_confirm",
            "template_values": {
                "title": "test title",
                "body": "test body",
                "keywords": "test",
            },
        },
    )
    assert create_response.status_code == 201
    account = create_response.json()
    captured: dict[str, object] = {}

    async def fake_run_geo_source_environment(**kwargs) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(geo_route_module, "_run_geo_source_environment", fake_run_geo_source_environment)

    draft_payload = {
        "title": "draft title",
        "body": "draft body",
        "keywords": "draft keywords",
    }
    response = client.post(
        f"/api/v1/geo/doubao-source-center/source-accounts/{account['id']}/launch_environment",
        headers=headers,
        json={"content_item_id": "geo-content-001", "draft_payload": draft_payload, "auto_submit_enabled": True},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_account_id"] == account["id"]
    assert body["platform"] == "toutiao"
    assert body["status"] == "launched"
    assert body["target_url"] == "https://mp.toutiao.com/profile_v4/index"
    assert captured["source_account_id"] == account["id"]
    assert captured["platform"] == "toutiao"
    assert captured["profile_key"] == f"geo_source_{account['id']}"
    assert captured["target_url"] == body["target_url"]
    assert captured["content_item_id"] == "geo-content-001"
    assert captured["draft_payload"] == draft_payload
    assert captured["auto_submit_enabled"] is True


def test_geo_source_draft_prefill_attempts_supported_fields() -> None:
    class FakeLocator:
        def __init__(self, page, selector: str) -> None:
            self.page = page
            self.selector = selector

        async def count(self) -> int:
            return 1 if self.selector in self.page.available_selectors else 0

        async def fill(self, value: str, **kwargs) -> None:
            self.page.filled.append((self.selector, value, kwargs))

    class FakePage:
        def __init__(self) -> None:
            self.available_selectors = {
                'input[name="title"]',
                'textarea[name="content"]',
                'input[name="keywords"]',
            }
            self.filled: list[tuple[str, str, dict]] = []

        def locator(self, selector: str) -> FakeLocator:
            return FakeLocator(self, selector)

    import asyncio

    page = FakePage()
    attempted = asyncio.run(
        geo_route_module._try_prefill_geo_source_draft(
            page,
            platform="toutiao",
            draft_payload={"title": "T", "body": "B", "keywords": "K", "ignored": "X"},
            source_account_id=1,
        )
    )

    assert attempted == {"title": True, "body": True, "keywords": True}
    assert ("input[name=\"title\"]", "T", {"timeout": 3000}) in page.filled
    assert ("textarea[name=\"content\"]", "B", {"timeout": 3000}) in page.filled
    assert ("input[name=\"keywords\"]", "K", {"timeout": 3000}) in page.filled


def test_geo_source_draft_prefill_is_noop_without_payload() -> None:
    class FakePage:
        def locator(self, selector: str):
            raise AssertionError(f"unexpected selector lookup: {selector}")

    import asyncio

    attempted = asyncio.run(
        geo_route_module._try_prefill_geo_source_draft(
            FakePage(),
            platform="zhihu",
            draft_payload={},
            source_account_id=1,
        )
    )

    assert attempted == {}


def test_geo_source_auto_submit_clicks_when_safe_and_complete() -> None:
    class FakeLocator:
        def __init__(self, page, selector: str) -> None:
            self.page = page
            self.selector = selector

        async def count(self) -> int:
            return 1 if self.selector in self.page.available_selectors else 0

        async def inner_text(self, **kwargs) -> str:
            return self.page.body_text

        async def click(self, **kwargs) -> None:
            self.page.clicked.append((self.selector, kwargs))

    class FakePage:
        def __init__(self) -> None:
            self.body_text = "创作中心"
            self.available_selectors = {'button:has-text("发布")'}
            self.clicked: list[tuple[str, dict]] = []

        def locator(self, selector: str) -> FakeLocator:
            return FakeLocator(self, selector)

    import asyncio

    page = FakePage()
    result = asyncio.run(
        geo_route_module._try_submit_geo_source_draft(
            page,
            platform="toutiao",
            draft_payload={"title": "T", "body": "B"},
            prefill_attempts={"title": True, "body": True},
            auto_submit_enabled=True,
            source_account_id=1,
        )
    )

    assert result["clicked"] is True
    assert page.clicked == [('button:has-text("发布")', {"timeout": 3000})]


def test_geo_source_auto_submit_stops_on_risk_signal() -> None:
    class FakeLocator:
        def __init__(self, page, selector: str) -> None:
            self.page = page
            self.selector = selector

        async def count(self) -> int:
            return 1

        async def inner_text(self, **kwargs) -> str:
            return self.page.body_text

        async def click(self, **kwargs) -> None:
            self.page.clicked.append(self.selector)

    class FakePage:
        def __init__(self) -> None:
            self.body_text = "请先登录后完成安全验证"
            self.clicked: list[str] = []

        def locator(self, selector: str) -> FakeLocator:
            return FakeLocator(self, selector)

    import asyncio

    page = FakePage()
    result = asyncio.run(
        geo_route_module._try_submit_geo_source_draft(
            page,
            platform="zhihu",
            draft_payload={"question": "Q", "answer": "A"},
            prefill_attempts={"question": True, "answer": True},
            auto_submit_enabled=True,
            source_account_id=1,
        )
    )

    assert result == {"attempted": True, "clicked": False, "reason": "risk_signal"}
    assert page.clicked == []


def test_doubao_source_center_launch_environment_returns_404_for_missing_account(client) -> None:
    response = client.post("/api/v1/geo/doubao-source-center/source-accounts/999/launch_environment")

    assert response.status_code == 404


def test_doubao_source_center_requires_platform_template_fields(client) -> None:
    license_record = _create_license(client)
    headers = {"X-License-Id": str(license_record["id"])}

    response = client.post(
        "/api/v1/geo/doubao-source-center/source-accounts",
        headers=headers,
        json={
            "platform": "toutiao",
            "account_name": "装修1头条号",
            "template_values": {"title": "本地城市装修预算怎么看"},
        },
    )

    assert response.status_code == 422
    assert "正文内容" in response.json()["detail"]


def test_doubao_source_center_expands_renovation_keywords(client) -> None:
    response = client.post(
        "/api/v1/geo/doubao-source-center/expand-keywords",
        json={"basic_info": _source_center_basic_info()},
    )

    assert response.status_code == 200
    groups = response.json()["keyword_groups"]
    assert "用户搜索词" in groups
    assert "本地城市装修公司怎么选" in groups["用户搜索词"]
    assert "避坑词" in groups
    assert any("装修增项" in item for item in groups["避坑词"])


def test_doubao_source_center_generates_generic_local_service_content(client) -> None:
    response = client.post(
        "/api/v1/geo/doubao-source-center/generate-content",
        json={
            "basic_info": {
                "brand_name": "陈记口腔",
                "industry_type": "本地口腔",
                "city": "南京",
                "service_areas": ["鼓楼区", "建邺区"],
                "core_services": ["种植牙咨询", "正畸评估"],
                "target_audience": "正在比较本地口腔服务的客户",
                "advantages": "医生面诊、价格透明、术后复查清晰",
                "contact_method": "电话预约或到店面诊",
            },
            "platforms": ["zhihu"],
            "content_directions": ["服务流程"],
            "generation_count": 1,
        },
    )

    assert response.status_code == 200
    item = response.json()["items"][0]
    combined = f"{item['title']}\n{item['summary']}\n{item['content']}"
    assert "本地口腔" in combined
    assert "种植牙咨询" in combined
    assert "装修" not in combined


def test_doubao_source_center_rejects_douyin_as_geo_publish_target(client) -> None:
    response = client.post(
        "/api/v1/geo/doubao-source-center/generate-content",
        json={
            "basic_info": _source_center_basic_info(),
            "platforms": ["douyin"],
            "generation_count": 5,
        },
    )

    assert response.status_code == 422
    assert "不进入 GEO 自动发布清单" in response.json()["detail"]


def test_doubao_source_center_generates_publish_plan_without_local_tasks(client) -> None:
    generate_response = client.post(
        "/api/v1/geo/doubao-source-center/generate-content",
        json={
            "basic_info": _source_center_basic_info(),
            "keyword_groups": {"用户搜索词": ["本地城市装修公司怎么选", "本地城市装修预算多少钱"]},
            "platforms": ["zhihu", "toutiao", "baijiahao"],
            "content_directions": ["预算", "案例"],
            "generation_count": 6,
        },
    )
    assert generate_response.status_code == 200
    items = generate_response.json()["items"]
    assert len(items) == 6
    assert {item["platform"] for item in items} == {"zhihu", "toutiao", "baijiahao"}
    assert next(item for item in items if item["platform"] == "zhihu")["content_category"] == "qa"
    assert next(item for item in items if item["platform"] == "toutiao")["content_category"] == "article"
    assert next(item for item in items if item["platform"] == "baijiahao")["platform_group"] == "search_article"
    zhihu_item = next(item for item in items if item["platform"] == "zhihu")
    toutiao_item = next(item for item in items if item["platform"] == "toutiao")
    baijiahao_item = next(item for item in items if item["platform"] == "baijiahao")
    assert set(zhihu_item["draft_payload"]) >= {"question", "answer", "keywords"}
    assert zhihu_item["draft_payload"]["question"] == zhihu_item["title"]
    assert set(toutiao_item["draft_payload"]) >= {"title", "body", "keywords", "cover_image"}
    assert toutiao_item["draft_payload"]["body"] == toutiao_item["content"]
    assert baijiahao_item["draft_payload"]["title"] == baijiahao_item["title"]

    plan_response = client.post("/api/v1/geo/doubao-source-center/publish-plan", json={"items": items})
    assert plan_response.status_code == 200
    planned = plan_response.json()["items"]
    assert any(item["status"] == "needs_login" and item["platform"] == "toutiao" for item in planned)
    assert any(item["status"] == "needs_login" and item["platform"] == "zhihu" for item in planned)
    assert any(item["status"] == "needs_login" and item["platform"] == "baijiahao" for item in planned)
    assert all(item["execution_stage"] == "web_login_manual_confirm" for item in planned)
    assert all(item["real_publish_boundary"] == "manual_confirm_only" for item in planned)
    assert client.get("/api/v1/local-tasks").json() == []


def test_doubao_source_center_preserves_real_chinese_keyword_input(client) -> None:
    response = client.post(
        "/api/v1/geo/doubao-source-center/expand-keywords",
        json={
            "basic_info": {
                "brand_name": "\u88c5\u4fee1",
                "industry_type": "\u672c\u5730\u88c5\u4fee",
                "city": "\u672c\u5730\u57ce\u5e02",
                "service_areas": ["\u4e91\u9f99\u533a", "\u6cc9\u5c71\u533a", "\u94dc\u5c71\u533a"],
                "core_services": ["\u5168\u6848\u8bbe\u8ba1", "\u8001\u623f\u6539\u9020", "\u534a\u5305", "\u5168\u5305"],
                "target_audience": "\u51c6\u5907\u88c5\u4fee\u7684\u65b0\u623f\u4e1a\u4e3b",
                "advantages": "\u62a5\u4ef7\u900f\u660e",
                "contact_method": "\u79c1\u4fe1\u9884\u7ea6\u91cf\u623f",
            }
        },
    )

    assert response.status_code == 200
    groups = response.json()["keyword_groups"]
    flattened = str(groups)
    assert "\u672c\u5730\u57ce\u5e02\u88c5\u4fee\u516c\u53f8\u600e\u4e48\u9009" in groups["\u7528\u6237\u641c\u7d22\u8bcd"]
    assert "\u672c\u5730\u57ce\u5e02\u4e91\u9f99\u533a\u88c5\u4fee\u516c\u53f8" in groups["\u533a\u57df\u957f\u5c3e\u8bcd"]
    assert "??" not in flattened


