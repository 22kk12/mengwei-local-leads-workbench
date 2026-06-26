from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
import re
from sqlite3 import Connection as SQLite3Connection
from threading import Lock

from fastapi import Request
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy import create_engine

from app.core.config import APP_RUNTIME_DIR, get_settings
from app.services.license_context import get_active_license_id


MASTER_ONLY_PREFIXES = (
    "/admin",
    "/api/v1/public/",
    "/api/v1/auth/",
    "/api/v1/licenses",
)

TENANT_DATA_DIR = APP_RUNTIME_DIR / "tenant_data"
TENANT_DATA_DIR.mkdir(parents=True, exist_ok=True)


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
    if isinstance(dbapi_connection, SQLite3Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()


def build_engine(database_url: str, *, sql_echo: bool) -> Engine:
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    return create_engine(
        database_url,
        echo=sql_echo,
        future=True,
        connect_args=connect_args,
    )


settings = get_settings()
engine = build_engine(settings.database_url, sql_echo=settings.sql_echo)
MasterSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

_tenant_sessionmakers: dict[int, sessionmaker[Session]] = {}
_tenant_lock = Lock()


def _tenant_db_path(license_id: int) -> Path:
    return TENANT_DATA_DIR / f"license_{license_id}.db"


def _tenant_database_url(license_id: int) -> str:
    return f"sqlite:///{_tenant_db_path(license_id).as_posix()}"


def _is_master_only_path(path: str | None) -> bool:
    normalized = (path or "").strip() or "/"
    return any(normalized.startswith(prefix) for prefix in MASTER_ONLY_PREFIXES)


def _sync_license_record_to_tenant(license_id: int) -> None:
    from app.models import LicenseCode

    with MasterSessionLocal() as master_db:
        source = master_db.get(LicenseCode, license_id)
        if source is None:
            return

        tenant_sessionmaker = _tenant_sessionmakers[license_id]
        with tenant_sessionmaker() as tenant_db:
            target = tenant_db.get(LicenseCode, license_id)
            if target is None:
                target = LicenseCode(
                    id=source.id,
                    code=source.code,
                    customer_name=source.customer_name,
                    plan_name=source.plan_name,
                    role=source.role,
                    status=source.status,
                    expires_at=source.expires_at,
                    max_devices=source.max_devices,
                    activated_at=source.activated_at,
                    last_verified_at=source.last_verified_at,
                    bound_devices=list(source.bound_devices or []),
                    notes=source.notes,
                    created_at=source.created_at,
                    updated_at=source.updated_at,
                )
                tenant_db.add(target)
            else:
                target.code = source.code
                target.customer_name = source.customer_name
                target.plan_name = source.plan_name
                target.role = source.role
                target.status = source.status
                target.expires_at = source.expires_at
                target.max_devices = source.max_devices
                target.activated_at = source.activated_at
                target.last_verified_at = source.last_verified_at
                target.bound_devices = list(source.bound_devices or [])
                target.notes = source.notes
                target.created_at = source.created_at
                target.updated_at = source.updated_at
            tenant_db.commit()


def _copy_scoped_business_data_to_tenant(license_id: int) -> None:
    from app.models import (
        AccountPOILock,
        FissionTemplate,
        GeoLBSCluster,
        GeoAdvancedStrategy,
        GeoRoleProfile,
        GeoSourceAccount,
        LicenseCode,
        LocalLead,
        LocalPOIAsset,
        LocalTask,
        Merchant,
        SeoTrainingProfile,
        SocialAccount,
    )

    tenant_sessionmaker = _tenant_sessionmakers[license_id]

    with MasterSessionLocal() as master_db, tenant_sessionmaker() as tenant_db:
        account_rows = list(
            master_db.query(SocialAccount)
            .filter(SocialAccount.license_id == license_id)
            .order_by(SocialAccount.id.asc())
            .all()
        )
        account_ids = [row.id for row in account_rows]
        merchant_ids = sorted({row.merchant_id for row in account_rows if row.merchant_id is not None})

        for merchant in master_db.query(Merchant).filter(Merchant.id.in_(merchant_ids)).all():
            tenant_db.merge(
                Merchant(
                    id=merchant.id,
                    name=merchant.name,
                    contact_name=merchant.contact_name,
                    contact_phone=merchant.contact_phone,
                    industry=merchant.industry,
                    status=merchant.status,
                    notes=merchant.notes,
                    created_at=merchant.created_at,
                    updated_at=merchant.updated_at,
                )
            )

        for account in account_rows:
            tenant_db.merge(
                SocialAccount(
                    id=account.id,
                    license_id=account.license_id,
                    merchant_id=account.merchant_id,
                    platform=account.platform,
                    account_uid=account.account_uid,
                    display_name=account.display_name,
                    login_name=account.login_name,
                    persona_config=dict(account.persona_config or {}) if account.persona_config is not None else None,
                    target_city=account.target_city,
                    area_keyword=account.area_keyword,
                    target_zone=account.target_zone,
                    geo_center=dict(account.geo_center or {}),
                    poi_data=list(account.poi_data or []),
                    encrypted_token=account.encrypted_token,
                    encrypted_cookie=account.encrypted_cookie,
                    auth_status=account.auth_status,
                    last_active_at=account.last_active_at,
                    last_synced_at=account.last_synced_at,
                    created_at=account.created_at,
                    updated_at=account.updated_at,
                )
            )

        if account_ids:
            for geo_strategy in (
                master_db.query(GeoAdvancedStrategy)
                .filter(GeoAdvancedStrategy.account_id.in_(account_ids))
                .order_by(GeoAdvancedStrategy.id.asc())
                .all()
            ):
                tenant_db.merge(
                    GeoAdvancedStrategy(
                        id=geo_strategy.id,
                        license_id=geo_strategy.license_id,
                        account_id=geo_strategy.account_id,
                        brand_name=geo_strategy.brand_name,
                        decision_keywords=list(geo_strategy.decision_keywords or []),
                        trust_anchors=list(geo_strategy.trust_anchors or []),
                        comparison_framework=dict(geo_strategy.comparison_framework or {}),
                        action_entries=dict(geo_strategy.action_entries or {}),
                        entity_profile=dict(getattr(geo_strategy, "entity_profile", {}) or {}),
                        service_boundaries=list(getattr(geo_strategy, "service_boundaries", []) or []),
                        faq_pairs=list(getattr(geo_strategy, "faq_pairs", []) or []),
                        real_cases=list(getattr(geo_strategy, "real_cases", []) or []),
                        geo_signal_accounts=list(getattr(geo_strategy, "geo_signal_accounts", []) or []),
                        created_at=geo_strategy.created_at,
                        updated_at=geo_strategy.updated_at,
                    )
                )

        for poi in master_db.query(LocalPOIAsset).filter(LocalPOIAsset.license_id == license_id).all():
            tenant_db.merge(
                LocalPOIAsset(
                    id=poi.id,
                    license_id=poi.license_id,
                    cluster_id=poi.cluster_id,
                    city=poi.city,
                    zone_tag=poi.zone_tag,
                    poi_id=poi.poi_id,
                    name=poi.name,
                    address=poi.address,
                    location=poi.location,
                    poi_type=poi.poi_type,
                    source_batch=getattr(poi, "source_batch", 1),
                    batch_label=getattr(poi, "batch_label", None),
                    raw_payload=dict(poi.raw_payload or {}),
                    usage_count=getattr(poi, "usage_count", 0),
                    last_used_at=getattr(poi, "last_used_at", None),
                    mount_success_count=getattr(poi, "mount_success_count", 0),
                    mount_failure_count=getattr(poi, "mount_failure_count", 0),
                    created_at=poi.created_at,
                    updated_at=poi.updated_at,
                )
            )

        for cluster in master_db.query(GeoLBSCluster).filter(GeoLBSCluster.license_id == license_id).all():
            tenant_db.merge(
                GeoLBSCluster(
                    id=cluster.id,
                    license_id=cluster.license_id,
                    city=cluster.city,
                    zone_tag=cluster.zone_tag,
                    cluster_key=cluster.cluster_key,
                    name=cluster.name,
                    center_location=cluster.center_location,
                    bounds=dict(cluster.bounds or {}),
                    type_mix=dict(cluster.type_mix or {}),
                    raw_payload=dict(cluster.raw_payload or {}),
                    poi_count=cluster.poi_count,
                    deployable_count=cluster.deployable_count,
                    heat_score=cluster.heat_score,
                    status=cluster.status,
                    last_scanned_at=cluster.last_scanned_at,
                    last_used_at=cluster.last_used_at,
                    cooldown_until=cluster.cooldown_until,
                    usage_count=cluster.usage_count,
                    mount_success_count=cluster.mount_success_count,
                    mount_failure_count=cluster.mount_failure_count,
                    video_success_count=cluster.video_success_count,
                    created_at=cluster.created_at,
                    updated_at=cluster.updated_at,
                )
            )

        for profile in master_db.query(SeoTrainingProfile).filter(SeoTrainingProfile.license_id == license_id).all():
            tenant_db.merge(
                SeoTrainingProfile(
                    id=profile.id,
                    license_id=profile.license_id,
                    name=profile.name,
                    industry_type=profile.industry_type,
                    brand_name=profile.brand_name,
                    city=profile.city,
                    service_areas=list(profile.service_areas or []),
                    core_services=list(profile.core_services or []),
                    target_customers=list(profile.target_customers or []),
                    store_advantages=list(profile.store_advantages or []),
                    real_cases=list(profile.real_cases or []),
                    pain_points=list(profile.pain_points or []),
                    avoid_phrases=list(profile.avoid_phrases or []),
                    seo_prompt_rules=profile.seo_prompt_rules,
                    geo_prompt_rules=profile.geo_prompt_rules,
                    contact_method=profile.contact_method,
                    is_active=profile.is_active,
                    created_at=profile.created_at,
                    updated_at=profile.updated_at,
                )
            )

        for profile in master_db.query(GeoRoleProfile).filter(GeoRoleProfile.license_id == license_id).all():
            tenant_db.merge(
                GeoRoleProfile(
                    id=profile.id,
                    license_id=profile.license_id,
                    name=profile.name,
                    industry_type=profile.industry_type,
                    brand_name=profile.brand_name,
                    city=profile.city,
                    service_areas=list(profile.service_areas or []),
                    core_services=list(profile.core_services or []),
                    target_customers=list(profile.target_customers or []),
                    store_advantages=list(profile.store_advantages or []),
                    real_cases=list(profile.real_cases or []),
                    pain_points=list(profile.pain_points or []),
                    avoid_phrases=list(profile.avoid_phrases or []),
                    geo_prompt_rules=profile.geo_prompt_rules,
                    contact_method=profile.contact_method,
                    is_active=profile.is_active,
                    created_at=profile.created_at,
                    updated_at=profile.updated_at,
                )
            )

        for source_account in master_db.query(GeoSourceAccount).filter(GeoSourceAccount.license_id == license_id).all():
            tenant_db.merge(
                GeoSourceAccount(
                    id=source_account.id,
                    license_id=source_account.license_id,
                    platform=source_account.platform,
                    account_name=source_account.account_name,
                    account_url=source_account.account_url,
                    opened_status=source_account.opened_status,
                    publish_mode=source_account.publish_mode,
                    auto_publish_supported=source_account.auto_publish_supported,
                    is_default=source_account.is_default,
                    template_values=dict(source_account.template_values or {}),
                    notes=source_account.notes,
                    created_at=source_account.created_at,
                    updated_at=source_account.updated_at,
                )
            )

        if account_ids:
            poi_lock_rows = list(
                master_db.query(AccountPOILock)
                .filter(AccountPOILock.account_id.in_(account_ids))
                .order_by(AccountPOILock.id.asc())
                .all()
            )
            for lock_row in poi_lock_rows:
                tenant_db.merge(
                    AccountPOILock(
                        id=lock_row.id,
                        account_id=lock_row.account_id,
                        poi_asset_id=lock_row.poi_asset_id,
                        expire_at=lock_row.expire_at,
                        created_at=lock_row.created_at,
                        updated_at=lock_row.updated_at,
                    )
                )

        if account_ids:
            for template in master_db.query(FissionTemplate).filter(FissionTemplate.license_id == license_id).all():
                tenant_db.merge(
                    FissionTemplate(
                        id=template.id,
                        license_id=template.license_id,
                        account_id=template.account_id,
                        name=template.name,
                        topic=template.topic,
                        dimension_matrix=dict(template.dimension_matrix or {}),
                        ai_provider=template.ai_provider,
                        ai_prompt=template.ai_prompt,
                        is_active=template.is_active,
                        created_at=template.created_at,
                        updated_at=template.updated_at,
                    )
                )

            for task in master_db.query(LocalTask).filter(LocalTask.license_id == license_id).all():
                tenant_db.merge(
                    LocalTask(
                        id=task.id,
                        license_id=task.license_id,
                        account_id=task.account_id,
                        target_platform=task.target_platform,
                        original_video_path=task.original_video_path,
                        obfuscated_video_path=task.obfuscated_video_path,
                        obfuscated_video_md5=task.obfuscated_video_md5,
                        fission_text=task.fission_text,
                        local_tags=task.local_tags,
                        script_variant_id=task.script_variant_id,
                        subtitle_text=task.subtitle_text,
                        account_display_name=getattr(task, "account_display_name", None),
                        persona_snapshot=dict(getattr(task, "persona_snapshot", {}) or {}),
                        copy_id=getattr(task, "copy_id", None),
                        copy_performance=dict(getattr(task, "copy_performance", {}) or {}),
                        edit_settings=dict(getattr(task, "edit_settings", {}) or {}),
                        poi_locked=bool(getattr(task, "poi_locked", False)),
                        poi_used_at=getattr(task, "poi_used_at", None),
                        timeline_script_payload=list(task.timeline_script_payload or []),
                        target_city=task.target_city,
                        target_zone_tag=task.target_zone_tag,
                        target_poi_id=task.target_poi_id,
                        target_poi_name=task.target_poi_name,
                        target_poi_payload=dict(task.target_poi_payload or {}),
                        status=task.status,
                        scheduled_at=task.scheduled_at,
                        published_at=task.published_at,
                        failure_reason=task.failure_reason,
                        retry_count=task.retry_count,
                        created_at=task.created_at,
                        updated_at=task.updated_at,
                    )
                )

            for lead in master_db.query(LocalLead).filter(LocalLead.license_id == license_id).all():
                tenant_db.merge(
                    LocalLead(
                        id=lead.id,
                        license_id=lead.license_id,
                        account_id=lead.account_id,
                        source_platform=lead.source_platform,
                        lead_nickname=lead.lead_nickname,
                        source_channel=lead.source_channel,
                        source_url=lead.source_url,
                        video_id=lead.video_id,
                        message_content=lead.message_content,
                        intent_level=lead.intent_level,
                        intent_score=lead.intent_score,
                        intent_summary=lead.intent_summary,
                        intent_keywords=list(lead.intent_keywords or []),
                        conversion_status=lead.conversion_status,
                        is_followed=lead.is_followed,
                        owner_name=lead.owner_name,
                        followed_up_at=lead.followed_up_at,
                        created_at=lead.created_at,
                        updated_at=lead.updated_at,
                    )
                )

        tenant_db.commit()


def ensure_license_database(license_id: int) -> None:
    with _tenant_lock:
        sessionmaker_instance = _tenant_sessionmakers.get(license_id)
        if sessionmaker_instance is None:
            tenant_engine = build_engine(_tenant_database_url(license_id), sql_echo=settings.sql_echo)
            sessionmaker_instance = sessionmaker(
                bind=tenant_engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
            )
            _tenant_sessionmakers[license_id] = sessionmaker_instance

        tenant_path = _tenant_db_path(license_id)
        tenant_needs_bootstrap = not tenant_path.exists()

    from app.db.init_db import init_db

    init_db(bind_engine=sessionmaker_instance.kw["bind"])
    if tenant_needs_bootstrap:
        _sync_license_record_to_tenant(license_id)
        _copy_scoped_business_data_to_tenant(license_id)
    else:
        _sync_license_record_to_tenant(license_id)


def get_session_factory_for_license(license_id: int) -> sessionmaker[Session]:
    ensure_license_database(license_id)
    return _tenant_sessionmakers[license_id]


def resolve_session(path: str | None = None, *, license_id: int | None = None) -> Session:
    resolved_license_id = license_id or get_active_license_id()
    if resolved_license_id is not None and not _is_master_only_path(path):
        return get_session_factory_for_license(resolved_license_id)()
    return MasterSessionLocal()


def _parse_license_header(value: str | None) -> int | None:
    if value is None:
        return None
    raw_value = str(value).strip()
    if not raw_value:
        return None
    if raw_value.isdigit():
        return int(raw_value)
    legacy_match = re.fullmatch(r"license[_-](\d+)", raw_value, flags=re.IGNORECASE)
    if legacy_match:
        return int(legacy_match.group(1))
    return None


class SessionRouter:
    def __call__(self) -> Session:
        return resolve_session()


SessionLocal = SessionRouter()


def get_db(request: Request) -> Generator[Session, None, None]:
    header_license_id = request.headers.get("X-License-Id")
    resolved_license_id = _parse_license_header(header_license_id)

    db = resolve_session(request.url.path, license_id=resolved_license_id)
    try:
        yield db
    finally:
        db.close()
