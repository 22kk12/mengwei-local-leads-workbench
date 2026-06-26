from sqlalchemy import create_engine, inspect

from app.db.base import Base
from app.models import (
    ClientVersionPolicy,
    FissionTemplate,
    GeoAdvancedStrategy,
    GeoRoleProfile,
    GeoSimulationUsage,
    LicenseLoginEvent,
    LocalLead,
    LocalTask,
    Merchant,
    SeoTrainingProfile,
    SocialAccount,
)


def test_all_required_tables_and_foreign_keys_exist() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())

    assert tables == {
        "account_poi_locks",
        "client_version_policies",
        "fission_templates",
        "geo_advanced_strategies",
        "geo_role_profiles",
        "geo_simulation_usage",
        "license_codes",
        "license_login_events",
        "local_leads",
        "local_poi_assets",
        "local_tasks",
        "merchants",
        "seo_training_profiles",
        "social_accounts",
    }

    social_account_fks = inspector.get_foreign_keys("social_accounts")
    template_fks = inspector.get_foreign_keys("fission_templates")
    geo_strategy_fks = inspector.get_foreign_keys("geo_advanced_strategies")
    geo_role_fks = inspector.get_foreign_keys("geo_role_profiles")
    geo_usage_fks = inspector.get_foreign_keys("geo_simulation_usage")
    task_fks = inspector.get_foreign_keys("local_tasks")
    lead_fks = inspector.get_foreign_keys("local_leads")
    seo_training_fks = inspector.get_foreign_keys("seo_training_profiles")

    social_account_referred_tables = {fk["referred_table"] for fk in social_account_fks}
    assert social_account_referred_tables == {"license_codes", "merchants"}
    assert {fk["referred_table"] for fk in template_fks} == {"license_codes", "social_accounts"}
    assert {fk["referred_table"] for fk in geo_strategy_fks} == {"license_codes", "social_accounts"}
    assert {fk["referred_table"] for fk in geo_role_fks} == {"license_codes"}
    assert {fk["referred_table"] for fk in geo_usage_fks} == {"license_codes", "social_accounts"}
    assert {fk["referred_table"] for fk in task_fks} == {"license_codes", "social_accounts"}
    assert {fk["referred_table"] for fk in lead_fks} == {"license_codes", "social_accounts"}
    assert {fk["referred_table"] for fk in seo_training_fks} == {"license_codes"}

    task_columns = {column["name"] for column in inspector.get_columns("local_tasks")}
    assert {"status", "scheduled_at", "published_at", "failure_reason", "retry_count"} <= task_columns

    account_columns = {column["name"] for column in inspector.get_columns("social_accounts")}
    assert {"target_city", "area_keyword", "target_zone", "geo_center", "poi_data"} <= account_columns

    poi_columns = {column["name"] for column in inspector.get_columns("local_poi_assets")}
    assert {"city", "zone_tag", "poi_id", "name", "address", "location", "raw_payload"} <= poi_columns

    license_columns = {column["name"] for column in inspector.get_columns("license_codes")}
    assert {"code", "customer_name", "role", "status", "expires_at", "max_devices", "bound_devices"} <= license_columns

    version_columns = {column["name"] for column in inspector.get_columns("client_version_policies")}
    assert {"platform", "current_version", "minimum_supported_version", "force_upgrade"} <= version_columns

    login_event_columns = {column["name"] for column in inspector.get_columns("license_login_events")}
    assert {"license_id", "device_fingerprint", "status", "reason"} <= login_event_columns

    geo_columns = {column["name"] for column in inspector.get_columns("geo_advanced_strategies")}
    assert {"entity_profile", "service_boundaries", "faq_pairs", "real_cases", "geo_signal_accounts"} <= geo_columns

    training_columns = {column["name"] for column in inspector.get_columns("seo_training_profiles")}
    assert {"brand_name", "city", "core_services", "store_advantages", "real_cases", "pain_points", "is_active"} <= training_columns

    geo_role_columns = {column["name"] for column in inspector.get_columns("geo_role_profiles")}
    assert {"brand_name", "city", "core_services", "store_advantages", "real_cases", "pain_points", "is_active"} <= geo_role_columns


def test_relationship_cascade_configuration_is_bound_to_models() -> None:
    assert Merchant.social_accounts.property.back_populates == "merchant"
    assert SocialAccount.merchant.property.back_populates == "social_accounts"
    assert SocialAccount.fission_templates.property.back_populates == "account"
    assert SocialAccount.geo_strategy.property.back_populates == "account"
    assert SocialAccount.local_tasks.property.back_populates == "account"
    assert SocialAccount.local_leads.property.back_populates == "account"
    assert FissionTemplate.account.property.back_populates == "fission_templates"
    assert GeoAdvancedStrategy.account.property.back_populates == "geo_strategy"
    assert LocalTask.account.property.back_populates == "local_tasks"
    assert LocalLead.account.property.back_populates == "local_leads"
    assert GeoSimulationUsage.__tablename__ == "geo_simulation_usage"
    assert ClientVersionPolicy.__tablename__ == "client_version_policies"
    assert LicenseLoginEvent.__tablename__ == "license_login_events"
    assert SeoTrainingProfile.__tablename__ == "seo_training_profiles"
    assert GeoRoleProfile.__tablename__ == "geo_role_profiles"
