from __future__ import annotations

import asyncio

import app.services.account_status_checker as account_status_checker
from app.api.v1.routes import accounts as accounts_route_module
from app.publisher.auth_probe import AuthProbeResult
from app.publisher import BasePlaywrightPublisher, BrowserManager, LoginHijackError, LoginHijackInterruptedError


class FakePage:
    def __init__(self) -> None:
        self.goto_calls: list[tuple[str, str]] = []
        self.wait_selector_calls: list[tuple[str, int]] = []
        self.bring_to_front_called = False
        self.raise_target_closed = False
        self.raise_goto_aborted = False
        self.raise_goto_timeout = False

    async def goto(self, url: str, wait_until: str, timeout: int | None = None) -> None:
        self.goto_calls.append((url, wait_until))
        if self.raise_goto_aborted:
            raise RuntimeError("Page.goto: net::ERR_ABORTED at https://creator.douyin.com/")
        if self.raise_goto_timeout:
            raise RuntimeError("Page.goto: net::ERR_TIMED_OUT at https://creator.douyin.com/")

    async def bring_to_front(self) -> None:
        self.bring_to_front_called = True

    async def wait_for_selector(self, selector: str, timeout: int) -> None:
        self.wait_selector_calls.append((selector, timeout))
        if self.raise_target_closed:
            raise type("TargetClosedError", (Exception,), {})("Target page, context or browser has been closed")


class FakeContext:
    def __init__(self, page: FakePage) -> None:
        self.pages = [page]


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self.page = page
        self.requested_account_id: int | None = None
        self.requested_headless: bool | None = None
        self.closed = False

    async def get_context(self, account_id: int, headless: bool = True) -> FakeContext:
        self.requested_account_id = account_id
        self.requested_headless = headless
        return FakeContext(self.page)

    async def close_context(self, context: FakeContext) -> None:
        self.closed = True


class FakeResetBrowserManager(FakeBrowserManager):
    async def get_context(self, account_id: int, headless: bool = True) -> FakeContext:
        raise RuntimeError("账号本地环境已重置，请重新扫码授权")


def test_browser_manager_profile_dir_uses_account_isolation() -> None:
    manager = BrowserManager()

    profile_dir = manager.get_profile_dir(42)

    assert profile_dir.name == "account_42"
    assert profile_dir.parent.name == "browser_profiles"
    assert profile_dir.exists()


def test_browser_manager_removes_stale_singleton_lock(tmp_path) -> None:
    manager = BrowserManager()
    profile_dir = tmp_path / "account_1"
    profile_dir.mkdir()
    lock_file = profile_dir / "SingletonLock"
    lock_file.write_text("stale", encoding="utf-8")

    manager._clean_profile_if_needed(profile_dir)

    assert not lock_file.exists()


def test_browser_manager_keeps_singleton_lock_when_process_is_alive(tmp_path, monkeypatch) -> None:
    manager = BrowserManager()
    profile_dir = tmp_path / "account_1"
    profile_dir.mkdir()
    lock_file = profile_dir / "SingletonLock"
    lock_file.write_text("alive", encoding="utf-8")

    monkeypatch.setattr(manager, "_has_live_browser_process", lambda _: True)

    manager._clean_profile_if_needed(profile_dir)

    assert lock_file.exists()


def test_browser_manager_blocks_profile_reset_by_default(tmp_path) -> None:
    manager = BrowserManager()
    profile_dir = tmp_path / "account_1"
    profile_dir.mkdir()
    (profile_dir / "Preferences").write_text("broken", encoding="utf-8")

    try:
        manager.settings.browser_profile_auto_reset = False
    except Exception:
        pass

    try:
        manager._nuclear_reset_profile_dir(profile_dir)
    except RuntimeError as exc:
        assert "Profile 自动重置已禁用" in str(exc)
    else:
        raise AssertionError("profile reset should be blocked by default")

    assert profile_dir.exists()
    assert (profile_dir / "Preferences").exists()
    assert (profile_dir / "PROFILE_RESET_BLOCKED.txt").exists()


