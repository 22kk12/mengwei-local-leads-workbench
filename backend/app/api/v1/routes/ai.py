from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.schemas.ai import AIGenerateStreamRequest
from app.services.llm_service import AIEngineError, LLMConfigurationError, LLMService


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])
llm_service = LLMService()


def format_sse(data: dict[str, str], *, event: str | None = None) -> str:
    payload = json.dumps(data, ensure_ascii=False)
    if event:
        return f"event: {event}\ndata: {payload}\n\n"
    return f"data: {payload}\n\n"


@router.post("/generate_stream")
async def generate_stream(payload: AIGenerateStreamRequest) -> StreamingResponse:
    """Stream AI output to the frontend with SSE."""

    try:
        llm_service.ensure_configured()
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for chunk in llm_service.stream_generate_copy(
                keyword=payload.keyword,
                task_type=payload.task_type,
            ):
                yield format_sse({"content": chunk})
            yield format_sse({"status": "done"}, event="done")
        except ValueError as exc:
            logger.warning("AI generation request validation failed: %s", exc)
            yield format_sse({"message": str(exc)}, event="error")
        except AIEngineError as exc:
            logger.warning("AI stream interrupted with business code=%s", exc.code)
            yield format_sse({"message": str(exc)}, event="error")
        except Exception:
            logger.exception("AI stream generation failed unexpectedly")
            yield format_sse({"message": "同城算力节点繁忙，请稍后重试。"}, event="error")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
