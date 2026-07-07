from __future__ import annotations

import importlib.util
from pathlib import Path
import sys

from app.platform_capabilities import normalize_platform


_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "release_smoke_check.py"
_SPEC = importlib.util.spec_from_file_location("release_smoke_check", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
smoke_check = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = smoke_check
_SPEC.loader.exec_module(smoke_check)


def _seed_account(
    client,
    *,
    platform: str,
    account_uid: str,
    auth_status: str,
    target_city: str = "本地城市",
    area_keyword: str = "铜山区",
) -> None:
    payload = {
        "platform": normalize_platform(platform),
        "account_uid": account_uid,
        "display_name": account_uid,
        "login_name": account_uid,
        "persona_config": {
            "role_identity": "门店老板",
            "speaking_tone": "直接",
            "visual_style": "default",
            "catchphrase": "到店看",
        },
        "target_city": target_city,
        "area_keyword": area_keyword,
        "target_zone": "core_zone",
        "geo_center": {},
        "poi_data": [],
        "encrypted_token": None,
        "encrypted_cookie": None,
        "auth_status": auth_status,
        "last_active_at": None,
        "last_synced_at": None,
    }
    response = client.post("/api/v1/social-accounts", json=payload)
    assert response.status_code == 201, response.text


def test_release_smoke_check_passes_with_connected_delivery_accounts(client) -> None:
    _seed_account(client, platform="douyin", account_uid="douyin-001", auth_status="connected")
    _seed_account(
        client,
        platform="wechat_channels_web",
        account_uid="channels-001",
        auth_status="connected",
    )
    _seed_account(client, platform="xiaohongshu", account_uid="xhs-001", auth_status="connected")

    payload = client.get("/api/v1/social-accounts?limit=500").json()
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        smoke_check._check_publishable_accounts(
            f"{client.base_url}/api",
            findings,
            skip_real_account=False,
            strict_xhs=False,
        )
    finally:
        smoke_check._fetch_json = original_fetch_json

    assert any("douyin=1" in item.message for item in findings)
    assert any("wechat_channels_web=1" in item.message for item in findings)
    assert any("xiaohongshu=1" in item.message for item in findings)


def test_release_smoke_check_fails_when_channels_connected_account_missing(client) -> None:
    _seed_account(client, platform="douyin", account_uid="douyin-001", auth_status="connected")
    _seed_account(
        client,
        platform="wechat_channels_web",
        account_uid="channels-001",
        auth_status="pending",
    )
    _seed_account(client, platform="xiaohongshu", account_uid="xhs-001", auth_status="connected")

    payload = client.get("/api/v1/social-accounts?limit=500").json()
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        smoke_check._check_publishable_accounts(
            f"{client.base_url}/api",
            findings,
            skip_real_account=False,
            strict_xhs=False,
        )
    except smoke_check.SmokeCheckError as exc:
        assert "wechat_channels_web" in str(exc)
    else:
        raise AssertionError("Expected SmokeCheckError when no connected video-channel account exists")
    finally:
        smoke_check._fetch_json = original_fetch_json


def test_release_smoke_check_requires_xhs_even_without_strict_xhs(client) -> None:
    _seed_account(client, platform="douyin", account_uid="douyin-001", auth_status="connected")
    _seed_account(client, platform="wechat_channels_web", account_uid="channels-001", auth_status="connected")

    payload = client.get("/api/v1/social-accounts?limit=500").json()
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        try:
            smoke_check._check_publishable_accounts(
                f"{client.base_url}/api",
                findings,
                skip_real_account=False,
                strict_xhs=False,
            )
        except smoke_check.SmokeCheckError as exc:
            assert "xiaohongshu" in str(exc)
        else:
            raise AssertionError("Expected delivery smoke check to require a connected xiaohongshu account")
    finally:
        smoke_check._fetch_json = original_fetch_json


def test_release_smoke_check_requires_xhs_for_delivery(client) -> None:
    _seed_account(client, platform="douyin", account_uid="douyin-001", auth_status="connected")
    _seed_account(client, platform="wechat_channels_web", account_uid="channels-001", auth_status="connected")

    payload = client.get("/api/v1/social-accounts?limit=500").json()
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        try:
            smoke_check._check_publishable_accounts(
                f"{client.base_url}/api",
                findings,
                skip_real_account=False,
            )
        except smoke_check.SmokeCheckError as exc:
            assert "xiaohongshu" in str(exc)
        else:
            raise AssertionError("Expected delivery smoke check to require a connected xiaohongshu account")
    finally:
        smoke_check._fetch_json = original_fetch_json


def test_release_smoke_check_normalizes_api_base_url() -> None:
    assert smoke_check._api_path("http://127.0.0.1:8000/api", "/v1/health") == "/v1/health"
    assert smoke_check._api_path("http://127.0.0.1:8000/api/v1", "/v1/health") == "/health"


def test_release_smoke_check_requires_geo_source_accounts_for_delivery() -> None:
    payload = [
        {"platform": "zhihu", "account_name": "zhihu-001", "opened_status": "manual"},
        {"platform": "toutiao", "account_name": "toutiao-001", "opened_status": "manual"},
    ]
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        try:
            smoke_check._check_geo_source_accounts("http://testserver/api", findings)
        except smoke_check.SmokeCheckError as exc:
            assert "baijiahao" in str(exc)
        else:
            raise AssertionError("Expected GEO delivery smoke check to require baijiahao")
    finally:
        smoke_check._fetch_json = original_fetch_json


def test_release_smoke_check_does_not_require_doubao_signal_accounts(client) -> None:
    _seed_account(client, platform="douyin", account_uid="douyin-001", auth_status="connected")
    _seed_account(client, platform="wechat_channels_web", account_uid="channels-001", auth_status="connected")
    _seed_account(client, platform="xiaohongshu", account_uid="xhs-001", auth_status="connected")

    payload = client.get("/api/v1/social-accounts?limit=500").json()
    findings: list[smoke_check.Finding] = []
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        smoke_check._check_publishable_accounts(
            f"{client.base_url}/api",
            findings,
            skip_real_account=False,
            strict_xhs=False,
        )
    finally:
        smoke_check._fetch_json = original_fetch_json

    messages = "\n".join(item.message for item in findings)
    assert "douyin=1" in messages
    assert "wechat_channels_web=1" in messages
    assert "toutiao" not in messages
    assert "website" not in messages
    assert "maps" not in messages


def test_release_smoke_check_warns_about_pending_task_readiness() -> None:
    findings: list[smoke_check.Finding] = []
    payload = {
        "scheduler": {"active": True},
        "queue": {"failed": 0, "waiting_manual_action": 0},
        "pending_task_warnings": [
            {
                "id": 101,
                "warning_codes": ["missing_account", "missing_poi"],
                "message": "missing bindings",
            }
        ],
    }
    original_fetch_json = smoke_check._fetch_json
    smoke_check._fetch_json = lambda _base_url, _path, _params=None: payload
    try:
        smoke_check._check_runtime_status(
            "http://testserver/api",
            findings,
            allow_failed_tasks=0,
            allow_waiting_manual=0,
        )
    finally:
        smoke_check._fetch_json = original_fetch_json

    messages = "\n".join(item.message for item in findings)
    assert "pending task readiness warnings" in messages
    assert "#101" in messages