def test_browser_manager_quarantines_profile_when_auto_reset_enabled(tmp_path) -> None:
    manager = BrowserManager()
    profile_dir = tmp_path / "account_1"
    profile_dir.mkdir()
    (profile_dir / "Preferences").write_text("broken", encoding="utf-8")

    try:
        manager.settings.browser_profile_auto_reset = True
    except Exception:
        pass

    manager._nuclear_reset_profile_dir(profile_dir)

    quarantined = list(tmp_path.glob("account_1.quarantine.*"))
    assert profile_dir.exists()
    assert not (profile_dir / "Preferences").exists()
    assert len(quarantined) == 1
    assert (quarantined[0] / "Preferences").exists()


def test_base_playwright_publisher_ensure_login_uses_headed_persistent_context() -> None:
    page = FakePage()
    browser_manager = FakeBrowserManager(page)
    account = type("AccountStub", (), {"id": 7, "platform": "douyin"})()
    publisher = BasePlaywrightPublisher(account, browser_manager=browser_manager)

    result = asyncio.run(
        publisher.ensure_login(
            login_url="https://creator.douyin.com/",
            success_selector=".creator-ready",
        )
    )

    assert result is True
    assert browser_manager.requested_account_id == 7
    assert browser_manager.requested_headless is False
    assert page.goto_calls == [("https://creator.douyin.com/", "domcontentloaded")]
    assert page.wait_selector_calls == [(".creator-ready", publisher.LOGIN_SUCCESS_WAIT_TIMEOUT_MS)]
    assert browser_manager.closed is True


def test_base_playwright_publisher_ensure_login_tolerates_navigation_abort() -> None:
    page = FakePage()
    page.raise_goto_aborted = True
    browser_manager = FakeBrowserManager(page)
    account = type("AccountStub", (), {"id": 17, "platform": "douyin"})()
    publisher = BasePlaywrightPublisher(account, browser_manager=browser_manager)

    result = asyncio.run(
        publisher.ensure_login(
            login_url="https://creator.douyin.com/",
            success_selector=".creator-ready",
        )
    )

    assert result is True
    assert page.wait_selector_calls == [(".creator-ready", publisher.LOGIN_SUCCESS_WAIT_TIMEOUT_MS)]
    assert browser_manager.closed is True


def test_base_playwright_publisher_ensure_login_humanizes_navigation_timeout() -> None:
    page = FakePage()
    page.raise_goto_timeout = True
    browser_manager = FakeBrowserManager(page)
    account = type("AccountStub", (), {"id": 18, "platform": "douyin"})()
    publisher = BasePlaywrightPublisher(account, browser_manager=browser_manager)

    try:
        asyncio.run(
            publisher.ensure_login(
                login_url="https://creator.douyin.com/",
                success_selector=".creator-ready",
            )
        )
    except LoginHijackError as exc:
        assert "平台登录页打开超时" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected timeout to be surfaced")

    assert browser_manager.closed is True


def test_base_playwright_publisher_ensure_login_raises_interrupted_on_target_closed() -> None:
    page = FakePage()
    page.raise_target_closed = True
    browser_manager = FakeBrowserManager(page)
    account = type("AccountStub", (), {"id": 8, "platform": "douyin"})()
    publisher = BasePlaywrightPublisher(account, browser_manager=browser_manager)

    try:
        asyncio.run(
            publisher.ensure_login(
                login_url="https://creator.douyin.com/",
                success_selector=".creator-ready",
            )
        )
    except LoginHijackInterruptedError as exc:
        assert str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected LoginHijackInterruptedError")

    assert browser_manager.closed is True


def test_base_playwright_publisher_maps_profile_reset_to_interrupted() -> None:
    page = FakePage()
    browser_manager = FakeResetBrowserManager(page)
    account = type("AccountStub", (), {"id": 9, "platform": "douyin"})()
    publisher = BasePlaywrightPublisher(account, browser_manager=browser_manager)

    try:
        asyncio.run(
            publisher.ensure_login(
                login_url="https://creator.douyin.com/",
                success_selector=".creator-ready",
            )
        )
    except LoginHijackInterruptedError as exc:
        assert str(exc) == "账号本地环境已重置，请重新扫码授权"
    else:  # pragma: no cover
        raise AssertionError("Expected LoginHijackInterruptedError")


