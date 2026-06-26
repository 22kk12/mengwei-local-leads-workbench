from __future__ import annotations

from typing import Any
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class BatchTaskVideoVariant(BaseModel):
    original_video_path: str
    obfuscated_video_path: str
    obfuscated_video_md5: str | None = None
    script_variant_id: str | None = None


class BatchTaskPOICandidate(BaseModel):
    poi_id: str | None = None
    name: str
    address: str | None = None
    location: str | None = None
    city: str | None = None
    zone_tag: str | None = None


class BatchTaskItem(BaseModel):
    account_id: int | None = None
    target_platform: str | None = None
    original_video_path: str
    obfuscated_video_path: str
    obfuscated_video_md5: str | None = None
    fission_text: str
    local_tags: str | None = None
    script_variant_id: str | None = None
    subtitle_text: str | None = None
    account_display_name: str | None = None
    persona_snapshot: dict[str, Any] = Field(default_factory=dict)
    copy_id: str | None = None
    edit_settings: dict[str, Any] = Field(default_factory=dict)
    scheduled_at: str | None = None
    target_poi_id: str | None = None
    target_poi_name: str | None = None
    target_poi_payload: dict[str, Any] = Field(default_factory=dict)
    timeline_script_payload: list[dict[str, Any]] = Field(default_factory=list)
    city: str | None = None
    zone_tag: str | None = None


class BatchTaskCreateRequest(BaseModel):
    """Payload for batch task creation from rendered videos and script variants."""

    account_id: int | None = None
    content_quality_mode: Literal["auto", "off", "seo", "geo"] = "auto"
    seo_training_profile_id: int | None = Field(default=None, ge=1)
    geo_role_profile_id: int | None = Field(default=None, ge=1)
    target_account_ids: list[int] = Field(default_factory=list, max_length=100)
    target_platform: str | None = None
    target_platforms: list[str] = Field(default_factory=list)
    original_video_path: str | None = None
    obfuscated_video_path: str | None = None
    video_variants: list[BatchTaskVideoVariant] = Field(default_factory=list)
    fission_texts: list[str] = Field(default_factory=list)
    local_tags: str | None = None
    city: str | None = None
    zone_tag: str | None = None
    task_items: list[BatchTaskItem] = Field(default_factory=list)
    target_poi_candidates: list[BatchTaskPOICandidate] = Field(default_factory=list)
    target_poi_id: str | None = None
    target_poi_name: str | None = None
    target_poi_payload: dict[str, Any] = Field(default_factory=dict)
    edit_settings: dict[str, Any] = Field(default_factory=dict)
    scheduled_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_payload(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        values = dict(data)
        if not values.get("video_variants") and values.get("obfuscated_video_path"):
            values["video_variants"] = [
                {
                    "original_video_path": values.get("original_video_path") or values["obfuscated_video_path"],
                    "obfuscated_video_path": values["obfuscated_video_path"],
                }
            ]
        return values


class BatchTaskCreateResponse(BaseModel):
    """Batch task creation result."""

    task_ids: list[int]
    created_count: int
    obfuscated_video_md5: str | None = None
    account_task_counts: dict[str, int] = Field(default_factory=dict)
    poi_usage_counts: dict[str, int] = Field(default_factory=dict)
    copy_usage_counts: dict[str, int] = Field(default_factory=dict)


class BatchTaskPreviewResponse(BaseModel):
    """Dry-run result for explaining task distribution before creating tasks."""

    ready: bool
    planned_count: int
    account_count: int
    copy_count: int
    video_count: int
    available_poi_count: int
    missing: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    account_task_counts: dict[str, int] = Field(default_factory=dict)
    copy_usage_counts: dict[str, int] = Field(default_factory=dict)
    video_usage_counts: dict[str, int] = Field(default_factory=dict)
    poi_usage_counts: dict[str, int] = Field(default_factory=dict)
