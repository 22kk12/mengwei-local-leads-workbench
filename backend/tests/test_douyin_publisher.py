from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.publisher.douyin import (
    ADD_LOCATION_BUTTON_SELECTOR,
    DOUYIN_CREATOR_URL,
    DOUYIN_UPLOAD_URL,
    EDITOR_SELECTOR,
    LOCATION_FIRST_RESULT_SELECTOR,
    LOCATION_INPUT_SELECTOR,
    LOGIN_SUCCESS_SELECTOR,
    PLAYWRIGHT_TIMEOUT_ERROR,
    PRIVATE_VISIBILITY_OPTION_SELECTORS,
    PUBLISH_BUTTON_SELECTOR,
    PUBLISH_SUCCESS_SELECTOR,
    LOGIN_SUCCESS_SELECTORS,
    UPLOAD_INPUT_SELECTOR,
    VISIBILITY_TRIGGER_SELECTORS,
    AuthError,
    DouyinPlaywrightPublisher,
    POIMountError,
    PLAYWRIGHT_ERROR,
)
from app.publisher.playwright_base import BasePlaywrightPublisher


class FakePage:
    def __init__(self) -> None:
        self.goto_calls: list[tuple[str, str]] = []
        self.wait_selector_calls: list[tuple[str, int]] = []
        self.set_input_files_calls: list[tuple[str, str]] = []
        self.screenshot_calls: list[tuple[str, bool]] = []
        self.click_calls: list[str] = []
        self.raise_timeout_on_wait = False
        self.raise_goto_aborted = False
        self.raise_timeout_for_location = False
        self.raise_timeout_for_publish_success = False
        self.keyboard = FakeKeyboard()
        self.url = "https://creator.douyin.com/creator-micro/content/upload"

    async def goto(self, url: str, wait_until: str, timeout: int | None = None) -> None:
        self.goto_calls.append((url, wait_until))
        if self.raise_goto_aborted:
            raise PLAYWRIGHT_ERROR("Page.goto: net::ERR_ABORTED at https://creator.douyin.com/")

    async def wait_for_selector(self, selector: str, timeout: int) -> None:
        self.wait_selector_calls.append((selector, timeout))
        if self.raise_timeout_on_wait:
            raise PLAYWRIGHT_TIMEOUT_ERROR("selector timeout")
        if self.raise_timeout_for_location and LOCATION_FIRST_RESULT_SELECTOR in selector:
            raise PLAYWRIGHT_TIMEOUT_ERROR("selector timeout")
        if self.raise_timeout_for_publish_success and PUBLISH_SUCCESS_SELECTOR in selector:
            raise PLAYWRIGHT_TIMEOUT_ERROR("selector timeout")

    async def set_input_files(self, selector: str, file_path: str) -> None:
        self.set_input_files_calls.append((selector, file_path))

    async def screenshot(self, path: str, full_page: bool) -> None:
        self.screenshot_calls.append((path, full_page))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"debug-shot")

    async def click(self, selector: str, timeout: int | None = None) -> None:
        self.click_calls.append(selector)

    async def title(self) -> str:
        return "抖音创作者中心"


class FakeLocationLocator:
    def __init__(self, selector: str, page: "FakePageWithLocationResults", *, selected_text: str | None = None) -> None:
        self.selector = selector
        self.page = page
        self.selected_text = selected_text
        self.first = self

    async def all_inner_texts(self) -> list[str]:
        return list(self.page.location_results)

    def filter(self, **kwargs: object) -> "FakeLocationLocator":
        return FakeLocationLocator(self.selector, self.page, selected_text=str(kwargs.get("has_text") or ""))

    async def click(self, timeout: int | None = None) -> None:
        self.page.location_locator_clicks.append(self.selected_text or self.selector)


class FakeCountLocator:
    def __init__(self, count_value: int = 0, text: str = "") -> None:
        self.count_value = count_value
        self.text = text

    async def count(self) -> int:
        return self.count_value

    async def inner_text(self) -> str:
        return self.text


class FakePageWithLocationResults(FakePage):
    def __init__(self, location_results: list[str]) -> None:
        super().__init__()
        self.location_results = location_results
        self.location_locator_clicks: list[str] = []

    def locator(self, selector: str) -> FakeLocationLocator:
        return FakeLocationLocator(selector, self)


class FakeBodyLocator:
    def __init__(self, text: str) -> None:
        self.text = text

    async def inner_text(self) -> str:
        return self.text


