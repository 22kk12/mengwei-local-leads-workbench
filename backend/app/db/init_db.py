from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.db.base import Base
from app.db.session import engine as master_engine


DEFAULT_PERSONA_CONFIG_SQL = """'{"role_identity":"","speaking_tone":"","visual_style":"default","catchphrase":"","industry_type":"","target_audience":"","store_features":"","account_level":"normal_account"}'"""


def init_db(*, bind_engine: Engine | None = None) -> None:
    from app import models  # noqa: F401

    active_engine = bind_engine or master_engine
    Base.metadata.create_all(bind=active_engine)
    _ensure_license_code_columns(active_engine)
    _ensure_client_version_policy_columns(active_engine)
    _ensure_license_login_event_columns(active_engine)
    _ensure_social_account_columns(active_engine)
    _rebuild_legacy_account_owned_tables(active_engine)
    _ensure_geo_lbs_cluster_columns(active_engine)
    _ensure_local_poi_asset_columns(active_engine)
    _ensure_poi_scan_job_columns(active_engine)
    _ensure_fission_template_columns(active_engine)
    _ensure_geo_strategy_columns(active_engine)
    _ensure_geo_source_account_columns(active_engine)
    _ensure_local_task_columns(active_engine)
    _ensure_local_lead_columns(active_engine)


def _ensure_license_code_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "license_codes" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("license_codes")}
    missing_columns = {
        "role": "ALTER TABLE license_codes ADD COLUMN role VARCHAR(16) NOT NULL DEFAULT 'client'",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_client_version_policy_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "client_version_policies" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("client_version_policies")}
    missing_columns = {
        "download_url": "ALTER TABLE client_version_policies ADD COLUMN download_url VARCHAR(500) NOT NULL DEFAULT ''",
        "release_notes": "ALTER TABLE client_version_policies ADD COLUMN release_notes TEXT NOT NULL DEFAULT ''",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_license_login_event_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "license_login_events" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("license_login_events")}
    missing_columns = {
        "ip_address": "ALTER TABLE license_login_events ADD COLUMN ip_address VARCHAR(64)",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_social_account_columns(db_engine: Engine) -> None:
    _migrate_social_accounts_branch_schema(db_engine)
    _rebuild_social_accounts_license_table(db_engine)

    inspector = inspect(db_engine)
    if "social_accounts" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("social_accounts")}
    missing_columns = {
        "license_id": "ALTER TABLE social_accounts ADD COLUMN license_id INTEGER",
        "merchant_id": "ALTER TABLE social_accounts ADD COLUMN merchant_id INTEGER",
        "persona_config": f"ALTER TABLE social_accounts ADD COLUMN persona_config JSON DEFAULT {DEFAULT_PERSONA_CONFIG_SQL}",
        "target_city": "ALTER TABLE social_accounts ADD COLUMN target_city VARCHAR(64)",
        "area_keyword": "ALTER TABLE social_accounts ADD COLUMN area_keyword VARCHAR(64)",
        "target_zone": "ALTER TABLE social_accounts ADD COLUMN target_zone VARCHAR(32) NOT NULL DEFAULT 'core_zone'",
        "geo_center": "ALTER TABLE social_accounts ADD COLUMN geo_center JSON NOT NULL DEFAULT '{}'",
        "poi_data": "ALTER TABLE social_accounts ADD COLUMN poi_data JSON NOT NULL DEFAULT '[]'",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_local_poi_asset_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_poi_assets" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_poi_assets")}
    with db_engine.begin() as connection:
        if "license_id" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN license_id INTEGER"))
        if "cluster_id" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN cluster_id INTEGER"))
        if "usage_count" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN usage_count INTEGER NOT NULL DEFAULT 0"))
        if "last_used_at" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN last_used_at DATETIME"))
        if "mount_success_count" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN mount_success_count INTEGER NOT NULL DEFAULT 0"))
        if "mount_failure_count" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN mount_failure_count INTEGER NOT NULL DEFAULT 0"))
        if "source_batch" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN source_batch INTEGER NOT NULL DEFAULT 1"))
        if "batch_label" not in existing_columns:
            connection.execute(text("ALTER TABLE local_poi_assets ADD COLUMN batch_label VARCHAR(80)"))


