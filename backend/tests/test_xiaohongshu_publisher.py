from __future__ import annotations

import asyncio
from pathlib import Path

from app.models import LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
import app.publisher.xiaohongshu as xhs_module
from app.publisher.xiaohongshu import XiaohongshuLoginPublisher
from app.services.manual_action_hub import manual_action_hub


class FakeExpectationLocator:
    def __init__(self, name: str, *, visible: bool = True, on_click=None, text_items: list[str] | None = None) -> None:
        self.name = name
        self.visible = visible
        self.first = self
        self.last = self
        self.text_items = text_items or []
        self.current_value = ""
        self.fill_calls: list[str] = []
        self.click_count = 0
        self.input_files: list[str] = []
        self._on_click = on_click

    def filter(self, **_: object) -> "FakeExpectationLocator":
        return self

    async def click(self) -> None:
        if not self.visible:
            raise xhs_module.PlaywrightTimeoutError(f"{self.name} is not visible")
        self.click_count += 1
        if self._on_click is not None:
            self._on_click()

    async def fill(self, value: str) -> None:
        self.fill_calls.append(value)
        self.current_value = value

    async def set_input_files(self, value: str) -> None:
        self.input_files.append(value)

    async def all_inner_texts(self) -> list[str]:
        return list(self.text_items)

    async def inner_text(self) -> str:
        return "\n".join(self.text_items) if self.text_items else self.name

    async def evaluate(self, expression: str, value: str | None = None):
        if "isContentEditable" in expression:
            return "ProseMirror" in self.name or "contenteditable" in self.name
        if value is not None:
            self.text_items = [value]
        return None


class FakeExpectation:
    def __init__(self, locator: FakeExpectationLocator) -> None:
        self.locator = locator

    async def to_be_visible(self, timeout: int | None = None) -> None:
        if not self.locator.visible:
            raise xhs_module.PlaywrightTimeoutError(f"{self.locator.name} is not visible")

    async def to_have_value(self, value: str, timeout: int | None = None) -> None:
        if self.locator.current_value != value:
            raise AssertionError(f"expected {value!r}, got {self.locator.current_value!r}")


class FakePage:
    def __init__(
        self,
        *,
        url_changes_on_publish: bool,
        success_visible: bool,
        publish_button_visible: bool = True,
        confirmation_visible: bool = False,
    ) -> None:
        self.url = "https://creator.xiaohongshu.com/publish/publish"
        self.url_changes_on_publish = url_changes_on_publish
        self.success_visible = success_visible
        self.publish_button_visible = publish_button_visible
        self.confirmation_visible = confirmation_visible
        self.context = FakePageContext()
        self._locators: dict[str, FakeExpectationLocator] = {}
        self.selected_poi: str | None = None
        self.location_suggestion_texts: list[str] = []
        self.goto_calls: list[tuple[str, str]] = []
        self.click_calls: list[str] = []
        self.brought_to_front = False
        self.keyboard = FakeKeyboard(self)
        self.mouse = FakeMouse(self)
        self.scroll_calls = 0
        self.screenshot_calls: list[tuple[str, bool]] = []

    async def goto(self, url: str, wait_until: str) -> None:
        self.goto_calls.append((url, wait_until))
        self.url = url

    async def bring_to_front(self) -> None:
        self.brought_to_front = True

    async def evaluate(self, expression: str):
        if "querySelectorAll('body *')" in expression:
            return "发布\n发布笔记\n验证码"
        if "clickable_items" in expression or "className" in expression:
            return [
                {"tag": "div", "role": "", "text": "发布", "className": "submit", "x": 900, "y": 820, "w": 88, "h": 36}
            ]
        if "scrollTo" in expression:
            self.scroll_calls += 1
        if "document.activeElement" in expression:
            return None
        if "querySelectorAll('button, [role=\"button\"]')" in expression:
            self.locator("button:has-text('发布')").click_count += 1
            return self.publish_button_visible

    async def wait_for_timeout(self, timeout_ms: int) -> None:
        return None

    async def screenshot(self, path: str, full_page: bool) -> None:
        self.screenshot_calls.append((path, full_page))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(b"xhs-debug-shot")

    def locator(self, selector: str) -> FakeExpectationLocator:
        visible = selector != "canvas"
        if selector == "text=不显示位置":
            visible = True
        if selector == "input[type='file']":
            visible = True
        if selector == "button:has-text('发布')":
            visible = self.publish_button_visible
        if "发布" in selector or "发表" in selector:
            visible = self.publish_button_visible
        if selector == "[role='listbox'] [role='option']":
            return self._locators.setdefault(
                selector,
                FakeExpectationLocator(selector, visible=bool(self.location_suggestion_texts), text_items=self.location_suggestion_texts),
            )
        return self._locators.setdefault(selector, FakeExpectationLocator(selector, visible=visible))

    def get_by_placeholder(self, value: str) -> FakeExpectationLocator:
        return self._locators.setdefault(f"placeholder:{value}", FakeExpectationLocator(value))

    def get_by_text(self, value: str, **_: object) -> FakeExpectationLocator:
        if value in xhs_module.XIAOHONGSHU_PUBLISH_SUCCESS_TEXTS:
            visible = self.success_visible
        elif value in xhs_module.XIAOHONGSHU_CONFIRM_BUTTON_TEXTS:
            visible = self.confirmation_visible and value == xhs_module.XIAOHONGSHU_CONFIRM_BUTTON_TEXTS[0]
        else:
            visible = True
        return self._locators.setdefault(f"text:{value}", FakeExpectationLocator(value, visible=visible))

    def get_by_role(self, role: str, name: str | None = None, **_: object) -> FakeExpectationLocator:
        visible = True
        if role == "option" and name is not None and not self.success_visible:
            visible = True
        on_click = None
        if role == "option" and name is not None:
            on_click = lambda: setattr(self, "selected_poi", name)
        return self._locators.setdefault(f"role:{role}:{name}", FakeExpectationLocator(name or role, visible=visible, on_click=on_click))


