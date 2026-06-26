from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from pydantic import Field

from app.schemas.common import TimestampedSchema


def default_persona_config() -> dict[str, Any]:
    return {
        "role_identity": "",
        "speaking_tone": "",
        "visual_style": "default",
        "catchphrase": "",
        "industry_type": "",
        "target_audience": "",
        "store_features": "",
        "account_level": "normal_account",
    }


class SocialAccountBase(BaseModel):
    merchant_id: int | None = None
    platform: str
    account_uid: str
    display_name: str | None = None
    login_name: str | None = None
    persona_config: dict[str, Any] = Field(default_factory=default_persona_config)
    target_city: str
    area_keyword: str | None = None
    target_zone: str = "core_zone"
    geo_center: dict[str, Any] = Field(default_factory=dict)
    poi_data: list[dict[str, Any]] = Field(default_factory=list)
    encrypted_token: str | None = None
    encrypted_cookie: str | None = None
    auth_status: str = "pending"
    last_active_at: datetime | None = None
    last_synced_at: datetime | None = None


class SocialAccountCreate(SocialAccountBase):
    pass


class SocialAccountUpdate(BaseModel):
    merchant_id: int | None = None
    platform: str | None = None
    account_uid: str | None = None
    display_name: str | None = None
    login_name: str | None = None
    persona_config: dict[str, Any] | None = None
    target_city: str | None = None
    area_keyword: str | None = None
    target_zone: str | None = None
    geo_center: dict[str, Any] | None = None
    poi_data: list[dict[str, Any]] | None = None
    encrypted_token: str | None = None
    encrypted_cookie: str | None = None
    auth_status: str | None = None
    last_active_at: datetime | None = None
    last_synced_at: datetime | None = None


class SocialAccountRead(TimestampedSchema, SocialAccountBase):
    effective_auth_status: str | None = None
    auth_cooldown_until: datetime | None = None
    auth_cooldown_reason: str | None = None
    publish_failure_count: int = 0
    last_publish_failure_reason: str | None = None
