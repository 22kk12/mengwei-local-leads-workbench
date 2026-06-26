from __future__ import annotations

from pydantic import BaseModel, Field


class CopilotMessage(BaseModel):
    """Single chat message used by the global copilot."""

    role: str = Field(pattern="^(user|assistant|system)$")
    content: str = Field(min_length=1, max_length=4000)


class CopilotChatRequest(BaseModel):
    """Request payload for the copilot chat SSE endpoint."""

    prompt: str = Field(min_length=1, max_length=4000)
    messages: list[CopilotMessage] = Field(default_factory=list)
    current_step_title: str = Field(default="", max_length=200)
    current_step_index: int | None = Field(default=None, ge=0, le=5)
    current_route_title: str = Field(default="", max_length=200)
