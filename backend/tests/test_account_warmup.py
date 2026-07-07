from __future__ import annotations

import asyncio

from app.services.account_warmup import AccountWarmupEngine, WarmupConfig
from app.services.account_warmup import WarmupRiskControlError


class FakeTimeoutError(Exception):
    pass


class FakeLikeButton:
    def __init__(self, *, should_timeout: bool) -> None:
        self.should_timeout = should_timeout
        self.clicked = False
        self.wait_calls: list[tuple[str, int]] = []

    async def wait_for(self, state: str, timeout: int) -> None:
        self.wait_calls.append((state, timeout))
        if self.should_timeout:
            raise FakeTimeoutError("slow dom")

    async def click(self, timeout: int | None = None) -> None:
        self.clicked = True


class FakeLocator:
    def __init__(self, button: FakeLikeButton) -> None:
        self.first = button


class FakeMouse:
    def __init__(self) -> None:
        self.wheel_calls: list[tuple[int, int]] = []

    async def wheel(self, x: int, y: int) -> None:
        self.wheel_calls.append((x, y))


class FakeKeyboard:
    def __init__(self) -> None:
        self.press_calls: list[str] = []

    async def press(self, key: str) -> None:
        self.press_calls.append(key)


class FakePage:
    def __init__(self, button: FakeLikeButton) -> None:
        self.button = button
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.locator_calls: list[str] = []

    def locator(self, selector: str) -> FakeLocator:
        self.locator_calls.append(selector)
        return FakeLocator(self.button)

def test_try_like_current_video_returns_false_on_timeout_without_crashing() -> None:
    engine = AccountWarmupEngine(account_cooldown_range=(0, 0))
    button = FakeLikeButton(should_timeout=True)
    page = FakePage(button)

    original_timeout_error = engine._try_like_current_video.__globals__["PlaywrightTimeoutError"]
    engine._try_like_current_video.__globals__["PlaywrightTimeoutError"] = FakeTimeoutError
    try:
        result = asyncio.run(engine._try_like_current_video(page, account_id=1))
    finally:
        engine._try_like_current_video.__globals__["PlaywrightTimeoutError"] = original_timeout_error

    assert result is False
    assert button.clicked is False
    assert len(button.wait_calls) == len(AccountWarmupEngine.LIKE_BUTTON_SELECTORS)
    assert button.wait_calls[0] == ("visible", 900)


def test_run_warmup_loop_continues_after_like_timeout() -> None:
    class DeterministicRandom:
        def uniform(self, start: float, end: float) -> float:
            return start

        def randint(self, start: int, end: int) -> int:
            return start

    engine = AccountWarmupEngine(rng=DeterministicRandom())
    button = FakeLikeButton(should_timeout=True)
    page = FakePage(button)
    sleep_calls: list[int] = []

    original_timeout_error = engine._try_like_current_video.__globals__["PlaywrightTimeoutError"]
    engine._try_like_current_video.__globals__["PlaywrightTimeoutError"] = FakeTimeoutError
    try:
        async def fake_sleep_ms(milliseconds: int) -> None:
            sleep_calls.append(milliseconds)

        engine._sleep_ms = fake_sleep_ms  # type: ignore[method-assign]
        asyncio.run(
            engine._run_warmup_loop(
                page,
                WarmupConfig(
                    video_count=1,
                    max_concurrent=1,
                    watch_seconds_min=10,
                    watch_seconds_max=60,
                    auto_append_zone=True,
                    search_keywords=[],
                    like_rate=100,
                    comment_rate=0,
                    follow_rate=0,
                    comment_corpus=[],
                ),
                account_id=1,
            )
        )
    finally:
        engine._try_like_current_video.__globals__["PlaywrightTimeoutError"] = original_timeout_error

    assert sleep_calls == [10000, 1500, 1500, 500, 600]
    assert page.mouse.wheel_calls == [(0, 720)]
    assert button.clicked is False
    assert page.keyboard.press_calls == ["ArrowDown"]


def test_build_search_terms_auto_appends_city_and_area() -> None:
    engine = AccountWarmupEngine()
    account = type(
        "AccountStub",
        (),
        {"target_city": "本地城市", "area_keyword": "铜山区"},
    )()

    terms = engine._build_search_terms(
        account,
        WarmupConfig(
            video_count=20,
            max_concurrent=2,
            watch_seconds_min=10,
            watch_seconds_max=60,
            auto_append_zone=True,
            search_keywords=["本地产品", "探店"],
            like_rate=30,
            comment_rate=5,
            follow_rate=1,
            comment_corpus=[],
        ),
    )

    assert terms == ["本地城市铜山区本地产品", "本地城市铜山区探店"]


