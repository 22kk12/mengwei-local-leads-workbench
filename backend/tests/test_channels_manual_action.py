from __future__ import annotations

import asyncio
from pathlib import Path

from app.models import LOCAL_TASK_STATUS_FAILED, LOCAL_TASK_STATUS_PUBLISHED, LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION, LocalTask
import app.publisher.channels_web_publisher as channels_module
from app.publisher.channels_web_publisher import WeChatChannelsWebPublisher
from app.runtime_control import ServiceRuntimeController
from app.services.manual_action_hub import (
    ManualActionFinalizeError,
    ManualActionSessionTimeoutError,
    manual_action_hub,
)
from app.tests_support import build_sqlite_session_factory, seed_channels_task


class FakeExpectationLocator:
    def __init__(self, name: str, *, visible: bool = True, text_items: list[str] | None = None) -> None:
        self.name = name
        self.visible = visible
        self.first = self
        self.text_items = text_items or []
        self.fill_calls: list[str] = []
        self.click_count = 0
        self.input_files: list[str] = []
        self.current_value = ""

    def filter(self, **_: object) -> "FakeExpectationLocator":
        return self

    async def click(self) -> None:
        self.click_count += 1

    async def fill(self, value: str) -> None:
        self.fill_calls.append(value)
        self.current_value = value

    async def set_input_files(self, value: str) -> None:
        self.input_files.append(value)

    async def all_inner_texts(self) -> list[str]:
        return list(self.text_items)

    async def inner_text(self) -> str:
        return "\n".join(self.text_items) if self.text_items else self.name


class FakeExpectation:
    def __init__(self, locator: FakeExpectationLocator) -> None:
        self.locator = locator

    async def to_be_visible(self, timeout: int | None = None) -> None:
        if not self.locator.visible:
            raise channels_module.PlaywrightTimeoutError("locator not visible")

    async def to_have_value(self, value: str, timeout: int | None = None) -> None:
        if self.locator.current_value != value:
            raise AssertionError(f"expected {value!r}, got {self.locator.current_value!r}")


class FakePage:
    def __init__(self, *, url_changes_on_resume: bool, success_visible: bool, confirmation_visible: bool = False) -> None:
        self.url = "https://channels.weixin.qq.com/platform/post/create"
        self.url_changes_on_resume = url_changes_on_resume
        self.success_visible = success_visible
        self.confirmation_visible = confirmation_visible
        self.location_suggestion_texts: list[str] = []
        self.context = FakePageContext(self)
        self._locators: dict[str, FakeExpectationLocator] = {}
        self.mouse = FakeMouse(self)
        self.scroll_calls = 0

    async def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
        self.url = url

    async def bring_to_front(self) -> None:
        return None

    async def new_page(self) -> "FakePage":
        return self

    async def wait_for_load_state(self, state: str) -> None:
        return None

    async def evaluate(self, expression: str):
        if "scrollTo" in expression:
            self.scroll_calls += 1

    async def wait_for_timeout(self, timeout_ms: int) -> None:
        return None

    async def wait_for_url(self, pattern: str, timeout: int) -> None:
        if not self.url_changes_on_resume:
            raise ManualActionFinalizeError("url did not change")
        self.url = "https://channels.weixin.qq.com/platform/post/list"

    def locator(self, selector: str) -> FakeExpectationLocator:
        visible = True
        if selector == "canvas":
            visible = False
        if "Nanjing IFC" in selector and not self.success_visible:
            visible = False
        if selector == "[role='listbox'] [role='option']":
            return self._locators.setdefault(
                selector,
                FakeExpectationLocator(selector, visible=bool(self.location_suggestion_texts), text_items=self.location_suggestion_texts),
            )
        return self._locators.setdefault(selector, FakeExpectationLocator(selector, visible=visible))

    def get_by_placeholder(self, value: str) -> FakeExpectationLocator:
        return self._locators.setdefault(f"placeholder:{value}", FakeExpectationLocator(value))

    def get_by_text(self, value: str) -> FakeExpectationLocator:
        visible = value not in {"扫码登录", "微信扫码登录"}
        if value in channels_module.CHANNELS_SUCCESS_TEXTS:
            visible = self.success_visible
        if value in channels_module.CHANNELS_CONFIRM_BUTTON_TEXTS:
            visible = self.confirmation_visible and value == channels_module.CHANNELS_CONFIRM_BUTTON_TEXTS[0]
        return self._locators.setdefault(f"text:{value}", FakeExpectationLocator(value, visible=visible))

    def get_by_role(self, role: str, name: str | None = None) -> FakeExpectationLocator:
        visible = True
        if role == "option" and name is not None and not self.success_visible:
            visible = False
        return self._locators.setdefault(f"role:{role}:{name}", FakeExpectationLocator(name or role, visible=visible))


