from __future__ import annotations

from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api.router import api_router
from app.core.config import Settings
from app.db.base import Base
from app.db.session import build_engine, get_db
from app.schemas.license import AuthVerifyRequest, LicenseCodeCreate
from app.services.license_service import create_license, verify_remote_license_device
import app.services.local_provider_config as provider_config
import app.services.runtime_policy as runtime_policy_module
from app.services.local_provider_config import MapProviderConfig


def _build_client_without_admin_override(database_path) -> TestClient:
    engine = build_engine(f"sqlite:///{database_path.as_posix()}", sql_echo=False)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    app = FastAPI()
    app.include_router(api_router, prefix="/api")

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.state.testing_session_factory = testing_session
    app.state.testing_engine = engine
    return TestClient(app)


def test_public_auth_verify_works_without_admin_session(workspace_tmp_path) -> None:
    client = _build_client_without_admin_override(workspace_tmp_path / "public-auth.db")
    try:
        with client.app.state.testing_session_factory() as db:
            create_license(
                db,
                LicenseCodeCreate(
                    customer_name="formal-public-client",
                    max_devices=1,
                    code="PUBLIC-AUTH-0001",
                ),
            )

        response = client.post(
            "/api/v1/public/auth/verify",
            json={
                "license_code": "PUBLIC-AUTH-0001",
                "device_id": "public-device-001",
                "device_name": "formal desktop",
            },
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["customer_name"] == "formal-public-client"
        assert payload["device_fingerprint"] == "public-device-001"

        admin_response = client.get("/api/v1/licenses")
        assert admin_response.status_code == 401
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_remote_license_verify_mirrors_server_license_locally(client, monkeypatch) -> None:
    remote_payload = {
        "license_id": 42,
        "masked_code": "REMO****0001",
        "customer_name": "remote-client",
        "plan_name": "formal",
        "role": "client",
        "status": "active",
        "expires_at": None,
        "max_devices": 1,
        "bound_device_count": 1,
        "device_fingerprint": "remote-device-001",
        "device_name": "office pc",
        "activated_at": datetime.now(timezone.utc).isoformat(),
        "message": "Activated.",
    }

    def fake_request_remote_json(method, settings, path, payload=None):
        assert method == "POST"
        assert path == "/api/v1/public/auth/verify"
        assert payload["license_code"] == "REMOTE-AUTH-0001"
        return remote_payload

    monkeypatch.setattr("app.services.license_service._request_remote_json", fake_request_remote_json)

    with client.app.state.testing_session_factory() as db:
        verified = verify_remote_license_device(
            db,
            AuthVerifyRequest(
                license_code="REMOTE-AUTH-0001",
                device_id="remote-device-001",
                device_name="office pc",
            ),
            Settings(
                license_auth_mode="remote",
                license_server_base_url="https://auth.example.test",
            ),
        )

        assert verified.license_id == 42
        local_license = db.get(__import__("app.models", fromlist=["LicenseCode"]).LicenseCode, 42)
        assert local_license is not None
        assert local_license.customer_name == "remote-client"
        assert local_license.code == "REMOTE-42"
        assert local_license.bound_devices[0]["device_fingerprint"] == "remote-device-001"


def test_public_version_policy_works_without_admin_session(workspace_tmp_path) -> None:
    client = _build_client_without_admin_override(workspace_tmp_path / "public-version.db")
    try:
        response = client.get("/api/v1/public/version-policy")

        assert response.status_code == 200
        payload = response.json()
        assert payload["platform"] == "desktop"
        assert payload["current_version"] == "0.1.0"
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_public_runtime_mode_exposes_formal_vs_test_boundary(monkeypatch, workspace_tmp_path) -> None:
    monkeypatch.setattr(
        "app.api.v1.routes.public.get_settings",
        lambda: Settings(
            build_profile="prod",
            runtime_env_key="prod",
            runtime_env_label="正式环境",
            license_auth_mode="remote",
            admin_web_enabled=False,
        ),
    )
    client = _build_client_without_admin_override(workspace_tmp_path / "runtime-mode.db")
    try:
        response = client.get("/api/v1/public/runtime-mode")

        assert response.status_code == 200
        payload = response.json()
        assert payload["version_type"] == "正式版"
        assert payload["environment_type"] == "prod"
        assert payload["environment_label"] == "正式环境"
        assert payload["authorization_status"] == "正式授权"
        assert payload["build_profile"] == "prod"
        assert payload["admin_web_enabled"] is False
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_public_runtime_policy_works_without_admin_session(monkeypatch, workspace_tmp_path) -> None:
    monkeypatch.setattr(provider_config, "CONFIG_PATH", workspace_tmp_path / "empty-local-provider-config.json")
    monkeypatch.delenv("RUNTIME_CLIENT_SECRETS_ALLOWED", raising=False)
    monkeypatch.delenv("RUNTIME_AMAP_JS_KEY", raising=False)
    monkeypatch.delenv("RUNTIME_AMAP_PROVIDER_MODE", raising=False)
    monkeypatch.delenv("AMAP_API_KEY", raising=False)
    monkeypatch.delenv("AMAP_PROXY_KEY", raising=False)
    monkeypatch.delenv("AMAP_PROXY_BASE_URL", raising=False)
    monkeypatch.setattr(runtime_policy_module, "load_map_provider_config", lambda: MapProviderConfig())
    client = _build_client_without_admin_override(workspace_tmp_path / "runtime-policy.db")
    try:
        response = client.get("/api/v1/public/runtime-policy")

        assert response.status_code == 200
        payload = response.json()
        assert payload["config_version"] == "local-default-v1"
        assert payload["poi_policy"]["default_scan_rounds"] == 9
        assert payload["poi_policy"]["max_scan_rounds"] == 25
        assert payload["poi_policy"]["min_spacing_meters"] == 1000
        assert payload["video_policy"]["editing_execution"] == "local_client"
        assert payload["video_policy"]["music_selection_mode"] == "random"
        assert payload["provider_proxy_policy"]["client_secrets_allowed"] is False
        assert payload["provider_proxy_policy"]["amap_js_key"] == ""
        assert "xiaohongshu" in {item["platform"] for item in payload["platform_policies"]}
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_public_runtime_policy_can_be_overridden_by_environment(monkeypatch, workspace_tmp_path) -> None:
    monkeypatch.setattr(provider_config, "CONFIG_PATH", workspace_tmp_path / "empty-local-provider-config.json")
    monkeypatch.delenv("RUNTIME_CLIENT_SECRETS_ALLOWED", raising=False)
    monkeypatch.delenv("AMAP_API_KEY", raising=False)
    monkeypatch.delenv("AMAP_PROXY_KEY", raising=False)
    monkeypatch.delenv("AMAP_PROXY_BASE_URL", raising=False)
    monkeypatch.setattr(runtime_policy_module, "load_map_provider_config", lambda: MapProviderConfig())
    monkeypatch.setenv("RUNTIME_POLICY_VERSION", "ops-20260517")
    monkeypatch.setenv("RUNTIME_POI_DEFAULT_SCAN_ROUNDS", "12")
    monkeypatch.setenv("RUNTIME_VIDEO_MUSIC_VOLUME", "0.25")
    monkeypatch.setenv("RUNTIME_WECHAT_CHANNELS_AUTO_SUBMIT_ENABLED", "true")
    monkeypatch.setenv("RUNTIME_AMAP_JS_KEY", "js-key-from-server")

    client = _build_client_without_admin_override(workspace_tmp_path / "runtime-policy-env.db")
    try:
        response = client.get("/api/v1/public/runtime-policy")

        assert response.status_code == 200
        payload = response.json()
        assert payload["config_version"] == "ops-20260517"
        assert payload["poi_policy"]["default_scan_rounds"] == 12
        assert payload["video_policy"]["music_volume"] == 0.25
        assert payload["feature_flags"]["wechat_channels_auto_submit_enabled"] is True
        assert payload["provider_proxy_policy"]["amap_js_key"] == "js-key-from-server"
        channel_policy = next(
            item for item in payload["platform_policies"] if item["platform"] == "wechat_channels_web"
        )
        assert channel_policy["auto_submit_enabled"] is True
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_public_runtime_policy_uses_remote_policy_when_configured(monkeypatch, workspace_tmp_path) -> None:
    remote_policy = {
        "config_version": "remote-ops-20260518",
        "environment": "prod",
        "feature_flags": {},
        "poi_policy": {"default_scan_rounds": 9, "max_scan_rounds": 25, "min_spacing_meters": 1000},
        "video_policy": {"editing_execution": "local_client"},
        "provider_proxy_policy": {
            "amap_provider_mode": "server_proxy",
            "amap_js_key": "remote-js-key",
            "llm_provider_mode": "server_proxy",
            "client_secrets_allowed": False,
        },
        "platform_policies": [],
    }

    monkeypatch.setattr(
        "app.api.v1.routes.public.get_settings",
        lambda: Settings(
            license_auth_mode="remote",
            license_server_base_url="https://auth.example.test",
        ),
    )
    monkeypatch.setattr("app.api.v1.routes.public.get_remote_runtime_policy", lambda settings: remote_policy)

    client = _build_client_without_admin_override(workspace_tmp_path / "runtime-policy-remote.db")
    try:
        response = client.get("/api/v1/public/runtime-policy")

        assert response.status_code == 200
        payload = response.json()
        assert payload["config_version"] == "remote-ops-20260518"
        assert payload["provider_proxy_policy"]["amap_js_key"] == "remote-js-key"
    finally:
        client.close()
        Base.metadata.drop_all(client.app.state.testing_engine)
        client.app.state.testing_engine.dispose()


def test_local_auth_version_policy_uses_remote_policy_when_configured(client, monkeypatch) -> None:
    remote_policy = {
        "platform": "desktop",
        "current_version": "1.0.0",
        "minimum_supported_version": "0.9.0",
        "force_upgrade": True,
        "download_url": "https://download.example.test/mengwei.zip",
        "release_notes": "upgrade required",
    }

    monkeypatch.setattr(
        "app.api.v1.routes.auth.get_settings",
        lambda: Settings(
            license_auth_mode="remote",
            license_server_base_url="https://auth.example.test",
        ),
    )
    monkeypatch.setattr(
        "app.api.v1.routes.auth.get_remote_version_policy",
        lambda settings, platform="desktop": remote_policy,
    )

    response = client.get("/api/v1/auth/version-policy?platform=desktop")

    assert response.status_code == 200
    payload = response.json()
    assert payload["current_version"] == "1.0.0"
    assert payload["force_upgrade"] is True
