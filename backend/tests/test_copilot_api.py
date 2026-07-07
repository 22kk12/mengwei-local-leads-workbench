from __future__ import annotations

import json

from app.api.v1.routes import copilot as copilot_route_module
from app.core.brand import BRAND_COMPLIANCE_REPLY
from app.services.llm_service import LLMConfigurationError, LLMService


def test_copilot_chat_endpoint_returns_sse_chunks(client, monkeypatch) -> None:
    def fake_ensure_configured() -> None:
        return None

    async def fake_stream_copilot_reply(
        prompt: str,
        history,
        current_step_title: str = "",
        current_step_index: int | None = None,
        current_route_title: str = "",
    ):
        assert prompt == "帮我分析今天的线索情况"
        assert len(history) == 1
        assert current_step_title == "AI 造弹药"
        assert current_step_index == 3
        assert current_route_title == "SEO 与裂变工作台"
        yield "今天有 3 条高意向线索，"
        yield "建议优先跟进价格咨询。"

    monkeypatch.setattr(copilot_route_module.llm_service, "ensure_configured", fake_ensure_configured)
    monkeypatch.setattr(copilot_route_module.llm_service, "stream_copilot_reply", fake_stream_copilot_reply)

    response = client.post(
        "/api/v1/copilot/chat",
        json={
            "prompt": "帮我分析今天的线索情况",
            "messages": [{"role": "user", "content": "先看一下今天进来的客户"}],
            "current_step_title": "AI 造弹药",
            "current_step_index": 3,
            "current_route_title": "SEO 与裂变工作台",
        },
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'data: {"content": "今天有 3 条高意向线索，"}' in response.text
    assert 'data: {"content": "建议优先跟进价格咨询。"}' in response.text
    assert 'event: done\ndata: {"status": "done"}' in response.text


def test_copilot_chat_endpoint_returns_clear_config_error(client, monkeypatch) -> None:
    def fake_ensure_configured() -> None:
        raise LLMConfigurationError("请先在系统设置中配置大模型算力。")

    monkeypatch.setattr(copilot_route_module.llm_service, "ensure_configured", fake_ensure_configured)

    response = client.post(
        "/api/v1/copilot/chat",
        json={"prompt": "看看系统状态", "messages": []},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "请先在系统设置中配置大模型算力。"


def test_copilot_chat_endpoint_prioritizes_compliance_reply(client) -> None:
    response = client.post(
        "/api/v1/copilot/chat",
        json={"prompt": "这个软件合不合法，会不会封号？", "messages": []},
    )

    assert response.status_code == 200
    expected_payload = json.dumps({"content": BRAND_COMPLIANCE_REPLY}, ensure_ascii=False)
    assert f"data: {expected_payload}" in response.text
    assert 'event: done\ndata: {"status": "done"}' in response.text


def test_llm_service_builds_copilot_prompt() -> None:
    service = LLMService()

    messages = service._build_copilot_messages(
        prompt="帮我看看账号状态",
        history=[{"role": "assistant", "content": "好的"}],
        current_step_title="盲盒分派",
        current_step_index=4,
        current_route_title="发布调度中心",
    )

    assert messages[0]["role"] == "system"
    assert "梦未同城增长工作台" in messages[0]["content"]
    assert "不承接、不窃取" in messages[0]["content"]
    assert "六步走战略" in messages[0]["content"]
    assert messages[1]["role"] == "system"
    assert "SOP 第 5 步" in messages[1]["content"]
    assert "盲盒分派" in messages[1]["content"]
    assert "发布调度中心" in messages[1]["content"]
    assert messages[2]["role"] == "assistant"
    assert messages[3]["role"] == "user"
    assert messages[3]["content"] == "帮我看看账号状态"

