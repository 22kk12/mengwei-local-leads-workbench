from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ContentQualityCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=5000)
    profile_id: int | None = Field(default=None, ge=1)

    @field_validator("text", mode="before")
    @classmethod
    def normalize_text(cls, value: str | None) -> str:
        return str(value or "").strip()


class ContentQualityCheckResponse(BaseModel):
    mode: str
    ready: bool
    score: int = Field(ge=0, le=100)
    error_codes: list[str] = Field(default_factory=list)
    warning_codes: list[str] = Field(default_factory=list)
    messages: list[str] = Field(default_factory=list)
    required_hits: dict[str, bool] = Field(default_factory=dict)
    matched_terms: dict[str, list[str]] = Field(default_factory=dict)