class FakeKeyboard:
    def __init__(self, page: FakePage) -> None:
        self.page = page
        self.pressed: list[str] = []

    async def insert_text(self, value: str) -> None:
        editor = self.page._locators.get(".tiptap.ProseMirror")
        if editor is not None:
            editor.text_items = [value]

    async def press(self, value: str) -> None:
        self.pressed.append(value)


class FakeMouse:
    def __init__(self, page: FakePage) -> None:
        self.page = page

    async def wheel(self, delta_x: int, delta_y: int) -> None:
        self.page.scroll_calls += 1


class FakePageContext:
    pass


class FakeBrowserContext:
    def __init__(self, page: FakePage) -> None:
        self.pages = [page]

    async def new_page(self) -> FakePage:
        return self.pages[0]


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self.page = page
        self.closed = False
        self.requested_account_id: int | None = None
        self.requested_headless: bool | None = None

    async def get_context(self, account_id: int, headless: bool = True) -> FakeBrowserContext:
        self.requested_account_id = account_id
        self.requested_headless = headless
        return FakeBrowserContext(self.page)

    async def close_context(self, context: FakeBrowserContext) -> None:
        self.closed = True


def build_account_stub(account_id: int = 31):
    return type("AccountStub", (), {"id": account_id, "platform": "xiaohongshu", "account_uid": "xhs-001"})()


def build_task_stub(video_path: str, *, poi_name: str = "Nanjing IFC"):
    return type(
        "TaskStub",
        (),
        {
            "id": 88,
            "original_video_path": video_path,
            "obfuscated_video_path": video_path,
            "fission_text": "南京婚礼布置怎么选",
            "local_tags": "#南京 #同城",
            "target_poi_id": poi_name,
            "target_poi_name": poi_name,
        },
    )()


def test_xiaohongshu_publish_injects_video_description_and_location(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "xhs-upload.mp4"
    video_file.write_bytes(b"fake-video")
    page = FakePage(url_changes_on_publish=True, success_visible=True)
    browser_manager = FakeBrowserManager(page)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), browser_manager=browser_manager, publish_timeout_ms=500)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    result = asyncio.run(publisher.publish(build_task_stub(str(video_file))))

    assert result["status"] == "published"
    assert result["target_poi_name"] == "Nanjing IFC"
    assert page.goto_calls[0][0] == xhs_module.XIAOHONGSHU_PUBLISH_URL
    assert page.locator("input[type='file']").input_files == [str(video_file.resolve())]
    assert page.get_by_placeholder("填写标题会有更多赞哦～").fill_calls == ["南京婚礼布置怎么选"]
    assert page.locator(".tiptap.ProseMirror").text_items == ["南京婚礼布置怎么选\n#南京 #同城"]
    assert page.get_by_placeholder("添加描述").fill_calls == []
    assert page.locator("text=不显示位置").click_count == 1
    assert page.get_by_role("option", name="Nanjing IFC").click_count >= 1
    assert (
        page.locator("text=/^发布$/").click_count
        + page.locator("button:has-text('发布')").click_count
        >= 1
    )
    assert page.brought_to_front is True
    assert browser_manager.requested_headless is False
    assert browser_manager.closed is True


def test_xiaohongshu_description_uses_rich_text_editor_before_placeholder(monkeypatch) -> None:
    page = FakePage(url_changes_on_publish=True, success_visible=True)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    asyncio.run(publisher._inject_description(page, "正文第一行\n#tag"))

    assert page.locator(".tiptap.ProseMirror").text_items == ["正文第一行\n#tag"]
    assert page.get_by_placeholder("娣诲姞鎻忚堪").fill_calls == []


