from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import TimestampedSchema


class LocalLeadBase(BaseModel):
    account_id: int
    source_platform: str
    lead_nickname: str
    source_channel: str = "comment"
    source_url: str | None = None
    video_id: str | None = None
    message_content: str
    intent_level: str = "low"
    intent_score: int = 0
    intent_summary: str | None = None
    intent_keywords: list[str] = Field(default_factory=list)
    conversion_status: str = "new"
    is_followed: bool = False
    owner_name: str | None = None
    followed_up_at: datetime | None = None


class LocalLeadCreate(LocalLeadBase):
    pass


class LocalLeadUpdate(BaseModel):
    account_id: int | None = None
    source_platform: str | None = None
    lead_nickname: str | None = None
    source_channel: str | None = None
    source_url: str | None = None
    video_id: str | None = None
    message_content: str | None = None
    intent_level: str | None = None
    intent_score: int | None = None
    intent_summary: str | None = None
    intent_keywords: list[str] | None = None
    conversion_status: str | None = None
    is_followed: bool | None = None
    owner_name: str | None = None
    followed_up_at: datetime | None = None


class LocalLeadRead(TimestampedSchema, LocalLeadBase):
    pass
