from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator


class ServiceToggleRequest(BaseModel):
    """Desired running state for a managed background service."""

    active: bool


class ServiceStatus(BaseModel):
    """Live state for a single managed background service."""

    active: bool
    task_running: bool


class ServiceToggleResponse(BaseModel):
    """Response payload after toggling a managed service."""

    service: str
    active: bool
    task_running: bool
    message: str


class RuntimeStatusResponse(BaseModel):
    """Snapshot of scheduler and monitor runtime status."""

    scheduler: ServiceStatus
    monitor: ServiceStatus
    queue: "TaskQueueSummary"
    recent_failures: list["TaskFailureSummary"] = Field(default_factory=list)
    pending_task_warnings: list["TaskReadinessWarning"] = Field(default_factory=list)


class CommercialReadinessCheck(BaseModel):
    key: str
    label: str
    level: str = "ok"
    message: str


class CommercialAccountPoolSummary(BaseModel):
    total: int = 0
    connected: int = 0
    publishable: int = 0
    cooldown: int = 0
    invalid: int = 0
    new_account: int = 0
    normal_account: int = 0
    main_account: int = 0
    risk_account: int = 0


class CommercialPoiPoolSummary(BaseModel):
    zone_count: int = 0
    deployable_zone_count: int = 0
    total_poi_count: int = 0
    deployable_poi_count: int = 0
    min_spacing_meters: int = 1000


class CommercialReadinessResponse(BaseModel):
    ready: bool
    level: str
    message: str
    checks: list[CommercialReadinessCheck] = Field(default_factory=list)
    account_pool: CommercialAccountPoolSummary = Field(default_factory=CommercialAccountPoolSummary)
    poi_pool: CommercialPoiPoolSummary = Field(default_factory=CommercialPoiPoolSummary)
    queue: "TaskQueueSummary"
    recent_failures: list["TaskFailureSummary"] = Field(default_factory=list)
    pending_task_warnings: list["TaskReadinessWarning"] = Field(default_factory=list)


class TaskQueueSummary(BaseModel):
    total: int = 0
    pending: int = 0
    scheduled: int = 0
    publishing: int = 0
    waiting_manual_action: int = 0
    published: int = 0
    failed: int = 0
    cancelled: int = 0


class TaskFailureSummary(BaseModel):
    id: int
    account_id: int | None = None
    status: str
    failure_reason: str | None = None
    target_city: str | None = None
    target_zone_tag: str | None = None
    created_at: datetime


class TaskReadinessWarning(BaseModel):
    id: int
    account_id: int | None = None
    target_platform: str | None = None
    status: str
    target_city: str | None = None
    target_zone_tag: str | None = None
    warning_codes: list[str] = Field(default_factory=list)
    message: str


class PlatformCapabilityItem(BaseModel):
    key: str
    label: str
    supports_publish: bool
    commercial_ready: bool
    experimental: bool
    geo_signal_only: bool = False
    auto_publish_supported: bool = False
    manual_publish_recommended: bool = False
    publish_mode: str
    commercial_note: str
    supports_login_hijack: bool
    supports_launch_environment: bool
    supports_warmup: bool
    supports_lead_monitoring: bool


class MapProviderConfigRead(BaseModel):
    provider: str = "amap"
    backend_configured: bool = False
    frontend_configured: bool = False
    api_key_masked: str = ""
    proxy_key_masked: str = ""
    proxy_base_url: str = ""
    js_key_masked: str = ""
    config_path: str = ""


class MapProviderConfigSaveRequest(BaseModel):
    amap_api_key: str = Field(default="", max_length=256)
    amap_proxy_key: str = Field(default="", max_length=256)
    amap_proxy_base_url: str = Field(default="", max_length=512)
    amap_js_key: str = Field(default="", max_length=256)


class MapProviderTestRequest(BaseModel):
    amap_api_key: str = Field(default="", max_length=256)
    amap_proxy_key: str = Field(default="", max_length=256)
    amap_proxy_base_url: str = Field(default="", max_length=512)


class MapProviderTestResponse(BaseModel):
    ok: bool
    provider: str = "amap"
    mode: str = ""
    message: str


class ActiveTimeWindow(BaseModel):
    start: str
    end: str

    @model_validator(mode="after")
    def validate_window_format(self) -> "ActiveTimeWindow":
        _validate_hhmm(self.start)
        _validate_hhmm(self.end)
        return self