def test_xiaohongshu_publish_hands_off_to_manual_when_publish_button_unavailable(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "xhs-upload-no-button.mp4"
    video_file.write_bytes(b"fake-video")
    page = FakePage(url_changes_on_publish=False, success_visible=False, publish_button_visible=False)
    browser_manager = FakeBrowserManager(page)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), browser_manager=browser_manager, publish_timeout_ms=500)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    async def exercise() -> dict:
        await manual_action_hub.reset()
        result = await publisher.publish(build_task_stub(str(video_file), poi_name="Nanjing IFC"))
        assert manual_action_hub.has_task(88)
        await manual_action_hub.reset()
        return result

    result = asyncio.run(exercise())

    assert result["status"] == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
    assert page.locator(".tiptap.ProseMirror").text_items == ["南京婚礼布置怎么选\n#南京 #同城"]
    assert browser_manager.closed is False


def test_xiaohongshu_publish_falls_back_to_manual_when_completion_cannot_be_verified(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "xhs-upload-fail.mp4"
    video_file.write_bytes(b"fake-video")
    page = FakePage(url_changes_on_publish=False, success_visible=False)
    browser_manager = FakeBrowserManager(page)
    publisher = XiaohongshuLoginPublisher(
        build_account_stub(),
        browser_manager=browser_manager,
        publish_timeout_ms=5_000,
        auto_verify_timeout_ms=100,
    )

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    async def exercise() -> dict:
        await manual_action_hub.reset()
        result = await publisher.publish(build_task_stub(str(video_file), poi_name="Nanjing IFC"))
        assert manual_action_hub.has_task(88)
        await manual_action_hub.reset()
        return result

    result = asyncio.run(exercise())

    assert result["status"] == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
    assert result["debug"]["url"] == xhs_module.XIAOHONGSHU_PUBLISH_URL
    assert "验证码" in result["debug"]["visible_text"]
    assert browser_manager.closed is False


def test_xiaohongshu_publish_dismisses_location_overlay_before_publish(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "xhs-upload-overlay.mp4"
    video_file.write_bytes(b"fake-video")
    page = FakePage(url_changes_on_publish=True, success_visible=True)
    page.location_suggestion_texts = ["南京IFC子点位"]
    browser_manager = FakeBrowserManager(page)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), browser_manager=browser_manager, publish_timeout_ms=500)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    result = asyncio.run(publisher.publish(build_task_stub(str(video_file), poi_name="Nanjing IFC")))

    assert result["status"] == "published"
    assert "Escape" in page.keyboard.pressed


def test_xiaohongshu_auto_publish_clicks_secondary_confirmation(workspace_tmp_path, monkeypatch) -> None:
    video_file = workspace_tmp_path / "xhs-upload-confirm.mp4"
    video_file.write_bytes(b"fake-video")
    page = FakePage(url_changes_on_publish=True, success_visible=True, confirmation_visible=True)
    browser_manager = FakeBrowserManager(page)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), browser_manager=browser_manager, publish_timeout_ms=500)

    async def fake_healthcheck() -> bool:
        return True

    monkeypatch.setattr(publisher, "healthcheck", fake_healthcheck)
    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    result = asyncio.run(publisher.publish(build_task_stub(str(video_file), poi_name="Nanjing IFC")))

    assert result["status"] == "published"
    assert page.get_by_text(xhs_module.XIAOHONGSHU_CONFIRM_BUTTON_TEXTS[0]).click_count == 1


def test_xiaohongshu_debug_snapshot_records_publish_candidates(monkeypatch) -> None:
    page = FakePage(url_changes_on_publish=False, success_visible=False)
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    snapshot = asyncio.run(publisher._build_debug_snapshot(page))

    assert snapshot["url"] == xhs_module.XIAOHONGSHU_PUBLISH_URL
    assert snapshot["publish_candidates"][0]["text"] == "发布"
    assert snapshot["clickable_items"][0]["tag"] == "div"
    assert snapshot["screenshot_path"].endswith(".png")
    assert page.screenshot_calls[-1][1] is True


def test_xiaohongshu_location_injection_selects_clean_parent_poi(monkeypatch) -> None:
    page = FakePage(url_changes_on_publish=True, success_visible=True)
    page.location_suggestion_texts = ["云龙万达3栋", "云龙万达广场", "云龙万达地下停车场"]
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    monkeypatch.setattr(xhs_module, "expect", lambda locator: FakeExpectation(locator))

    selected = asyncio.run(publisher._inject_location(page, "云龙万达3栋"))

    assert page.scroll_calls >= 1
    assert selected == "云龙万达广场"
    assert page.get_by_role("option", name="云龙万达广场").click_count == 1
    assert page.get_by_role("option", name="云龙万达3栋").click_count == 0
