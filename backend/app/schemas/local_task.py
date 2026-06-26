from __future__ import annotations

from datetime import datetime
from typing import Any
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import TimestampedSchema

LocalTaskStatus = Literal["pending", "scheduled", "publishing", "waiting_manual_action", "published", "failed", "cancelled"]


class LocalTaskBase(BaseModel):
    account_id: int | None = None
    target_platform: str | None = None
    original_video_path: str
    obfuscated_video_path: str | None = None
    obfuscated_video_md5: str | None = None
    fission_text: str
    local_tags: str | None = None
    script_variant_id: str | None = None
    subtitle_text: str | None = None
    account_display_name: str | None = None
    persona_snapshot: dict[str, Any] = Field(default_factory=dict)
    copy_id: str | None = None
    copy_performance: dict[str, Any] = Field(default_factory=dict)
    edit_settings: dict[str, Any] = Field(default_factory=dict)
    poi_locked: bool = False
    poi_used_at: datetime | None = None
    timeline_script_payload: list[dict[str, Any]] = Field(default_factory=list)
    target_city: str | None = None
    target_zone_tag: str | None = None
    target_poi_id: str | None = None
    target_poi_name: str | None = None
    target_poi_payload: dict[str, Any] = Field(default_factory=dict)
    status: LocalTaskStatus = "pending"
    scheduled_at: datetime | None = None
    published_at: datetime | None = None
    failure_reason: str | None = None
    retry_count: int = Field(default=0, ge=0)


class LocalTaskCreate(LocalTaskBase):
    pass


class LocalTaskUpdate(BaseModel):
    account_id: int | None = None
    target_platform: str | None = None
    original_video_path: str | None = None
    obfuscated_video_path: str | None = None
    obfuscated_video_md5: str | None = None
    fission_text: str | None = None
    local_tags: str | None = None
    script_variant_id: str | None = None
    subtitle_text: str | None = None
    account_display_name: str | None = None
    persona_snapshot: dict[str, Any] | None = None
    copy_id: str | None = None
    copy_performance: dict[str, Any] | None = None
    edit_settings: dict[str, Any] | None = None
    poi_locked: bool | None = None
    poi_used_at: datetime | None = None
    timeline_script_payload: list[dict[str, Any]] | None = None
    target_city: str | None = None
    target_zone_tag: str | None = None
    target_poi_id: str | None = None
    target_poi_name: str | None = None
    target_poi_payload: dict[str, Any] | None = None
    status: LocalTaskStatus | None = None
    scheduled_at: datetime | None = None
    published_at: datetime | None = None
    failure_reason: str | None = None
    retry_count: int | None = Field(default=None, ge=0)


class LocalTaskRead(TimestampedSchema, LocalTaskBase):
    pass


class LocalTaskPreflightResponse(BaseModel):
    task_id: int
    ready: bool
    account_id: int | None = None
    account_status: str | None = None
    probe_status: str | None = None
    message: str


class LocalTaskRetryAfterPreflightResponse(BaseModel):
    task_id: int
    ready: bool
    account_id: int | None = None
    account_status: str | None = None
    probe_status: str | None = None
    message: str
    task: LocalTaskRead


class LocalTaskPublishCheckItem(BaseModel):
    code: str
    level: Literal["error", "warning", "ok"]
    message: str


class LocalTaskPublishCheckResponse(BaseModel):
    task_id: int
    ready: bool
    errors: list[LocalTaskPublishCheckItem] = Field(default_factory=list)
    warnings: list[LocalTaskPublishCheckItem] = Field(default_factory=list)
    checks: list[LocalTaskPublishCheckItem] = Field(default_factory=list)
    preview_url: str | None = None
    task: LocalTaskRead


class LocalTaskRepairPublishInputsResponse(BaseModel):
    task_id: int
    ready: bool
    repaired_fields: list[str] = Field(default_factory=list)
    remaining_error_codes: list[str] = Field(default_factory=list)
    message: str
    publish_check: LocalTaskPublishCheckResponse
    task: LocalTaskRead


class LocalTaskCopyCleanupResponse(BaseModel):
    task_id: int
    changed: bool
    original_text: str
    cleaned_text: str
    warning_codes: list[str] = Field(default_factory=list)
    message: str
    publish_check: LocalTaskPublishCheckResponse
    task: LocalTaskRead
