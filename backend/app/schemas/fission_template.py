from __future__ import annotations

from pydantic import BaseModel, Field

from app.schemas.common import TimestampedSchema


class FissionTemplateBase(BaseModel):
    account_id: int
    name: str
    topic: str | None = None
    dimension_matrix: dict[str, list[str]] = Field(default_factory=dict)
    ai_provider: str | None = None
    ai_prompt: str | None = None
    is_active: bool = True


class FissionTemplateCreate(FissionTemplateBase):
    pass


class FissionTemplateUpdate(BaseModel):
    account_id: int | None = None
    name: str | None = None
    topic: str | None = None
    dimension_matrix: dict[str, list[str]] | None = None
    ai_provider: str | None = None
    ai_prompt: str | None = None
    is_active: bool | None = None


class FissionTemplateRead(TimestampedSchema, FissionTemplateBase):
    pass
