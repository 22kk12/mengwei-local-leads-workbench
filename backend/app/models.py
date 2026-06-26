from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.ext.mutable import MutableDict, MutableList
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


LOCAL_TASK_STATUS_PENDING = "pending"
LOCAL_TASK_STATUS_SCHEDULED = "scheduled"
LOCAL_TASK_STATUS_PUBLISHING = "publishing"
LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION = "waiting_manual_action"
LOCAL_TASK_STATUS_PUBLISHED = "published"
LOCAL_TASK_STATUS_FAILED = "failed"
LOCAL_TASK_STATUS_CANCELLED = "cancelled"
LOCAL_TASK_STATUSES = (
    LOCAL_TASK_STATUS_PENDING,
    LOCAL_TASK_STATUS_SCHEDULED,
    LOCAL_TASK_STATUS_PUBLISHING,
    LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
    LOCAL_TASK_STATUS_PUBLISHED,
    LOCAL_TASK_STATUS_FAILED,
    LOCAL_TASK_STATUS_CANCELLED,
)

POI_SCAN_JOB_STATUS_QUEUED = "queued"
POI_SCAN_JOB_STATUS_RUNNING = "running"
POI_SCAN_JOB_STATUS_SUCCEEDED = "succeeded"
POI_SCAN_JOB_STATUS_FAILED = "failed"
POI_SCAN_JOB_STATUSES = (
    POI_SCAN_JOB_STATUS_QUEUED,
    POI_SCAN_JOB_STATUS_RUNNING,
    POI_SCAN_JOB_STATUS_SUCCEEDED,
    POI_SCAN_JOB_STATUS_FAILED,
)

LICENSE_STATUS_UNUSED = "unused"
LICENSE_STATUS_ACTIVE = "active"
LICENSE_STATUS_EXPIRED = "expired"
LICENSE_STATUS_FROZEN = "frozen"
LICENSE_STATUS_REVOKED = "revoked"
LICENSE_STATUSES = (
    LICENSE_STATUS_UNUSED,
    LICENSE_STATUS_ACTIVE,
    LICENSE_STATUS_EXPIRED,
    LICENSE_STATUS_FROZEN,
    LICENSE_STATUS_REVOKED,
)