def test_account_login_hijack_updates_account_status(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-login"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-hijack-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    async def fake_ensure_login(self, login_url: str, success_selector: str) -> bool:
        assert "douyin" in login_url
        assert success_selector
        return True

    monkeypatch.setattr(accounts_route_module.BasePlaywrightPublisher, "ensure_login", fake_ensure_login)

    response = client.post(
        f"/api/accounts/{account['id']}/login_hijack",
        json={"platform": "douyin"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["account_id"] == account["id"]
    assert payload["platform"] == "douyin"

    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "connected"
    assert refreshed_account["last_synced_at"] is not None


def test_force_refresh_marks_connected_account_check_timeout_on_probe_timeout(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-refresh-timeout"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-refresh-timeout-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "connected",
        },
    ).json()

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        return AuthProbeResult.check_timeout("headless selector timeout")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(f"/api/accounts/{account['id']}/refresh_status")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["auth_status"] == "check_timeout"
    assert payload["probe_status"] == "check_timeout"
    assert "不再显示绿灯" in payload["message"]
    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "check_timeout"


def test_force_refresh_marks_pending_account_check_timeout(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-refresh-pending-timeout"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-refresh-pending-timeout-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "pending",
        },
    ).json()

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        return AuthProbeResult.check_timeout("headless selector timeout")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(f"/api/accounts/{account['id']}/refresh_status")

    assert response.status_code == 200, response.text
    assert response.json()["auth_status"] == "check_timeout"
    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "check_timeout"


def test_force_refresh_marks_account_connected_on_real_probe_success(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-refresh-connected"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-refresh-connected-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "login_failed",
        },
    ).json()

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        return AuthProbeResult.connected("creator shell visible")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(f"/api/accounts/{account['id']}/refresh_status")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["auth_status"] == "connected"
    assert payload["probe_status"] == "connected"
    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "connected"


def test_force_refresh_connected_probe_clears_login_cooldown(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-refresh-clear-cooldown"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-refresh-clear-cooldown-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "connected",
            "persona_config": {
                "cooldown_until": "2099-01-01T00:00:00+00:00",
                "cooldown_reason": "old login state is invalid",
            },
        },
    ).json()

    before = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert before["effective_auth_status"] == "cooldown"

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        return AuthProbeResult.connected("creator shell visible")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(f"/api/accounts/{account['id']}/refresh_status")

    assert response.status_code == 200, response.text
    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "connected"
    assert refreshed_account["effective_auth_status"] == "connected"
    assert "cooldown_until" not in refreshed_account["persona_config"]
    assert "cooldown_reason" not in refreshed_account["persona_config"]