class FakePageWithBodyText(FakePage):
    def __init__(self, body_text: str) -> None:
        super().__init__()
        self.body_text = body_text

    def locator(self, selector: str) -> FakeBodyLocator:
        return FakeBodyLocator(self.body_text)


class FakePageWithPublishSuccess(FakePage):
    def locator(self, selector: str) -> FakeCountLocator:
        if selector == "body":
            return FakeCountLocator(count_value=1, text="发布成功")
        if selector == PUBLISH_SUCCESS_SELECTOR:
            return FakeCountLocator(count_value=1)
        return FakeCountLocator(count_value=0)


class HangingScreenshotPage(FakePage):
    async def screenshot(self, path: str, full_page: bool) -> None:
        self.screenshot_calls.append((path, full_page))
        await asyncio.sleep(60)


class FakeKeyboard:
    def __init__(self) -> None:
        self.insert_text_calls: list[str] = []
        self.type_calls: list[tuple[str, int]] = []

    async def insert_text(self, text: str) -> None:
        self.insert_text_calls.append(text)

    async def type(self, text: str, delay: int) -> None:
        self.type_calls.append((text, delay))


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
        self.closed = False
        return FakeContext(self.page)

    async def close_context(self, context: FakeContext) -> None:
        self.closed = True


def build_account_stub(account_id: int = 9):
    return type("AccountStub", (), {"id": account_id, "platform": "douyin", "account_uid": "douyin-001"})()


def build_task_stub(
    video_path: str,
    *,
    target_poi_id: str | None = None,
    target_poi_name: str | None = None,
    local_tags: str = "#南京同城 #门店实拍",
    edit_settings: dict | None = None,
):
    return type(
        "TaskStub",
        (),
        {
            "id": 18,
            "original_video_path": video_path,
            "obfuscated_video_path": video_path,
            "fission_text": "南京建邺婚庆布置怎么选",
            "target_poi_id": target_poi_id,
            "target_poi_name": target_poi_name,
            "local_tags": local_tags,
            "edit_settings": edit_settings or {},
        },
    )()


def test_douyin_healthcheck_returns_true_when_avatar_selector_exists() -> None:
    page = FakePage()
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    result = asyncio.run(publisher.healthcheck())

    assert result is True
    assert browser_manager.requested_headless is True
    assert page.goto_calls == [(DOUYIN_CREATOR_URL, "domcontentloaded")]
    assert page.wait_selector_calls[:1] == [(LOGIN_SUCCESS_SELECTORS[0], 50)]
    assert browser_manager.closed is True


def test_douyin_healthcheck_treats_creator_home_text_as_connected() -> None:
    page = FakePageWithBodyText("首页\n内容管理\n创作中心\n发布视频")
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    result = asyncio.run(publisher.healthcheck())

    assert result is True
    assert browser_manager.closed is True


def test_douyin_healthcheck_returns_false_on_timeout() -> None:
    page = FakePage()
    page.raise_timeout_on_wait = True
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    result = asyncio.run(publisher.healthcheck())

    assert result is False
    assert browser_manager.closed is True


def test_douyin_healthcheck_tolerates_creator_redirect_abort() -> None:
    page = FakePage()
    page.raise_goto_aborted = True
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    result = asyncio.run(publisher.healthcheck())

    assert result is True
    assert browser_manager.closed is True


def test_douyin_ensure_login_delegates_to_parent(monkeypatch) -> None:
    async def fake_parent_ensure_login(self, login_url: str, success_selector: str) -> bool:
        assert login_url == DOUYIN_CREATOR_URL
        assert success_selector == LOGIN_SUCCESS_SELECTOR
        return True

    monkeypatch.setattr(BasePlaywrightPublisher, "ensure_login", fake_parent_ensure_login)
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    result = asyncio.run(publisher.ensure_login())

    assert result is True


def test_douyin_safe_screenshot_does_not_block_publish_on_timeout(workspace_tmp_path, monkeypatch) -> None:
    page = HangingScreenshotPage()
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    monkeypatch.setattr(DouyinPlaywrightPublisher, "SCREENSHOT_TIMEOUT_SECONDS", 0.01, raising=False)

    asyncio.run(publisher._safe_screenshot(page, workspace_tmp_path / "slow-shot.png"))

    assert page.screenshot_calls == [(str(workspace_tmp_path / "slow-shot.png"), True)]