def _ensure_geo_lbs_cluster_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "geo_lbs_clusters" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("geo_lbs_clusters")}
    missing_columns = {
        "raw_payload": "ALTER TABLE geo_lbs_clusters ADD COLUMN raw_payload JSON NOT NULL DEFAULT '{}'",
        "video_success_count": "ALTER TABLE geo_lbs_clusters ADD COLUMN video_success_count INTEGER NOT NULL DEFAULT 0",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_poi_scan_job_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "poi_scan_jobs" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("poi_scan_jobs")}
    missing_columns = {
        "license_id": "ALTER TABLE poi_scan_jobs ADD COLUMN license_id INTEGER",
        "account_id": "ALTER TABLE poi_scan_jobs ADD COLUMN account_id INTEGER",
        "city": "ALTER TABLE poi_scan_jobs ADD COLUMN city VARCHAR(64) NOT NULL DEFAULT ''",
        "area_keyword": "ALTER TABLE poi_scan_jobs ADD COLUMN area_keyword VARCHAR(64) NOT NULL DEFAULT ''",
        "ring_id": "ALTER TABLE poi_scan_jobs ADD COLUMN ring_id VARCHAR(32)",
        "scan_rounds": "ALTER TABLE poi_scan_jobs ADD COLUMN scan_rounds INTEGER NOT NULL DEFAULT 9",
        "status": "ALTER TABLE poi_scan_jobs ADD COLUMN status VARCHAR(24) NOT NULL DEFAULT 'queued'",
        "progress_percent": "ALTER TABLE poi_scan_jobs ADD COLUMN progress_percent INTEGER NOT NULL DEFAULT 0",
        "message": "ALTER TABLE poi_scan_jobs ADD COLUMN message VARCHAR(255) NOT NULL DEFAULT ''",
        "error_message": "ALTER TABLE poi_scan_jobs ADD COLUMN error_message TEXT",
        "result_payload": "ALTER TABLE poi_scan_jobs ADD COLUMN result_payload JSON NOT NULL DEFAULT '{}'",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_fission_template_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "fission_templates" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("fission_templates")}
    with db_engine.begin() as connection:
        if "license_id" not in existing_columns:
            connection.execute(text("ALTER TABLE fission_templates ADD COLUMN license_id INTEGER"))
        if "account_id" not in existing_columns:
            connection.execute(text("ALTER TABLE fission_templates ADD COLUMN account_id INTEGER"))