def test_social_account_read_exposes_publish_failure_state(client) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-failure-state",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "connected",
            "persona_config": {
                "publish_failure_count": 3,
                "last_publish_failure_reason": "连续发布失败，账号已自动暂停",
            },
        },
    ).json()

    response = client.get(f"/api/v1/social-accounts/{account['id']}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["publish_failure_count"] == 3
    assert payload["last_publish_failure_reason"] == "连续发布失败，账号已自动暂停"


def test_batch_refresh_account_status_summarizes_results(client, monkeypatch) -> None:
    connected_account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-batch-connected",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "login_failed",
        },
    ).json()
    failed_account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-batch-failed",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "connected",
        },
    ).json()

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        uid = getattr(self.account_data, "account_uid", "")
        if uid == "douyin-batch-connected":
            return AuthProbeResult.connected("creator shell visible")
        return AuthProbeResult.login_failed("login page visible")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(
        "/api/accounts/refresh_status_batch",
        json={"account_ids": [connected_account["id"], failed_account["id"]]},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["checked_count"] == 2
    assert payload["connected_count"] == 1
    assert payload["login_failed_count"] == 1
    assert payload["check_timeout_count"] == 0
    assert {item["account_id"]: item["auth_status"] for item in payload["items"]} == {
        connected_account["id"]: "connected",
        failed_account["id"]: "login_failed",
    }


def test_batch_refresh_account_status_skips_probe_crashes(client, monkeypatch) -> None:
    broken_account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "douyin-batch-probe-crash",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "auth_status": "pending",
        },
    ).json()

    async def fake_probe_auth_state(self) -> AuthProbeResult:
        raise AssertionError("publish surface selector missing")

    monkeypatch.setattr(account_status_checker.DouyinPlaywrightPublisher, "probe_auth_state", fake_probe_auth_state)

    response = client.post(
        "/api/accounts/refresh_status_batch",
        json={"account_ids": [broken_account["id"]]},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["checked_count"] == 1
    assert payload["connected_count"] == 0
    assert payload["login_failed_count"] == 0
    assert payload["check_timeout_count"] == 1
    assert payload["items"][0]["account_id"] == broken_account["id"]
    assert payload["items"][0]["auth_status"] == "check_timeout"
    assert payload["items"][0]["probe_status"] == "check_timeout"


def test_account_login_hijack_returns_human_message_when_interrupted(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-interrupted"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-hijack-002",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    async def fake_ensure_login(self, login_url: str, success_selector: str) -> bool:
        raise LoginHijackInterruptedError("login interrupted by user")

    monkeypatch.setattr(accounts_route_module.BasePlaywrightPublisher, "ensure_login", fake_ensure_login)

    response = client.post(
        f"/api/accounts/{account['id']}/login_hijack",
        json={"platform": "douyin"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "login interrupted by user"


def test_account_login_hijack_rejects_platform_mismatch(client) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-platform-mismatch"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "wechat_channels_web",
            "account_uid": "channels-hijack-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    response = client.post(
        f"/api/accounts/{account['id']}/login_hijack",
        json={"platform": "douyin"},
    )

    assert response.status_code == 400
    assert "Account platform mismatch" in response.json()["detail"]


def test_start_account_warmup_marks_accounts_and_schedules_background_job(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-warmup"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-warmup-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    captured: dict[str, object] = {}

    def fake_start_sync(account_ids: list[int], config) -> None:
        captured["account_ids"] = account_ids
        captured["config"] = config

    monkeypatch.setattr(accounts_route_module.warmup_engine, "start_sync", fake_start_sync)

    response = client.post(
        "/api/accounts/warmup/start",
        json={
            "account_ids": [account["id"]],
            "video_count": 45,
            "max_concurrent": 3,
            "watch_seconds_min": 12,
            "watch_seconds_max": 36,
            "auto_append_zone": True,
            "search_keywords": ["婚庆布置", "南京探店"],
            "like_rate": 20,
            "comment_rate": 5,
            "follow_rate": 1,
            "comment_corpus": ["学习了", "同城支持一下"],
        },
    )

    assert response.status_code == 200
    assert response.json()["started_account_ids"] == [account["id"]]
    assert captured["account_ids"] == [account["id"]]
    assert captured["config"].video_count == 45
    assert captured["config"].max_concurrent == 3
    assert captured["config"].watch_seconds_min == 12
    assert captured["config"].watch_seconds_max == 36
    assert captured["config"].auto_append_zone is True
    refreshed_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert refreshed_account["auth_status"] == "warming_up"


def test_start_account_warmup_v1_alias_accepts_advanced_plan(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-warmup-v1"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-warmup-v1-001",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
        },
    ).json()

    captured: dict[str, object] = {}

    def fake_start_sync(account_ids: list[int], config) -> None:
        captured["account_ids"] = account_ids
        captured["config"] = config

    monkeypatch.setattr(accounts_route_module.warmup_engine, "start_sync", fake_start_sync)

    response = client.post(
        "/api/v1/warmup/start",
        json={
            "account_ids": [account["id"]],
            "video_count": 20,
            "max_concurrent": 2,
            "watch_seconds_min": 10,
            "watch_seconds_max": 60,
            "auto_append_zone": True,
            "search_keywords": ["本地城市探店"],
            "like_rate": 30,
            "comment_rate": 5,
            "follow_rate": 1,
            "comment_corpus": ["同城支持一下"],
        },
    )

    assert response.status_code == 200
    assert captured["account_ids"] == [account["id"]]
    assert captured["config"].max_concurrent == 2
    assert captured["config"].auto_append_zone is True
    assert captured["config"].search_keywords == ["本地城市探店"]


def test_start_account_warmup_clamps_oversized_concurrency(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-warmup-clamp"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-warmup-clamp-001",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
        },
    ).json()

    captured: dict[str, object] = {}

    def fake_start_sync(account_ids: list[int], config) -> None:
        captured["account_ids"] = account_ids
        captured["config"] = config

    monkeypatch.setattr(accounts_route_module.warmup_engine, "start_sync", fake_start_sync)

    response = client.post(
        "/api/v1/warmup/start",
        json={
            "account_ids": [account["id"]],
            "video_count": 20,
            "max_concurrent": 999,
            "watch_seconds_min": 10,
            "watch_seconds_max": 60,
            "auto_append_zone": True,
            "search_keywords": [],
            "like_rate": 30,
            "comment_rate": 5,
            "follow_rate": 1,
            "comment_corpus": [],
        },
    )

    assert response.status_code == 200
    assert captured["config"].max_concurrent == 3


def test_start_account_warmup_rejects_risk_account(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-warmup-risk"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-warmup-risk-001",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "persona_config": {"account_level": "risk_account"},
        },
    ).json()

    def fake_start_sync(account_ids: list[int], config) -> None:
        raise AssertionError("risk account should not be scheduled for warmup")

    monkeypatch.setattr(accounts_route_module.warmup_engine, "start_sync", fake_start_sync)

    response = client.post(
        "/api/v1/warmup/start",
        json={
            "account_ids": [account["id"]],
            "video_count": 20,
            "max_concurrent": 3,
            "watch_seconds_min": 10,
            "watch_seconds_max": 60,
            "auto_append_zone": True,
            "search_keywords": [],
            "like_rate": 30,
            "comment_rate": 5,
            "follow_rate": 1,
            "comment_corpus": [],
        },
    )

    assert response.status_code == 400
    assert "risk_account" in response.json()["detail"]


def test_get_account_warmup_status_returns_running_accounts(client) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-warmup-status"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-warmup-status-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    client.patch(f"/api/v1/social-accounts/{account['id']}", json={"auth_status": "warming_up"})

    response = client.get("/api/accounts/warmup/status")

    assert response.status_code == 200
    payload = response.json()
    assert account["id"] in payload["running_account_ids"]
    assert payload["running_count"] >= 1
    matching = [item for item in payload["items"] if item["account_id"] == account["id"]]
    assert matching
    assert matching[0]["is_warming"] is True


def test_social_account_create_allows_xiaohongshu_account(client) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-xhs-block"}).json()

    response = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "xiaohongshu",
            "account_uid": "xhs-block-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["platform"] == "xiaohongshu"
    assert payload["account_uid"] == "xhs-block-001"


def test_account_login_hijack_supports_xiaohongshu_platform(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-xhs-login"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "xiaohongshu",
            "account_uid": "xhs-login-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    async def fake_ensure_login(self) -> bool:
        assert self.account_data is not None
        assert self.account_data.platform == "xiaohongshu"
        return True

    monkeypatch.setattr(accounts_route_module.XiaohongshuLoginPublisher, "ensure_login", fake_ensure_login)

    response = client.post(
        f"/api/accounts/{account['id']}/login_hijack",
        json={"platform": "xiaohongshu"},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["account_id"] == account["id"]
    assert payload["platform"] == "xiaohongshu"


def test_start_account_warmup_rejects_non_douyin_platform(client, monkeypatch) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-channels-warmup"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "wechat_channels_web",
            "account_uid": "channels-warmup-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    def fake_start_sync(account_ids: list[int], config) -> None:
        raise AssertionError("warmup job should not be scheduled for unsupported platforms")

    monkeypatch.setattr(accounts_route_module.warmup_engine, "start_sync", fake_start_sync)

    response = client.post(
        "/api/accounts/warmup/start",
        json={
            "account_ids": [account["id"]],
            "video_count": 10,
            "max_concurrent": 1,
            "watch_seconds_min": 10,
            "watch_seconds_max": 30,
            "auto_append_zone": True,
            "search_keywords": [],
            "like_rate": 10,
            "comment_rate": 0,
            "follow_rate": 0,
            "comment_corpus": [],
        },
    )

    assert response.status_code == 400
    assert "Warmup is unsupported" in response.json()["detail"]


def test_launch_account_environment_rejects_risk_account(client) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-launch-risk"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-launch-risk-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
            "persona_config": {"account_level": "risk_account"},
        },
    ).json()

    response = client.post(f"/api/accounts/{account['id']}/launch_environment")

    assert response.status_code == 409
    assert "risk_account" in response.json()["detail"]

