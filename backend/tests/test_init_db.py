from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.db.init_db import _migrate_social_accounts_branch_schema


def test_social_accounts_branch_legacy_schema_is_migrated() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE merchants (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(120) NOT NULL)"))
        connection.execute(
            text(
                """
                CREATE TABLE social_accounts (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    branch_id INTEGER NOT NULL,
                    platform VARCHAR(32) NOT NULL,
                    account_uid VARCHAR(128) NOT NULL,
                    display_name VARCHAR(120),
                    login_name VARCHAR(120),
                    encrypted_token TEXT,
                    encrypted_cookie TEXT,
                    auth_status VARCHAR(32) NOT NULL,
                    last_active_at DATETIME,
                    last_synced_at DATETIME,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO social_accounts (
                    id, branch_id, platform, account_uid, display_name, login_name,
                    encrypted_token, encrypted_cookie, auth_status, last_active_at,
                    last_synced_at, created_at, updated_at
                ) VALUES (
                    1, 88, 'douyin', 'douyin-001', '测试账号', 'login-name',
                    NULL, NULL, 'connected', NULL, NULL, '2026-04-23 12:00:00', '2026-04-23 12:00:00'
                )
                """
            )
        )

    _migrate_social_accounts_branch_schema(engine)

    inspector = inspect(engine)
    columns = {column["name"] for column in inspector.get_columns("social_accounts")}
    assert "branch_id" not in columns
    assert {"merchant_id", "target_city", "area_keyword", "target_zone", "geo_center", "poi_data"} <= columns

    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT id, platform, account_uid, auth_status, target_zone, geo_center, poi_data FROM social_accounts")
        ).fetchall()
        assert rows == [(1, "douyin", "douyin-001", "connected", "core_zone", "{}", "[]")]

        connection.execute(
            text(
                """
                INSERT INTO social_accounts (
                    platform, account_uid, display_name, target_city, area_keyword, target_zone,
                    geo_center, poi_data, auth_status, created_at, updated_at
                ) VALUES (
                    'douyin', 'douyin-002', '新账号', '南京', '建邺', 'wealth_zone',
                    '{}', '[]', 'pending', '2026-04-23 12:00:00', '2026-04-23 12:00:00'
                )
                """
            )
        )

        count = connection.execute(text("SELECT COUNT(*) FROM social_accounts")).scalar_one()
        assert count == 2