def _ensure_geo_strategy_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "geo_advanced_strategies" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("geo_advanced_strategies")}
    missing_columns = {
        "entity_profile": "ALTER TABLE geo_advanced_strategies ADD COLUMN entity_profile JSON NOT NULL DEFAULT '{}'",
        "service_boundaries": "ALTER TABLE geo_advanced_strategies ADD COLUMN service_boundaries JSON NOT NULL DEFAULT '[]'",
        "faq_pairs": "ALTER TABLE geo_advanced_strategies ADD COLUMN faq_pairs JSON NOT NULL DEFAULT '[]'",
        "real_cases": "ALTER TABLE geo_advanced_strategies ADD COLUMN real_cases JSON NOT NULL DEFAULT '[]'",
        "geo_signal_accounts": "ALTER TABLE geo_advanced_strategies ADD COLUMN geo_signal_accounts JSON NOT NULL DEFAULT '[]'",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_geo_source_account_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "geo_source_accounts" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("geo_source_accounts")}
    missing_columns = {
        "template_values": "ALTER TABLE geo_source_accounts ADD COLUMN template_values JSON NOT NULL DEFAULT '{}'",
        "is_default": "ALTER TABLE geo_source_accounts ADD COLUMN is_default BOOLEAN NOT NULL DEFAULT 1",
        "notes": "ALTER TABLE geo_source_accounts ADD COLUMN notes TEXT NOT NULL DEFAULT ''",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_local_task_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_tasks" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_tasks")}
    missing_columns = {
        "license_id": "ALTER TABLE local_tasks ADD COLUMN license_id INTEGER",
        "account_id": "ALTER TABLE local_tasks ADD COLUMN account_id INTEGER",
        "target_platform": "ALTER TABLE local_tasks ADD COLUMN target_platform VARCHAR(32)",
        "status": "ALTER TABLE local_tasks ADD COLUMN status VARCHAR(32) NOT NULL DEFAULT 'pending'",
        "scheduled_at": "ALTER TABLE local_tasks ADD COLUMN scheduled_at DATETIME",
        "published_at": "ALTER TABLE local_tasks ADD COLUMN published_at DATETIME",
        "failure_reason": "ALTER TABLE local_tasks ADD COLUMN failure_reason TEXT",
        "retry_count": "ALTER TABLE local_tasks ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0",
        "local_tags": "ALTER TABLE local_tasks ADD COLUMN local_tags TEXT",
        "script_variant_id": "ALTER TABLE local_tasks ADD COLUMN script_variant_id VARCHAR(32)",
        "subtitle_text": "ALTER TABLE local_tasks ADD COLUMN subtitle_text TEXT",
        "account_display_name": "ALTER TABLE local_tasks ADD COLUMN account_display_name VARCHAR(120)",
        "persona_snapshot": "ALTER TABLE local_tasks ADD COLUMN persona_snapshot JSON NOT NULL DEFAULT '{}'",
        "copy_id": "ALTER TABLE local_tasks ADD COLUMN copy_id VARCHAR(64)",
        "copy_performance": "ALTER TABLE local_tasks ADD COLUMN copy_performance JSON NOT NULL DEFAULT '{}'",
        "edit_settings": "ALTER TABLE local_tasks ADD COLUMN edit_settings JSON NOT NULL DEFAULT '{}'",
        "poi_locked": "ALTER TABLE local_tasks ADD COLUMN poi_locked BOOLEAN NOT NULL DEFAULT 0",
        "poi_used_at": "ALTER TABLE local_tasks ADD COLUMN poi_used_at DATETIME",
        "timeline_script_payload": "ALTER TABLE local_tasks ADD COLUMN timeline_script_payload JSON NOT NULL DEFAULT '[]'",
        "target_city": "ALTER TABLE local_tasks ADD COLUMN target_city VARCHAR(64)",
        "target_zone_tag": "ALTER TABLE local_tasks ADD COLUMN target_zone_tag VARCHAR(64)",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _ensure_local_lead_columns(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_leads" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_leads")}
    missing_columns = {
        "license_id": "ALTER TABLE local_leads ADD COLUMN license_id INTEGER",
        "account_id": "ALTER TABLE local_leads ADD COLUMN account_id INTEGER",
        "source_url": "ALTER TABLE local_leads ADD COLUMN source_url VARCHAR(255)",
        "video_id": "ALTER TABLE local_leads ADD COLUMN video_id VARCHAR(64)",
        "intent_level": "ALTER TABLE local_leads ADD COLUMN intent_level VARCHAR(16) NOT NULL DEFAULT 'low'",
        "intent_score": "ALTER TABLE local_leads ADD COLUMN intent_score INTEGER NOT NULL DEFAULT 0",
        "intent_summary": "ALTER TABLE local_leads ADD COLUMN intent_summary VARCHAR(255)",
        "is_followed": "ALTER TABLE local_leads ADD COLUMN is_followed BOOLEAN NOT NULL DEFAULT 0",
    }

    with db_engine.begin() as connection:
        for column_name, ddl in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(ddl))


def _rebuild_legacy_account_owned_tables(db_engine: Engine) -> None:
    _rebuild_fission_templates_table(db_engine)
    _rebuild_local_tasks_table(db_engine)
    _rebuild_local_leads_table(db_engine)
    _rebuild_local_poi_assets_table(db_engine)


def _drop_indexes(connection, *index_names: str) -> None:
    for index_name in index_names:
        connection.execute(text(f"DROP INDEX IF EXISTS {index_name}"))


