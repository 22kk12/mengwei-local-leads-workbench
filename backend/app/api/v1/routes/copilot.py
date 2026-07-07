from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.core.brand import BRAND_COMPLIANCE_REPLY
from app.schemas.copilot import CopilotChatRequest
from app.services.fission_copilot import FissionCopilot
from app.services.llm_service import AIEngineError, LLMConfigurationError, LLMService


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/copilot", tags=["copilot"])
llm_service = LLMService()
fission_copilot = FissionCopilot()


def format_sse(data: dict[str, str], *, event: str | None = None) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    if event:
        return f"event: {event}\ndata: {payload}\n\n"
    return f"data: {payload}\n\n"


def build_local_fallback_reply(payload: CopilotChatRequest) -> str:
    prompt = payload.prompt.strip()
    step = payload.current_step_title.strip() or "当前步骤"
    route_title = payload.current_route_title.strip() or "当前页面"

    if any(keyword in prompt for keyword in ("拓词", "关键词", "长尾")):
        seed_keyword = (
            prompt.replace("帮我", "")
            .replace("生成", "")
            .replace("拓词", "")
            .replace("关键词", "")
            .strip()
            or "本地业务"
        )
        matrix = fission_copilot.generate_seed_matrix(seed_keyword)
        scene = "、".join(matrix["scene"][:3])
        subject = "、".join(matrix["subject"][:3])
        return (
            "云端创意引擎当前不可用，我先给你本地兜底建议。\n"
            f"当前步骤：{step}\n"
            f"先用这 3 组场景词：{scene}\n"
            f"再配这 3 组主词：{subject}\n"
            "下一步：把五维词库每列先补满 3 到 5 行，再生成 20 到 30 条高质量文案。"
        )

    if any(keyword in prompt for keyword in ("文案", "标题", "正文")):
        return (
            "云端创意引擎当前不可用，我先给你流程建议。\n"
            f"当前步骤：{step}\n"
            "先准备 1 条真实视频素材，再补齐五维语料内容组，最后只生成 20 到 30 条高质量文案，不要一口气堆几百条。"
        )

    return (
        "云端创意引擎当前不可用，已切换为本地副驾模式。\n"
        f"当前页面：{route_title}\n"
        f"当前步骤：{step}\n"
        "建议先完成本步骤的关键动作，再进入下一步。如果你要，我也可以继续在这里直接给你操作顺序、拓词方向和文案建议。"
    )


@router.post("/chat")
async def chat(payload: CopilotChatRequest) -> StreamingResponse:
    """Stream global copilot replies to the frontend assistant panel."""

    if llm_service.should_prioritize_compliance_reply(payload.prompt):

        async def compliance_stream() -> AsyncIterator[str]:
            yield format_sse({"content": BRAND_COMPLIANCE_REPLY})
            yield format_sse({"status": "done"}, event="done")

        return StreamingResponse(
            compliance_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    try:
        llm_service.ensure_configured()
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for chunk in llm_service.stream_copilot_reply(
                prompt=payload.prompt,
                history=payload.messages,
                current_step_title=payload.current_step_title,
                current_step_index=payload.current_step_index,
                current_route_title=payload.current_route_title,
            ):
                yield format_sse({"content": chunk})
            yield format_sse({"status": "done"}, event="done")
        except AIEngineError as exc:
            logger.warning("Copilot switched to local fallback: %s", exc)
            yield format_sse({"content": build_local_fallback_reply(payload)})
            yield format_sse({"status": "done"}, event="done")
        except ValueError as exc:
            logger.warning("Copilot request validation failed: %s", exc)
            yield format_sse({"message": str(exc)}, event="error")
        except Exception:
            logger.exception("Copilot stream failed unexpectedly")
            yield format_sse({"content": build_local_fallback_reply(payload)})
            yield format_sse({"status": "done"}, event="done")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