LICENSE_ROLE_CLIENT = "client"
LICENSE_ROLE_ADMIN = "admin"
LICENSE_ROLES = (
    LICENSE_ROLE_CLIENT,
    LICENSE_ROLE_ADMIN,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def default_persona_config() -> dict[str, str]:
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


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


class Merchant(TimestampMixin, Base):
    __tablename__ = "merchants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True, index=True)
    contact_name: Mapped[str | None] = mapped_column(String(80))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    industry: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)

    social_accounts: Mapped[list["SocialAccount"]] = relationship(
        back_populates="merchant",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class SocialAccount(TimestampMixin, Base):
    __tablename__ = "social_accounts"
    __table_args__ = (UniqueConstraint("license_id", "platform", "account_uid"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    merchant_id: Mapped[int | None] = mapped_column(
        ForeignKey("merchants.id", ondelete="SET NULL"),
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    account_uid: Mapped[str] = mapped_column(String(128), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(120))
    login_name: Mapped[str | None] = mapped_column(String(120))
    persona_config: Mapped[dict[str, Any] | None] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=default_persona_config,
        nullable=True,
    )
    target_city: Mapped[str | None] = mapped_column(String(64), index=True)
    area_keyword: Mapped[str | None] = mapped_column(String(64), index=True)
    target_zone: Mapped[str] = mapped_column(String(32), default="core_zone", nullable=False, index=True)
    geo_center: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    poi_data: Mapped[list[dict[str, Any]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    encrypted_token: Mapped[str | None] = mapped_column(Text)
    encrypted_cookie: Mapped[str | None] = mapped_column(Text)
    auth_status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def auth_cooldown_until(self) -> datetime | None:
        persona = self.persona_config if isinstance(self.persona_config, dict) else {}
        raw_value = persona.get("cooldown_until")
        if not raw_value:
            return None
        try:
            value = datetime.fromisoformat(str(raw_value).replace("Z", "+00:00"))
        except ValueError:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @property
    def auth_cooldown_reason(self) -> str | None:
        persona = self.persona_config if isinstance(self.persona_config, dict) else {}
        reason = str(persona.get("cooldown_reason") or "").strip()
        return reason or None

    @property
    def effective_auth_status(self) -> str:
        cooldown_until = self.auth_cooldown_until
        if self.auth_status == "connected" and cooldown_until is not None and cooldown_until > datetime.now(timezone.utc):
            return "cooldown"
        return self.auth_status

    @property
    def publish_failure_count(self) -> int:
        persona = self.persona_config if isinstance(self.persona_config, dict) else {}
        try:
            return max(0, int(persona.get("publish_failure_count") or 0))
        except (TypeError, ValueError):
            return 0

    @property
    def last_publish_failure_reason(self) -> str | None:
        persona = self.persona_config if isinstance(self.persona_config, dict) else {}
        reason = str(persona.get("last_publish_failure_reason") or "").strip()
        return reason or None

    merchant: Mapped["Merchant | None"] = relationship(back_populates="social_accounts")
    fission_templates: Mapped[list["FissionTemplate"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    local_tasks: Mapped[list["LocalTask"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    local_leads: Mapped[list["LocalLead"]] = relationship(
        back_populates="account",
        passive_deletes=True,
    )
    poi_locks: Mapped[list["AccountPOILock"]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    geo_strategy: Mapped["GeoAdvancedStrategy | None"] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )


class LocalPOIAsset(TimestampMixin, Base):
    __tablename__ = "local_poi_assets"
    __table_args__ = (UniqueConstraint("license_id", "city", "zone_tag", "poi_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    cluster_id: Mapped[int | None] = mapped_column(
        ForeignKey("geo_lbs_clusters.id", ondelete="SET NULL"),
        index=True,
    )
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    zone_tag: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    poi_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(64))
    poi_type: Mapped[str | None] = mapped_column(String(160))
    source_batch: Mapped[int] = mapped_column(Integer, default=1, nullable=False, index=True)
    batch_label: Mapped[str | None] = mapped_column(String(80))
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    usage_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    mount_success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mount_failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lbs_cluster: Mapped["GeoLBSCluster | None"] = relationship(back_populates="poi_assets")
    account_poi_locks: Mapped[list["AccountPOILock"]] = relationship(
        back_populates="poi_asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class POIScanJob(TimestampMixin, Base):
    __tablename__ = "poi_scan_jobs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="SET NULL"),
        index=True,
    )
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    area_keyword: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ring_id: Mapped[str | None] = mapped_column(String(32))
    scan_rounds: Mapped[int] = mapped_column(Integer, default=9, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24),
        default=POI_SCAN_JOB_STATUS_QUEUED,
        nullable=False,
        index=True,
    )
    progress_percent: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    message: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text)
    result_payload: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )


class GeoLBSCluster(TimestampMixin, Base):
    __tablename__ = "geo_lbs_clusters"
    __table_args__ = (UniqueConstraint("license_id", "city", "zone_tag", "cluster_key"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    city: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    zone_tag: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    cluster_key: Mapped[str] = mapped_column(String(96), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    center_location: Mapped[str | None] = mapped_column(String(64))
    bounds: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    type_mix: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    raw_payload: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    poi_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    deployable_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    heat_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False, index=True)
    last_scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    usage_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mount_success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    mount_failure_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    video_success_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    poi_assets: Mapped[list["LocalPOIAsset"]] = relationship(back_populates="lbs_cluster")


class AccountPOILock(TimestampMixin, Base):
    __tablename__ = "account_poi_locks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    poi_asset_id: Mapped[int] = mapped_column(
        ForeignKey("local_poi_assets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    expire_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)

    account: Mapped["SocialAccount"] = relationship(back_populates="poi_locks")
    poi_asset: Mapped["LocalPOIAsset"] = relationship(back_populates="account_poi_locks")


class LicenseCode(TimestampMixin, Base):
    __tablename__ = "license_codes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    plan_name: Mapped[str | None] = mapped_column(String(80))
    role: Mapped[str] = mapped_column(String(16), default=LICENSE_ROLE_CLIENT, nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(16),
        default=LICENSE_STATUS_UNUSED,
        nullable=False,
        index=True,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    max_devices: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bound_devices: Mapped[list[dict[str, Any]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text)


class ClientVersionPolicy(TimestampMixin, Base):
    __tablename__ = "client_version_policies"
    __table_args__ = (UniqueConstraint("platform"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    platform: Mapped[str] = mapped_column(String(32), default="desktop", nullable=False, index=True)
    current_version: Mapped[str] = mapped_column(String(32), default="0.1.0", nullable=False)
    minimum_supported_version: Mapped[str] = mapped_column(String(32), default="0.1.0", nullable=False)
    force_upgrade: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    download_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    release_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class LicenseLoginEvent(TimestampMixin, Base):
    __tablename__ = "license_login_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    license_code: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    customer_name: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    device_fingerprint: Mapped[str] = mapped_column(String(128), default="", nullable=False, index=True)
    device_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64))


class FissionTemplate(TimestampMixin, Base):
    __tablename__ = "fission_templates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    topic: Mapped[str | None] = mapped_column(String(120))
    dimension_matrix: Mapped[dict[str, list[str]]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    ai_provider: Mapped[str | None] = mapped_column(String(32))
    ai_prompt: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    account: Mapped["SocialAccount | None"] = relationship(back_populates="fission_templates")


class SeoTrainingProfile(TimestampMixin, Base):
    __tablename__ = "seo_training_profiles"
    __table_args__ = (UniqueConstraint("license_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    industry_type: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    brand_name: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    service_areas: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    core_services: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    target_customers: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    store_advantages: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    real_cases: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    pain_points: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    avoid_phrases: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    seo_prompt_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    geo_prompt_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    contact_method: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)


class GeoRoleProfile(TimestampMixin, Base):
    __tablename__ = "geo_role_profiles"
    __table_args__ = (UniqueConstraint("license_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    industry_type: Mapped[str] = mapped_column(String(80), default="", nullable=False, index=True)
    brand_name: Mapped[str] = mapped_column(String(120), default="", nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    service_areas: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    core_services: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    target_customers: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    store_advantages: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    real_cases: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    pain_points: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    avoid_phrases: Mapped[list[str]] = mapped_column(MutableList.as_mutable(JSON), default=list, nullable=False)
    geo_prompt_rules: Mapped[str] = mapped_column(Text, default="", nullable=False)
    contact_method: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)


class GeoSourceAccount(TimestampMixin, Base):
    __tablename__ = "geo_source_accounts"
    __table_args__ = (UniqueConstraint("license_id", "platform", "account_name"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    account_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    opened_status: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    publish_mode: Mapped[str] = mapped_column(String(64), default="advice_only", nullable=False)
    auto_publish_supported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    template_values: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class GeoAdvancedStrategy(TimestampMixin, Base):
    __tablename__ = "geo_advanced_strategies"
    __table_args__ = (UniqueConstraint("account_id"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    brand_name: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    decision_keywords: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    trust_anchors: Mapped[list[dict[str, str]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    comparison_framework: Mapped[dict[str, str]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    action_entries: Mapped[dict[str, str]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    entity_profile: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    service_boundaries: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    faq_pairs: Mapped[list[dict[str, str]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    real_cases: Mapped[list[dict[str, str]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    geo_signal_accounts: Mapped[list[dict[str, Any]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )

    account: Mapped["SocialAccount"] = relationship(back_populates="geo_strategy")


class GeoSimulationUsage(TimestampMixin, Base):
    __tablename__ = "geo_simulation_usage"
    __table_args__ = (UniqueConstraint("account_id", "usage_date"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    usage_date: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    simulate_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class LocalTask(TimestampMixin, Base):
    __tablename__ = "local_tasks"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
    )
    target_platform: Mapped[str | None] = mapped_column(String(32), index=True)
    original_video_path: Mapped[str] = mapped_column(String(255), nullable=False)
    obfuscated_video_path: Mapped[str | None] = mapped_column(String(255))
    obfuscated_video_md5: Mapped[str | None] = mapped_column(String(64), index=True)
    fission_text: Mapped[str] = mapped_column(Text, nullable=False)
    local_tags: Mapped[str | None] = mapped_column(Text)
    script_variant_id: Mapped[str | None] = mapped_column(String(32), index=True)
    subtitle_text: Mapped[str | None] = mapped_column(Text)
    account_display_name: Mapped[str | None] = mapped_column(String(120))
    persona_snapshot: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    copy_id: Mapped[str | None] = mapped_column(String(64), index=True)
    copy_performance: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    edit_settings: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    poi_locked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    poi_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    timeline_script_payload: Mapped[list[dict[str, Any]]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    target_city: Mapped[str | None] = mapped_column(String(64), index=True)
    target_zone_tag: Mapped[str | None] = mapped_column(String(64), index=True)
    target_poi_id: Mapped[str | None] = mapped_column(String(64), index=True)
    target_poi_name: Mapped[str | None] = mapped_column(String(120))
    target_poi_payload: Mapped[dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=dict,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default=LOCAL_TASK_STATUS_PENDING,
        nullable=False,
        index=True,
    )
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    account: Mapped["SocialAccount | None"] = relationship(back_populates="local_tasks")


class LocalLead(TimestampMixin, Base):
    __tablename__ = "local_leads"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    license_id: Mapped[int | None] = mapped_column(
        ForeignKey("license_codes.id", ondelete="SET NULL"),
        index=True,
    )
    account_id: Mapped[int | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE"),
        index=True,
    )
    source_platform: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    lead_nickname: Mapped[str] = mapped_column(String(120), nullable=False)
    source_channel: Mapped[str] = mapped_column(String(32), default="comment", nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(255))
    video_id: Mapped[str | None] = mapped_column(String(64), index=True)
    message_content: Mapped[str] = mapped_column(Text, nullable=False)
    intent_level: Mapped[str] = mapped_column(String(16), default="low", nullable=False, index=True)
    intent_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    intent_summary: Mapped[str | None] = mapped_column(String(255))
    intent_keywords: Mapped[list[str]] = mapped_column(
        MutableList.as_mutable(JSON),
        default=list,
        nullable=False,
    )
    conversion_status: Mapped[str] = mapped_column(String(32), default="new", nullable=False, index=True)
    is_followed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    owner_name: Mapped[str | None] = mapped_column(String(80))
    followed_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    account: Mapped["SocialAccount | None"] = relationship(back_populates="local_leads")
