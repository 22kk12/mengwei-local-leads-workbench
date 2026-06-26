from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.publisher.browser_manager import BrowserManager
from app.services.browser_profile_policy import (
    BrowserProfileRiskBlockedError,
    PROFILE_POLICY_MARKER,
    assert_profile_launch_allowed,
    build_browser_profile_policy,
)


class AccountStub:
    def __init__(
        self,
        *,
        account_id: int = 1,
        platform: str = "douyin",
        auth_status: str = "connected",
        persona_config: dict | None = None,
    ) -> None:
        self.id = account_id
        self.platform = platform
        self.auth_status = auth_status
        self.persona_config = persona_config or {"account_level": "normal_account"}


def test_browser_profile_policy_allows_normal_connected_account() -> None:
    account = AccountStub(account_id=8, platform="xiaohongshu")

    policy = build_browser_profile_policy(account.id, account=account)

    assert policy.profile_key == "account_8"
    assert policy.platform == "xiaohongshu"
    assert policy.locale == "zh-CN"
    assert policy.timezone_id == "Asia/Shanghai"
    assert policy.viewport == {"width": 1440, "height": 900}
    assert policy.launch_allowed is True
    assert policy.manual_intervention_required is False
    assert policy.block_reason is None


def test_browser_profile_policy_accepts_custom_profile_key() -> None:
    account = AccountStub(account_id=8, platform="zhihu")

    policy = build_browser_profile_policy(account.id, account=account, profile_key="geo_source_8")

    assert policy.account_id == 8
    assert policy.profile_key == "geo_source_8"
    assert policy.platform == "zhihu"


def test_browser_profile_policy_blocks_risk_account() -> None:
    account = AccountStub(persona_config={"account_level": "risk_account"})

    policy = build_browser_profile_policy(account.id, account=account)

    assert policy.launch_allowed is False
    assert policy.manual_intervention_required is True
    assert policy.block_reason == "risk_account"
    try:
        assert_profile_launch_allowed(policy)
    except BrowserProfileRiskBlockedError as exc:
        assert "risk_account" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("risk account should be blocked before browser launch")


def test_browser_profile_policy_blocks_active_cooldown() -> None:
    future = datetime.now(timezone.utc) + timedelta(hours=2)
    account = AccountStub(
        persona_config={
            "account_level": "normal_account",
            "cooldown_until": future.isoformat(),
            "cooldown_reason": "captcha visible",
        }
    )

    policy = build_browser_profile_policy(account.id, account=account)

    assert policy.launch_allowed is False
    assert policy.manual_intervention_required is True
    assert policy.block_reason == "account_cooldown"
    assert policy.cooldown_reason == "captcha visible"


def test_browser_manager_writes_profile_policy_marker(tmp_path) -> None:
    manager = BrowserManager()
    original_profiles_dir = manager.settings.browser_profiles_dir
    try:
        manager.settings.browser_profiles_dir = str(tmp_path)
        account = AccountStub(account_id=77, platform="douyin")
        profile_dir = manager.get_profile_dir(account.id)
        policy = build_browser_profile_policy(account.id, account=account)

        marker = manager._write_profile_policy_marker(profile_dir, policy)
    finally:
        manager.settings.browser_profiles_dir = original_profiles_dir

    assert marker.name == PROFILE_POLICY_MARKER
    payload = marker.read_text(encoding="utf-8")
    assert '"account_id": 77' in payload
    assert '"platform": "douyin"' in payload
    assert '"reset_policy": "preserve_login_state_by_default"' in payload


def test_browser_manager_profile_dir_accepts_custom_profile_key(tmp_path) -> None:
    manager = BrowserManager()
    original_profiles_dir = manager.settings.browser_profiles_dir
    try:
        manager.settings.browser_profiles_dir = str(tmp_path)

        profile_dir = manager.get_profile_dir(77, profile_key="geo_source_77")
    finally:
        manager.settings.browser_profiles_dir = original_profiles_dir

    assert profile_dir.name == "geo_source_77"
    assert profile_dir.exists()
    assert not (tmp_path / "account_77").exists()
