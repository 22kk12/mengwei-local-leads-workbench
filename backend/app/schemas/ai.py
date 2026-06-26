from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AIGenerateStreamRequest(BaseModel):
    """Payload for Qwen-backed AI generation."""

    keyword: str = Field(min_length=1, max_length=128)
    task_type: Literal["tuoci", "wenan"] = "tuoci"