def default_active_time_windows() -> list[ActiveTimeWindow]:
    return [
        ActiveTimeWindow(start="09:30", end="11:30"),
        ActiveTimeWindow(start="14:00", end="17:30"),
        ActiveTimeWindow(start="19:00", end="21:30"),
    ]


class DispatchRulePayload(BaseModel):
    """Global matrix scheduler rule payload.

    `daily_account_limit`, `active_start`, and `active_end` stay as legacy fields
    for the existing UI. New clients should use the explicit matrix fields.
    """

    daily_account_limit: int = Field(default=2, ge=0, le=100)
    active_start: str = Field(default="09:30")
    active_end: str = Field(default="21:30")
    matrix_daily_publish_limit: int = Field(default=6, ge=1, le=200)
    max_warmup_concurrent: int = Field(default=3, ge=1)
    max_publish_concurrent: int = Field(default=1, ge=1)
    daily_publish_limit_per_account: int = Field(default=2, ge=0, le=20)
    new_account_daily_publish_limit: int = Field(default=1, ge=0, le=5)
    main_account_daily_publish_limit: int = Field(default=3, ge=0, le=10)
    min_publish_interval_minutes: int = Field(default=240, ge=0, le=1440)
    new_account_min_publish_interval_minutes: int = Field(default=360, ge=0, le=1440)
    main_account_min_publish_interval_minutes: int = Field(default=180, ge=0, le=1440)
    risk_cooldown_minutes: int = Field(default=720, ge=0, le=1440)
    account_failure_circuit_breaker_threshold: int = Field(default=3, ge=0, le=20)
    account_failure_circuit_breaker_cooldown_minutes: int = Field(default=720, ge=0, le=1440)
    dispatch_start_gap_seconds: int = Field(default=180, ge=0, le=3600)
    post_publish_cooldown_seconds_min: int = Field(default=300, ge=0, le=7200)
    post_publish_cooldown_seconds_max: int = Field(default=900, ge=0, le=7200)
    active_time_windows: list[ActiveTimeWindow] = Field(default_factory=default_active_time_windows)
    warmup_daily_minutes_min: int = Field(default=10, ge=1, le=300)
    warmup_daily_minutes_max: int = Field(default=20, ge=1, le=300)

    @model_validator(mode="before")
    @classmethod
    def normalize_legacy_and_clamp_safe_bounds(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data

        values = dict(data)
        if "daily_publish_limit_per_account" not in values and "daily_account_limit" in values:
            values["daily_publish_limit_per_account"] = values["daily_account_limit"]
        if "daily_account_limit" not in values and "daily_publish_limit_per_account" in values:
            values["daily_account_limit"] = values["daily_publish_limit_per_account"]

        if "active_time_windows" not in values and ("active_start" in values or "active_end" in values):
            values["active_time_windows"] = [
                {
                    "start": values.get("active_start") or "09:30",
                    "end": values.get("active_end") or "21:30",
                }
            ]

        values["max_warmup_concurrent"] = _clamp_int(values.get("max_warmup_concurrent", 3), minimum=1, maximum=5)
        values["max_publish_concurrent"] = _clamp_int(values.get("max_publish_concurrent", 1), minimum=1, maximum=3)
        return values

    @model_validator(mode="after")
    def validate_time_format(self) -> "DispatchRulePayload":
        _validate_hhmm(self.active_start)
        _validate_hhmm(self.active_end)
        if self.active_time_windows:
            self.active_start = self.active_time_windows[0].start
            self.active_end = self.active_time_windows[-1].end
        if self.warmup_daily_minutes_min > self.warmup_daily_minutes_max:
            self.warmup_daily_minutes_min, self.warmup_daily_minutes_max = (
                self.warmup_daily_minutes_max,
                self.warmup_daily_minutes_min,
            )
        if self.post_publish_cooldown_seconds_min > self.post_publish_cooldown_seconds_max:
            self.post_publish_cooldown_seconds_min, self.post_publish_cooldown_seconds_max = (
                self.post_publish_cooldown_seconds_max,
                self.post_publish_cooldown_seconds_min,
            )
        self.daily_account_limit = self.daily_publish_limit_per_account
        return self


def _validate_hhmm(value: str) -> None:
    parts = str(value or "").split(":")
    if len(parts) != 2:
        raise ValueError("time format must be HH:MM")
    hour, minute = parts
    if not hour.isdigit() or not minute.isdigit():
        raise ValueError("time format must be HH:MM")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValueError("time format must be HH:MM")


def _clamp_int(value: Any, *, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = minimum
    return min(max(parsed, minimum), maximum)