def test_run_batch_respects_configured_concurrency() -> None:
    class DeterministicRandom:
        def uniform(self, start: float, end: float) -> float:
            return 0.0

        def randint(self, start: int, end: int) -> int:
            return start

    class TrackingEngine(AccountWarmupEngine):
        def __init__(self) -> None:
            super().__init__(rng=DeterministicRandom(), account_cooldown_range=(0, 0))
            self.active = 0
            self.max_seen = 0

        async def run_for_account(self, account_id: int, config: WarmupConfig) -> None:  # type: ignore[override]
            self.active += 1
            self.max_seen = max(self.max_seen, self.active)
            await asyncio.sleep(0.02)
            self.active -= 1

    engine = TrackingEngine()

    asyncio.run(
        engine.run_batch(
            [1, 2, 3, 4],
            WarmupConfig(
                video_count=1,
                max_concurrent=2,
                watch_seconds_min=10,
                watch_seconds_max=60,
                auto_append_zone=True,
                search_keywords=[],
                like_rate=0,
                comment_rate=0,
                follow_rate=0,
                comment_corpus=[],
            ),
        )
    )

    assert engine.max_seen == 2


def test_search_surface_skips_when_no_video_list_without_clicking(monkeypatch) -> None:
    engine = AccountWarmupEngine()
    calls: list[tuple[str, ...]] = []
    open_called = False

    async def fake_has_any_selector(page, selectors: tuple[str, ...], *, timeout_ms: int) -> bool:
        calls.append(selectors)
        return False

    async def fake_switch_to_video_tab(page, *, account_id: int) -> bool:
        return False

    async def fake_open_first_video(page, *, account_id: int) -> bool:
        nonlocal open_called
        open_called = True
        return True

    async def fake_guard(page, *, account_id: int, node: str) -> None:
        return None

    monkeypatch.setattr(engine, "_has_any_selector", fake_has_any_selector)
    monkeypatch.setattr(engine, "_try_switch_to_video_tab", fake_switch_to_video_tab)
    monkeypatch.setattr(engine, "_try_open_first_video", fake_open_first_video)
    monkeypatch.setattr(engine, "_guard_against_risk_control", fake_guard)

    result = asyncio.run(engine._resolve_search_result_surface(object(), keyword="本地城市", account_id=7))

    assert result is False
    assert open_called is False
    assert AccountWarmupEngine.SEARCH_EMPTY_SELECTORS in calls
    assert AccountWarmupEngine.SEARCH_VIDEO_LIST_SELECTORS in calls


def test_search_surface_opens_first_video_only_after_video_list(monkeypatch) -> None:
    engine = AccountWarmupEngine()
    opened: list[int] = []

    async def fake_has_any_selector(page, selectors: tuple[str, ...], *, timeout_ms: int) -> bool:
        return selectors == AccountWarmupEngine.SEARCH_VIDEO_LIST_SELECTORS

    async def fake_switch_to_video_tab(page, *, account_id: int) -> bool:
        return True

    async def fake_open_first_video(page, *, account_id: int) -> bool:
        opened.append(account_id)
        return True

    async def fake_guard(page, *, account_id: int, node: str) -> None:
        return None

    monkeypatch.setattr(engine, "_has_any_selector", fake_has_any_selector)
    monkeypatch.setattr(engine, "_try_switch_to_video_tab", fake_switch_to_video_tab)
    monkeypatch.setattr(engine, "_try_open_first_video", fake_open_first_video)
    monkeypatch.setattr(engine, "_guard_against_risk_control", fake_guard)

    result = asyncio.run(engine._resolve_search_result_surface(object(), keyword="本地城市", account_id=8))

    assert result is True
    assert opened == [8]


def test_risk_control_guard_raises_when_captcha_marker_is_visible(monkeypatch) -> None:
    engine = AccountWarmupEngine()

    async def fake_has_any_selector(page, selectors: tuple[str, ...], *, timeout_ms: int) -> bool:
        assert selectors == AccountWarmupEngine.RISK_CONTROL_SELECTORS
        return True

    monkeypatch.setattr(engine, "_has_any_selector", fake_has_any_selector)

    try:
        asyncio.run(engine._guard_against_risk_control(object(), account_id=9, node="after_search"))
    except WarmupRiskControlError as exc:
        assert "after_search" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("Expected WarmupRiskControlError")


def test_run_batch_isolates_single_account_crash() -> None:
    class FaultIsolatedEngine(AccountWarmupEngine):
        def __init__(self) -> None:
            super().__init__(account_cooldown_range=(0, 0))
            self.completed_accounts: list[int] = []

        async def run_for_account(self, account_id: int, config: WarmupConfig) -> bool:  # type: ignore[override]
            if account_id == 2:
                raise RuntimeError("browser stuck")
            self.completed_accounts.append(account_id)
            await asyncio.sleep(0)
            return True

    engine = FaultIsolatedEngine()

    asyncio.run(
        engine.run_batch(
            [1, 2, 3],
            WarmupConfig(
                video_count=1,
                max_concurrent=2,
                watch_seconds_min=10,
                watch_seconds_max=60,
                auto_append_zone=True,
                search_keywords=["本地城市"],
                like_rate=0,
                comment_rate=0,
                follow_rate=0,
                comment_corpus=[],
            ),
        )
    )

    assert engine.completed_accounts == [1, 3]