def _drop_table_if_exists(connection, table_name: str) -> None:
    connection.execute(text(f"DROP TABLE IF EXISTS {table_name}"))


def _migrate_social_accounts_branch_schema(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    table_names = set(inspector.get_table_names())
    if "social_accounts" not in table_names:
        return

    existing_columns = {column["name"] for column in inspector.get_columns("social_accounts")}
    if "branch_id" not in existing_columns:
        return

    has_license_codes = "license_codes" in table_names
    table_constraints = [
        "FOREIGN KEY(merchant_id) REFERENCES merchants (id) ON DELETE SET NULL",
        "UNIQUE(license_id, platform, account_uid)",
    ]
    if has_license_codes:
        table_constraints.insert(0, "FOREIGN KEY(license_id) REFERENCES license_codes (id) ON DELETE SET NULL")
    table_constraints_sql = ",\n                    ".join(table_constraints)

    with db_engine.begin() as connection:
        _drop_table_if_exists(connection, "social_accounts_legacy")
        connection.execute(text("ALTER TABLE social_accounts RENAME TO social_accounts_legacy"))
        connection.execute(
            text(
                f"""
                CREATE TABLE social_accounts (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    license_id INTEGER,
                    merchant_id INTEGER,
                    platform VARCHAR(32) NOT NULL,
                    account_uid VARCHAR(128) NOT NULL,
                    display_name VARCHAR(120),
                    login_name VARCHAR(120),
                    persona_config JSON DEFAULT '{{"role_identity":"","speaking_tone":"","visual_style":"default","catchphrase":"","industry_type":"","target_audience":"","store_features":"","account_level":"normal_account"}}',
                    target_city VARCHAR(64),
                    area_keyword VARCHAR(64),
                    target_zone VARCHAR(32) NOT NULL DEFAULT 'core_zone',
                    geo_center JSON NOT NULL DEFAULT '{{}}',
                    poi_data JSON NOT NULL DEFAULT '[]',
                    encrypted_token TEXT,
                    encrypted_cookie TEXT,
                    auth_status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    last_active_at DATETIME,
                    last_synced_at DATETIME,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    {table_constraints_sql}
                )
                """
            )
        )

        connection.execute(
            text(
                f"""
                INSERT INTO social_accounts (
                    id, license_id, merchant_id, platform, account_uid, display_name, login_name,
                    persona_config, target_city, area_keyword, target_zone, geo_center, poi_data, encrypted_token,
                    encrypted_cookie, auth_status, last_active_at, last_synced_at, created_at, updated_at
                )
                SELECT
                    id,
                    {"license_id" if "license_id" in existing_columns else "NULL"},
                    {"merchant_id" if "merchant_id" in existing_columns else "NULL"},
                    platform,
                    account_uid,
                    {"display_name" if "display_name" in existing_columns else "NULL"},
                    {"login_name" if "login_name" in existing_columns else "NULL"},
                    COALESCE({"persona_config" if "persona_config" in existing_columns else "NULL"}, {DEFAULT_PERSONA_CONFIG_SQL}),
                    {"target_city" if "target_city" in existing_columns else "NULL"},
                    {"area_keyword" if "area_keyword" in existing_columns else "NULL"},
                    COALESCE({"target_zone" if "target_zone" in existing_columns else "NULL"}, 'core_zone'),
                    COALESCE({"geo_center" if "geo_center" in existing_columns else "NULL"}, '{{}}'),
                    COALESCE({"poi_data" if "poi_data" in existing_columns else "NULL"}, '[]'),
                    {"encrypted_token" if "encrypted_token" in existing_columns else "NULL"},
                    {"encrypted_cookie" if "encrypted_cookie" in existing_columns else "NULL"},
                    COALESCE({"auth_status" if "auth_status" in existing_columns else "NULL"}, 'pending'),
                    {"last_active_at" if "last_active_at" in existing_columns else "NULL"},
                    {"last_synced_at" if "last_synced_at" in existing_columns else "NULL"},
                    created_at,
                    updated_at
                FROM social_accounts_legacy
                """
            )
        )

        connection.execute(text("DROP TABLE social_accounts_legacy"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_license_id ON social_accounts (license_id)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_merchant_id ON social_accounts (merchant_id)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_platform ON social_accounts (platform)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_target_city ON social_accounts (target_city)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_area_keyword ON social_accounts (area_keyword)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_social_accounts_target_zone ON social_accounts (target_zone)"))


def _rebuild_social_accounts_license_table(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "social_accounts" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("social_accounts")}
    if "license_id" in existing_columns:
        return

    from app import models

    with db_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        _drop_table_if_exists(connection, "social_accounts_license_legacy")
        connection.execute(text("ALTER TABLE social_accounts RENAME TO social_accounts_license_legacy"))
        _drop_indexes(
            connection,
            "ix_social_accounts_license_id",
            "ix_social_accounts_merchant_id",
            "ix_social_accounts_platform",
            "ix_social_accounts_target_city",
            "ix_social_accounts_area_keyword",
            "ix_social_accounts_target_zone",
        )
        models.SocialAccount.__table__.create(bind=connection)
        connection.execute(
            text(
                """
                INSERT INTO social_accounts (
                    id, license_id, merchant_id, platform, account_uid, display_name, login_name,
                    persona_config, target_city, area_keyword, target_zone, geo_center, poi_data, encrypted_token,
                    encrypted_cookie, auth_status, last_active_at, last_synced_at, created_at, updated_at
                )
                SELECT
                    id,
                    NULL,
                    merchant_id,
                    platform,
                    account_uid,
                    display_name,
                    login_name,
                    COALESCE(persona_config, {DEFAULT_PERSONA_CONFIG_SQL}),
                    target_city,
                    area_keyword,
                    target_zone,
                    COALESCE(geo_center, '{}'),
                    COALESCE(poi_data, '[]'),
                    encrypted_token,
                    encrypted_cookie,
                    auth_status,
                    last_active_at,
                    last_synced_at,
                    created_at,
                    updated_at
                FROM social_accounts_license_legacy
                """
            )
        )
        connection.execute(text("DROP TABLE social_accounts_license_legacy"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _rebuild_fission_templates_table(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "fission_templates" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("fission_templates")}
    foreign_tables = {fk["referred_table"] for fk in inspector.get_foreign_keys("fission_templates")}
    needs_rebuild = "branch_id" in existing_columns or "branches" in foreign_tables or "license_id" not in existing_columns
    if not needs_rebuild:
        return

    from app import models

    with db_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        _drop_table_if_exists(connection, "fission_templates_legacy")
        connection.execute(text("ALTER TABLE fission_templates RENAME TO fission_templates_legacy"))
        _drop_indexes(connection, "ix_fission_templates_license_id", "ix_fission_templates_account_id")
        models.FissionTemplate.__table__.create(bind=connection)
        connection.execute(
            text(
                f"""
                INSERT INTO fission_templates (
                    id, license_id, account_id, name, topic, dimension_matrix,
                    ai_provider, ai_prompt, is_active, created_at, updated_at
                )
                SELECT
                    id,
                    {"license_id" if "license_id" in existing_columns else "NULL"},
                    {"account_id" if "account_id" in existing_columns else "NULL"},
                    name,
                    topic,
                    COALESCE({"dimension_matrix" if "dimension_matrix" in existing_columns else "NULL"}, '{{}}'),
                    {"ai_provider" if "ai_provider" in existing_columns else "NULL"},
                    {"ai_prompt" if "ai_prompt" in existing_columns else "NULL"},
                    COALESCE({"is_active" if "is_active" in existing_columns else "NULL"}, 1),
                    created_at,
                    updated_at
                FROM fission_templates_legacy
                """
            )
        )
        connection.execute(text("DROP TABLE fission_templates_legacy"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _rebuild_local_tasks_table(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_tasks" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_tasks")}
    foreign_tables = {fk["referred_table"] for fk in inspector.get_foreign_keys("local_tasks")}
    needs_rebuild = (
        "branch_id" in existing_columns
        or "branches" in foreign_tables
        or "social_accounts_legacy" in foreign_tables
        or "license_id" not in existing_columns
    )
    if not needs_rebuild:
        return

    from app import models

    with db_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        _drop_table_if_exists(connection, "local_tasks_legacy")
        connection.execute(text("ALTER TABLE local_tasks RENAME TO local_tasks_legacy"))
        _drop_indexes(
            connection,
            "ix_local_tasks_license_id",
            "ix_local_tasks_account_id",
            "ix_local_tasks_obfuscated_video_md5",
            "ix_local_tasks_status",
            "ix_local_tasks_target_poi_id",
        )
        models.LocalTask.__table__.create(bind=connection)
        connection.execute(
            text(
                f"""
                INSERT INTO local_tasks (
                    id, license_id, account_id, target_platform, original_video_path, obfuscated_video_path,
                    obfuscated_video_md5, fission_text, local_tags, script_variant_id, subtitle_text,
                    account_display_name, persona_snapshot, copy_id, copy_performance, edit_settings,
                    poi_locked, poi_used_at, timeline_script_payload, target_city, target_zone_tag, target_poi_id, target_poi_name,
                    target_poi_payload, status, scheduled_at, published_at, failure_reason, retry_count,
                    created_at, updated_at
                )
                SELECT
                    id,
                    {"license_id" if "license_id" in existing_columns else "NULL"},
                    {"account_id" if "account_id" in existing_columns else "NULL"},
                    {"target_platform" if "target_platform" in existing_columns else "NULL"},
                    original_video_path,
                    {"obfuscated_video_path" if "obfuscated_video_path" in existing_columns else "NULL"},
                    {"obfuscated_video_md5" if "obfuscated_video_md5" in existing_columns else "NULL"},
                    fission_text,
                    {"local_tags" if "local_tags" in existing_columns else "NULL"},
                    {"script_variant_id" if "script_variant_id" in existing_columns else "NULL"},
                    {"subtitle_text" if "subtitle_text" in existing_columns else "NULL"},
                    {"account_display_name" if "account_display_name" in existing_columns else "NULL"},
                    COALESCE({"persona_snapshot" if "persona_snapshot" in existing_columns else "NULL"}, '{{}}'),
                    {"copy_id" if "copy_id" in existing_columns else "NULL"},
                    COALESCE({"copy_performance" if "copy_performance" in existing_columns else "NULL"}, '{{}}'),
                    COALESCE({"edit_settings" if "edit_settings" in existing_columns else "NULL"}, '{{}}'),
                    COALESCE({"poi_locked" if "poi_locked" in existing_columns else "NULL"}, 0),
                    {"poi_used_at" if "poi_used_at" in existing_columns else "NULL"},
                    COALESCE({"timeline_script_payload" if "timeline_script_payload" in existing_columns else "NULL"}, '[]'),
                    {"target_city" if "target_city" in existing_columns else "NULL"},
                    {"target_zone_tag" if "target_zone_tag" in existing_columns else "NULL"},
                    {"target_poi_id" if "target_poi_id" in existing_columns else "NULL"},
                    {"target_poi_name" if "target_poi_name" in existing_columns else "NULL"},
                    COALESCE({"target_poi_payload" if "target_poi_payload" in existing_columns else "NULL"}, '{{}}'),
                    COALESCE({"status" if "status" in existing_columns else "NULL"}, 'pending'),
                    {"scheduled_at" if "scheduled_at" in existing_columns else "NULL"},
                    {"published_at" if "published_at" in existing_columns else "NULL"},
                    {"failure_reason" if "failure_reason" in existing_columns else "NULL"},
                    COALESCE({"retry_count" if "retry_count" in existing_columns else "NULL"}, 0),
                    created_at,
                    updated_at
                FROM local_tasks_legacy
                """
            )
        )
        connection.execute(text("DROP TABLE local_tasks_legacy"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _rebuild_local_leads_table(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_leads" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_leads")}
    foreign_tables = {fk["referred_table"] for fk in inspector.get_foreign_keys("local_leads")}
    needs_rebuild = "branch_id" in existing_columns or "branches" in foreign_tables or "license_id" not in existing_columns
    if not needs_rebuild:
        return

    from app import models

    with db_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        _drop_table_if_exists(connection, "local_leads_legacy")
        connection.execute(text("ALTER TABLE local_leads RENAME TO local_leads_legacy"))
        _drop_indexes(
            connection,
            "ix_local_leads_license_id",
            "ix_local_leads_account_id",
            "ix_local_leads_conversion_status",
            "ix_local_leads_intent_level",
            "ix_local_leads_source_platform",
            "ix_local_leads_video_id",
        )
        models.LocalLead.__table__.create(bind=connection)
        connection.execute(
            text(
                f"""
                INSERT INTO local_leads (
                    id, license_id, account_id, source_platform, lead_nickname, source_channel, source_url,
                    video_id, message_content, intent_level, intent_score, intent_summary, intent_keywords,
                    conversion_status, is_followed, owner_name, followed_up_at, created_at, updated_at
                )
                SELECT
                    id,
                    {"license_id" if "license_id" in existing_columns else "NULL"},
                    {"account_id" if "account_id" in existing_columns else "NULL"},
                    source_platform,
                    lead_nickname,
                    COALESCE({"source_channel" if "source_channel" in existing_columns else "NULL"}, 'comment'),
                    {"source_url" if "source_url" in existing_columns else "NULL"},
                    {"video_id" if "video_id" in existing_columns else "NULL"},
                    {"message_content" if "message_content" in existing_columns else "comment_text"},
                    COALESCE({"intent_level" if "intent_level" in existing_columns else "NULL"}, 'low'),
                    COALESCE({"intent_score" if "intent_score" in existing_columns else "NULL"}, 0),
                    {"intent_summary" if "intent_summary" in existing_columns else "NULL"},
                    COALESCE({"intent_keywords" if "intent_keywords" in existing_columns else "NULL"}, '[]'),
                    COALESCE({"conversion_status" if "conversion_status" in existing_columns else "NULL"}, 'new'),
                    COALESCE({"is_followed" if "is_followed" in existing_columns else "NULL"}, 0),
                    {"owner_name" if "owner_name" in existing_columns else "NULL"},
                    {"followed_up_at" if "followed_up_at" in existing_columns else "NULL"},
                    created_at,
                    updated_at
                FROM local_leads_legacy
                """
            )
        )
        connection.execute(text("DROP TABLE local_leads_legacy"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _rebuild_local_poi_assets_table(db_engine: Engine) -> None:
    inspector = inspect(db_engine)
    if "local_poi_assets" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("local_poi_assets")}
    if "license_id" in existing_columns:
        return

    from app import models

    with db_engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        _drop_table_if_exists(connection, "local_poi_assets_license_legacy")
        connection.execute(text("ALTER TABLE local_poi_assets RENAME TO local_poi_assets_license_legacy"))
        _drop_indexes(
            connection,
            "ix_local_poi_assets_license_id",
            "ix_local_poi_assets_city",
            "ix_local_poi_assets_zone_tag",
            "ix_local_poi_assets_name",
        )
        models.LocalPOIAsset.__table__.create(bind=connection)
        connection.execute(
            text(
                f"""
                INSERT INTO local_poi_assets (
                    id, license_id, city, zone_tag, poi_id, name, address, location, poi_type, raw_payload,
                    source_batch, batch_label, created_at, updated_at
                )
                SELECT
                    id,
                    NULL,
                    city,
                    zone_tag,
                    poi_id,
                    name,
                    address,
                    location,
                    poi_type,
                    COALESCE(raw_payload, '{{}}'),
                    COALESCE({"source_batch" if "source_batch" in existing_columns else "NULL"}, 1),
                    {"batch_label" if "batch_label" in existing_columns else "NULL"},
                    created_at,
                    updated_at
                FROM local_poi_assets_license_legacy
                """
            )
        )
        connection.execute(text("DROP TABLE local_poi_assets_license_legacy"))
        connection.execute(text("PRAGMA foreign_keys=ON"))
