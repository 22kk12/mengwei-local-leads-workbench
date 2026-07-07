from __future__ import annotations

from app.api.v1.routes import ai as ai_route_module
from app.services.llm_service import AIEngineError, LLMConfigurationError, LLMService, _geo_content_guidance


def test_ai_generate_stream_endpoint_returns_sse_chunks(client, monkeypatch) -> None:
    def fake_ensure_configured() -> None:
        return None

    async def fake_stream_generate_copy(keyword: str, task_type: str = "tuoci"):
        assert keyword == "婚庆布置"
        assert task_type == "tuoci"
        yield "南京婚庆布置\n"
        yield "南京婚礼现场搭建"

    monkeypatch.setattr(ai_route_module.llm_service, "ensure_configured", fake_ensure_configured)
    monkeypatch.setattr(ai_route_module.llm_service, "stream_generate_copy", fake_stream_generate_copy)

    response = client.post(
        "/api/v1/ai/generate_stream",
        json={"keyword": "婚庆布置", "task_type": "tuoci"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'data: {"content": "南京婚庆布置\\n"}' in response.text
    assert 'data: {"content": "南京婚礼现场搭建"}' in response.text
    assert 'event: done\ndata: {"status": "done"}' in response.text


def test_ai_generate_stream_endpoint_returns_clear_config_error(client, monkeypatch) -> None:
    def fake_ensure_configured() -> None:
        raise LLMConfigurationError("请先在系统设置中配置大模型算力。")

    monkeypatch.setattr(ai_route_module.llm_service, "ensure_configured", fake_ensure_configured)

    response = client.post(
        "/api/v1/ai/generate_stream",
        json={"keyword": "婚庆布置", "task_type": "tuoci"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "请先在系统设置中配置大模型算力。"


def test_ai_generate_stream_endpoint_masks_provider_errors(client, monkeypatch) -> None:
    def fake_ensure_configured() -> None:
        return None

    async def fake_stream_generate_copy(keyword: str, task_type: str = "tuoci"):
        raise AIEngineError("同城算力节点繁忙，请稍后重试 (Error: Engine_Timeout)", code="Engine_Timeout")
        yield ""  # pragma: no cover

    monkeypatch.setattr(ai_route_module.llm_service, "ensure_configured", fake_ensure_configured)
    monkeypatch.setattr(ai_route_module.llm_service, "stream_generate_copy", fake_stream_generate_copy)

    response = client.post(
        "/api/v1/ai/generate_stream",
        json={"keyword": "婚庆布置", "task_type": "tuoci"},
    )

    assert response.status_code == 200
    assert "Engine_Timeout" in response.text
    assert "Qwen" not in response.text
    assert "OpenAI" not in response.text
    assert "DashScope" not in response.text


def test_llm_service_builds_copy_prompt_for_wenan() -> None:
    service = LLMService()

    messages = service._build_messages(keyword="南京婚庆布置", task_type="wenan")

    assert messages[0]["role"] == "system"
    assert "同城增长行业大模型" in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert "生成 5 条适合本地实体商家发布短视频的高质量中文文案" in messages[1]["content"]
    assert "路人钩子 -> 本地痛点 -> 判断标准 -> 可信证据 -> 低门槛 CTA" in messages[0]["content"]
    assert "根据爆款公式裂变成干净正文" in messages[1]["content"]
    assert "不要把公式名、字段名或内部标签写进正文" in messages[1]["content"]


def test_llm_service_builds_viral_formula_prompt_for_tuoci() -> None:
    service = LLMService()

    messages = service._build_messages(keyword="南京婚庆布置", task_type="tuoci")
    combined = "\n".join(message["content"] for message in messages)

    assert "只做爆款公式语料拆解" in combined
    assert "scene=路人化0-2秒Hook场景" in combined
    assert "subject=本地痛点问题" in combined
    assert "suffix=第一句话收口爆点" in combined
    assert "advantage=判断标准/真实证据/服务边界" in combined
    assert "call_to_action=评论/私信/到店/领清单" in combined
    assert "不是最终发布文案" in combined


def test_geo_content_guidance_supports_doubao_content_types() -> None:
    article_guidance = _geo_content_guidance(target_platform="toutiao", content_type="toutiao_article")
    website_guidance = _geo_content_guidance(target_platform="website_landing_page", content_type="website_landing_page")
    map_guidance = _geo_content_guidance(target_platform="maps", content_type="map_profile")
    qa_guidance = _geo_content_guidance(target_platform="doubao", content_type="doubao_qa_simulation")

    assert "今日头条图文" in article_guidance
    assert "官网/落地页" in website_guidance
    assert "地图商户页" in map_guidance
    assert "豆包问答模拟" in qa_guidance
    assert "不代表豆包真实收录或推荐" in qa_guidance