class FakeMouse:
    def __init__(self, page: FakePage) -> None:
        self.page = page

    async def wheel(self, delta_x: int, delta_y: int) -> None:
        self.page.scroll_calls += 1


class FakePageContext:
    def __init__(self, page: FakePage) -> None:
        self._page = page

    async def wait_for_event(self, event_name: str, timeout: int) -> FakePage:
        raise asyncio.TimeoutError()


class FakeBrowserContext:
    def __init__(self, page: FakePage) -> None:
        self.pages = [page]

    async def new_page(self) -> FakePage:
        return self.pages[0]


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self.page = page
        self.closed = False

    async def get_context(self, account_id: int, headless: bool = True) -> FakeBrowserContext:
        return FakeBrowserContext(self.page)

    async def close_context(self, context: FakeBrowserContext) -> None:
        self.closed = True


async def _run_registered_finalize(task_id: int) -> None:
    resumed = await manual_action_hub.resume(task_id)
    assert resumed is True
    while manual_action_hub.has_task(task_id):
        await asyncio.sleep(0)


def test_manual_action_hub_finalize_error_marks_task_failed(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-manual-failed.db")
    task_id = seed_channels_task(session_factory, status=LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION)

    async def exercise() -> None:
        await manual_action_hub.reset()

        async def finalize() -> None:
            raise ManualActionFinalizeError("publish not confirmed")

        async def on_finalize_error(exc: Exception) -> None:
            with session_factory() as db:
                task = db.get(LocalTask, task_id)
                assert task is not None
                task.status = LOCAL_TASK_STATUS_FAILED
                task.failure_reason = str(exc)
                db.commit()

        await manual_action_hub.register(
            task_id=task_id,
            account_id=1,
            finalize=finalize,
            on_finalize_error=on_finalize_error,
        )
        await _run_registered_finalize(task_id)

    try:
        asyncio.run(exercise())
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert task.failure_reason == "publish not confirmed"
    finally:
        asyncio.run(manual_action_hub.reset())
        engine.dispose()


def test_manual_action_hub_times_out_and_clears_session(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-manual-timeout.db")
    task_id = seed_channels_task(session_factory, status=LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION)
    observed_errors: list[str] = []
    finalize_called = False

    async def exercise() -> None:
        await manual_action_hub.reset()

        async def finalize() -> None:
            nonlocal finalize_called
            finalize_called = True

        async def on_finalize_error(exc: Exception) -> None:
            observed_errors.append(type(exc).__name__)
            with session_factory() as db:
                task = db.get(LocalTask, task_id)
                assert task is not None
                task.status = LOCAL_TASK_STATUS_FAILED
                task.failure_reason = str(exc)
                db.commit()

        await manual_action_hub.register(
            task_id=task_id,
            account_id=1,
            finalize=finalize,
            on_finalize_error=on_finalize_error,
            resume_timeout_seconds=0.1,
        )
        deadline = asyncio.get_running_loop().time() + 2.0
        while manual_action_hub.has_task(task_id):
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("manual action session did not time out")
            await asyncio.sleep(0.01)

    try:
        asyncio.run(exercise())
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "timed out" in (task.failure_reason or "").lower()
        assert finalize_called is False
        assert observed_errors == [ManualActionSessionTimeoutError.__name__]
    finally:
        asyncio.run(manual_action_hub.reset())
        engine.dispose()


def test_runtime_controller_sweeps_waiting_manual_tasks_on_startup(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-sweeper.db")
    task_id = seed_channels_task(session_factory, status=LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION)
    controller = ServiceRuntimeController(
        scheduler_factory=lambda: _build_fake_service(),
        monitor_factory=lambda: _build_fake_service(),
        session_factory=session_factory,
    )

    try:
        asyncio.run(controller.apply_startup())
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert task.failure_reason == "Process terminated during manual action session"
    finally:
        asyncio.run(controller.shutdown())
        engine.dispose()


def test_channels_resume_marks_task_published_only_after_real_verification(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-verified.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=True, success_visible=True)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
        await _run_registered_finalize(task_id)

    try:
        asyncio.run(exercise())
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
            assert task.published_at is not None
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_resume_marks_task_failed_when_publish_cannot_be_verified(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-unverified.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=False, success_visible=False)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
        await _run_registered_finalize(task_id)

    try:
        asyncio.run(exercise())
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "Manual publish could not be verified" in (task.failure_reason or "")
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_auto_click_publish_marks_published_when_verified(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-auto-verified.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
        edit_settings={"auto_click_publish": True},
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=True, success_visible=True)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_PUBLISHED
        assert not manual_action_hub.has_task(task_id)
        assert (
            page.locator("button:has-text('发表')").click_count
            + page.get_by_role("button", name="发表").click_count
            + page.get_by_text("发表").click_count
            >= 1
        )
        assert page.get_by_placeholder("概括视频主要内容，字数建议6-16个字符").fill_calls

    try:
        asyncio.run(exercise())
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_auto_click_publish_falls_back_to_manual_when_not_verified(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-auto-fallback.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
        edit_settings={"auto_click_publish": True},
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=False, success_visible=False)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
        assert manual_action_hub.has_task(task_id)
        assert (
            page.locator("button:has-text('发表')").click_count
            + page.get_by_role("button", name="发表").click_count
            + page.get_by_text("发表").click_count
            >= 1
        )

    try:
        asyncio.run(exercise())
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_auto_click_publish_clicks_secondary_confirmation(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-auto-confirm.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
        edit_settings={"auto_click_publish": True},
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=True, success_visible=True, confirmation_visible=True)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_PUBLISHED
        assert page.get_by_text(channels_module.CHANNELS_CONFIRM_BUTTON_TEXTS[0]).click_count == 1

    try:
        asyncio.run(exercise())
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_auto_click_publish_continues_when_poi_is_unavailable(workspace_tmp_path: Path) -> None:
    engine, session_factory = build_sqlite_session_factory(workspace_tmp_path / "channels-auto-no-poi.db")
    task_id, account_id, video_path = seed_channels_task(
        session_factory,
        status="pending",
        create_video_file=True,
        base_dir=workspace_tmp_path,
        edit_settings={"auto_click_publish": True},
    )

    original_expect = channels_module.expect

    async def exercise() -> None:
        await manual_action_hub.reset()
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=True, success_visible=True)
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": account_id})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=500,
            upload_timeout_ms=500,
            manual_publish_verify_timeout_ms=500,
            session_factory=session_factory,
        )
        async def fake_inject_poi(page_arg, poi_name) -> None:
            return None

        publisher._inject_poi = fake_inject_poi
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            task.target_poi_name = "异地不可选 POI"
            task.target_poi_id = "异地不可选 POI"
            result = await publisher.publish(task)
            assert result["status"] == LOCAL_TASK_STATUS_PUBLISHED
            assert result["target_poi_name"] is None
        assert not manual_action_hub.has_task(task_id)
        publish_label = channels_module.CHANNELS_PUBLISH_BUTTON_TEXTS[0]
        assert (
            page.locator(f"button:has-text('{publish_label}')").click_count
            + page.get_by_role("button", name=publish_label).click_count
            + page.get_by_text(publish_label).click_count
            >= 1
        )

    try:
        asyncio.run(exercise())
    finally:
        channels_module.expect = original_expect
        asyncio.run(manual_action_hub.reset())
        engine.dispose()
        if video_path.exists():
            video_path.unlink()


def test_channels_location_injection_selects_clean_parent_poi(monkeypatch) -> None:
    original_expect = channels_module.expect

    async def exercise() -> None:
        channels_module.expect = lambda locator: FakeExpectation(locator)
        page = FakePage(url_changes_on_resume=True, success_visible=True)
        page.location_suggestion_texts = ["云龙万达2期", "云龙万达广场", "云龙万达地下停车场"]
        publisher = WeChatChannelsWebPublisher(
            account_data=type("AccountStub", (), {"id": 71})(),
            browser_manager=FakeBrowserManager(page),
            action_timeout_ms=300,
            upload_timeout_ms=300,
            manual_publish_verify_timeout_ms=300,
        )

        selected = await publisher._inject_poi(page, "云龙万达2期")

        assert page.scroll_calls >= 1
        assert selected == "云龙万达广场"
        assert page.get_by_role("option", name="云龙万达广场").click_count == 1
        assert page.get_by_role("option", name="云龙万达2期").click_count == 0

    try:
        asyncio.run(exercise())
    finally:
        channels_module.expect = original_expect


class _FakeManagedService:
    def __init__(self) -> None:
        self._stop_event = asyncio.Event()

    async def start_loop(self) -> None:
        await self._stop_event.wait()

    def request_stop(self) -> None:
        self._stop_event.set()


def _build_fake_service() -> _FakeManagedService:
    return _FakeManagedService()
