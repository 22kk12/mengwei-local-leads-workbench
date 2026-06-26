from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator


class AccountWarmupStartRequest(BaseModel):
    account_ids: list[int] = Field(min_length=1)
    video_count: int = Field(default=20, ge=1, le=200)
    max_concurrent: int = Field(default=3, ge=1)
    watch_seconds_min: int = Field(default=10, ge=1, le=600)
    watch_seconds_max: int = Field(default=60, ge=1, le=600)
    auto_append_zone: bool = True
    search_keywords: list[str] = Field(default_factory=list)
    like_rate: int = Field(default=30, ge=0, le=100)
    comment_rate: int = Field(default=5, ge=0, le=100)
    follow_rate: int = Field(default=1, ge=0, le=100)
    comment_corpus: list[str] = Field(default_factory=list)
    daily_minutes: int | None = Field(default=None, ge=1, le=300)
    local_priority: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_and_text_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        values = dict(data)
        if "video_count" not in values and values.get("daily_minutes") is not None:
            values["video_count"] = values["daily_minutes"]
        if "auto_append_zone" not in values:
            if values.get("local_priority") is not None:
                values["auto_append_zone"] = values["local_priority"]
            elif values.get("enable_local_feed") is not None:
                values["auto_append_zone"] = values["enable_local_feed"]
        if isinstance(values.get("search_keywords"), str):
            values["search_keywords"] = [
                item.strip()
                for item in str(values["search_keywords"]).replace("，", ",").split(",")
                if item.strip()
            ]
        if isinstance(values.get("comment_corpus"), str):
            values["comment_corpus"] = [
                item.strip()
                for item in str(values["comment_corpus"]).replace("\r", "\n").split("\n")
                if item.strip()
            ]
        return values

    @model_validator(mode="after")
    def validate_ranges(self) -> "AccountWarmupStartRequest":
        self.max_concurrent = min(max(1, int(self.max_concurrent)), 5)
        if self.watch_seconds_min > self.watch_seconds_max:
            raise ValueError("最短观看秒数不能大于最长观看秒数")
        return self


class AccountWarmupStartResponse(BaseModel):
    started_account_ids: list[int]
    message: str


class AccountWarmupStatusItem(BaseModel):
    account_id: int
    platform: str
    account_uid: str
    display_name: str | None = None
    target_city: str | None = None
    auth_status: str
    is_warming: bool
    last_synced_at: str | None = None


class AccountWarmupStatusResponse(BaseModel):
    running_count: int
    running_account_ids: list[int]
    items: list[AccountWarmupStatusItem]
