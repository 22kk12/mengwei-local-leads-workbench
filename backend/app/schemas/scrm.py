from __future__ import annotations

from pydantic import BaseModel, Field


class SCRMWebhookTestInjectRequest(BaseModel):
    """Payload for simulating a newly captured local comment or DM."""

    account_id: int = Field(ge=1)
    platform: str = Field(min_length=1, max_length=32)
    customer_name: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=2000)
    source_url: str = Field(default="", max_length=255)


class SCRMWebhookTestInjectResponse(BaseModel):
    """Lead capture result for the test webhook."""

    created: bool
    intent_level: str
    intent_score: int = 0
    intent_summary: str | None = None
    lead_id: int | None = None
    matched_keywords: list[str] = Field(default_factory=list)
    message: str