def test_douyin_publish_injects_video_into_upload_input(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "douyin-upload.mp4"
    video_file.write_bytes(b"fake-video")
    upload_screenshot_file = workspace_tmp_path / "douyin_upload_debug.png"
    final_screenshot_file = workspace_tmp_path / "douyin_publish_final.png"

    page = FakePage()
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(publisher, "_build_debug_screenshot_path", lambda: upload_screenshot_file)
    monkeypatch.setattr(publisher, "_build_final_screenshot_path", lambda: final_screenshot_file)
    sleep_calls: list[int] = []

    async def fake_sleep_ms(milliseconds: int, page=None) -> None:
        sleep_calls.append(milliseconds)

    monkeypatch.setattr(publisher, "_sleep_ms", fake_sleep_ms)

    result = asyncio.run(
        publisher.publish(
            build_task_stub(str(video_file), target_poi_id="国丰商业楼", target_poi_name="国丰商业楼")
        )
    )

    assert result["status"] == "published"
    assert DOUYIN_UPLOAD_URL == page.goto_calls[0][0]
    assert page.set_input_files_calls == [(UPLOAD_INPUT_SELECTOR, str(video_file.resolve()))]
    assert sleep_calls == [400, 3000]
    assert page.wait_selector_calls == [
        (LOCATION_FIRST_RESULT_SELECTOR, 5000),
        (PUBLISH_SUCCESS_SELECTOR, 50),
    ]
    assert page.keyboard.insert_text_calls == [
        "南京建邺婚庆布置怎么选",
        "南京建邺婚庆布置怎么选\n#南京同城 #门店实拍",
    ]
    assert page.keyboard.type_calls == [("国丰商业楼", 100)]
    assert page.click_calls == [
        "input[placeholder*='标题']",
        EDITOR_SELECTOR,
        ADD_LOCATION_BUTTON_SELECTOR,
        LOCATION_INPUT_SELECTOR,
        LOCATION_FIRST_RESULT_SELECTOR,
        PUBLISH_BUTTON_SELECTOR,
    ]
    assert page.screenshot_calls[0] == (str(upload_screenshot_file), True)
    assert page.screenshot_calls[-1] == (str(final_screenshot_file), True)
    assert len(page.screenshot_calls) >= 2
    assert upload_screenshot_file.exists()
    assert final_screenshot_file.exists()
    assert browser_manager.requested_headless is False
    assert browser_manager.closed is True


def test_douyin_compose_full_text_dedupes_tags_already_in_copy() -> None:
    publisher = DouyinPlaywrightPublisher(build_account_stub())
    task = build_task_stub(
        "unused.mp4",
        local_tags="#本地城市装修 #铜山区装修 #装修避坑 #实体店装修 #装修报价",
    )
    task.fission_text = "怕在本地城市装修踩坑？先看真实案例。#本地城市装修 #铜山区装修 #装修避坑"

    text = publisher._compose_full_text(task)

    assert text == "怕在本地城市装修踩坑？先看真实案例。#本地城市装修 #铜山区装修 #装修避坑\n#实体店装修 #装修报价"


def test_douyin_publish_sets_private_visibility_when_requested(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "douyin-private-upload.mp4"
    video_file.write_bytes(b"fake-video")

    page = FakePage()
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(publisher, "_build_debug_screenshot_path", lambda: workspace_tmp_path / "private-upload.png")
    monkeypatch.setattr(publisher, "_build_final_screenshot_path", lambda: workspace_tmp_path / "private-final.png")

    result = asyncio.run(
        publisher.publish(
            build_task_stub(str(video_file), edit_settings={"publish_visibility": "private"})
        )
    )

    assert result["status"] == "published"
    assert VISIBILITY_TRIGGER_SELECTORS[0] in page.click_calls
    assert PRIVATE_VISIBILITY_OPTION_SELECTORS[0] in page.click_calls
    assert page.click_calls.index(VISIBILITY_TRIGGER_SELECTORS[0]) < page.click_calls.index(
        PRIVATE_VISIBILITY_OPTION_SELECTORS[0]
    )


def test_douyin_publish_timeout_writes_debug_context(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "douyin-timeout-upload.mp4"
    video_file.write_bytes(b"fake-video")

    page = FakePageWithBodyText("发布失败 验证码 操作频繁")
    page.raise_timeout_for_publish_success = True
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(publisher, "_build_debug_screenshot_path", lambda: workspace_tmp_path / "timeout-upload.png")
    monkeypatch.setattr(publisher, "_build_final_screenshot_path", lambda: workspace_tmp_path / "timeout-final.png")
    monkeypatch.setattr(publisher.settings, "logs_dir", str(workspace_tmp_path), raising=False)
    original_wait_for_publish_completion = publisher._wait_for_publish_completion

    async def short_wait_for_publish_completion(page, timeout_ms: int = 180000) -> None:
        await original_wait_for_publish_completion(page, timeout_ms=1)

    monkeypatch.setattr(publisher, "_wait_for_publish_completion", short_wait_for_publish_completion)

    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(publisher.publish(build_task_stub(str(video_file))))

    assert "Douyin publish completion timed out" in str(exc_info.value)
    assert "发布失败 验证码 操作频繁" in str(exc_info.value)
    timeout_snapshots = list(workspace_tmp_path.glob("publish_completion_timeout_*.json"))
    assert timeout_snapshots
    assert "发布失败 验证码 操作频繁" in timeout_snapshots[0].read_text(encoding="utf-8")


def test_douyin_publish_blocks_when_required_location_is_missing(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "douyin-upload-no-location.mp4"
    video_file.write_bytes(b"fake-video")

    page = FakePage()
    page.raise_timeout_for_location = True
    browser_manager = FakeBrowserManager(page)
    publisher = DouyinPlaywrightPublisher(build_account_stub(), browser_manager=browser_manager)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(publisher, "_build_debug_screenshot_path", lambda: workspace_tmp_path / "upload.png")
    monkeypatch.setattr(publisher, "_build_final_screenshot_path", lambda: workspace_tmp_path / "final.png")

    with pytest.raises(POIMountError):
        asyncio.run(publisher.publish(build_task_stub(str(video_file), target_poi_name="不存在的地点")))

    assert LOCATION_FIRST_RESULT_SELECTOR not in page.click_calls
    assert page.wait_selector_calls == [(LOCATION_FIRST_RESULT_SELECTOR, 5000)]
    assert PUBLISH_BUTTON_SELECTOR not in page.click_calls


def test_douyin_location_injection_does_not_use_fallback_poi_after_timeout() -> None:
    page = FakePageWithLocationResults(["备用广场"])
    publisher = DouyinPlaywrightPublisher(build_account_stub())
    task = build_task_stub("unused.mp4", target_poi_name="搜不到的小区")
    task.target_poi_payload = {"poi_fallback_candidates": [{"name": "备用广场"}]}

    async def fake_wait_for_selector(selector: str, timeout: int) -> None:
        page.wait_selector_calls.append((selector, timeout))

    page.wait_for_selector = fake_wait_for_selector

    selected = asyncio.run(publisher._attach_location(page, task))

    assert selected is None
    assert page.keyboard.type_calls == [("搜不到的小区", 100)]
    assert page.location_locator_clicks == []


def test_douyin_location_injection_selects_configured_poi_only() -> None:
    page = FakePageWithLocationResults(["通蜀小区", "中骏云景台", "中骏云景台东门"])
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    selected = asyncio.run(
        publisher._attach_location(
            page,
            build_task_stub("unused.mp4", target_poi_name="中骏云景台"),
        )
    )

    assert selected == "中骏云景台"
    assert page.location_locator_clicks == ["中骏云景台"]


def test_douyin_location_injection_uses_configured_poi_instead_of_parent_fallback() -> None:
    page = FakePageWithLocationResults(["云龙万达3栋", "云龙万达广场", "云龙万达地下停车场"])
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    selected = asyncio.run(
        publisher._attach_location(
            page,
            build_task_stub("unused.mp4", target_poi_name="云龙万达3栋"),
        )
    )

    assert selected == "云龙万达3栋"
    assert page.location_locator_clicks == ["云龙万达3栋"]
    assert page.click_calls == [ADD_LOCATION_BUTTON_SELECTOR, LOCATION_INPUT_SELECTOR]


def test_douyin_location_injection_does_not_use_parent_when_configured_poi_is_absent() -> None:
    page = FakePageWithLocationResults(["云龙万达广场", "云龙万达地下停车场"])
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    selected = asyncio.run(
        publisher._attach_location(
            page,
            build_task_stub("unused.mp4", target_poi_name="云龙万达3栋"),
        )
    )

    assert selected is None
    assert page.location_locator_clicks == []
    assert page.click_calls == [ADD_LOCATION_BUTTON_SELECTOR, LOCATION_INPUT_SELECTOR]


def test_douyin_publish_raises_auth_error_when_healthcheck_fails(monkeypatch, workspace_tmp_path) -> None:
    video_file = workspace_tmp_path / "douyin-auth-fail.mp4"
    video_file.write_bytes(b"fake-video")
    publisher = DouyinPlaywrightPublisher(build_account_stub())

    async def fake_healthcheck() -> bool:
        return False

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)

    with pytest.raises(AuthError):
        asyncio.run(publisher.publish(build_task_stub(str(video_file))))

