from __future__ import annotations

import asyncio

from app.publisher.xiaohongshu import XiaohongshuLoginPublisher


class CoordinateClickMouse:
    def __init__(self) -> None:
        self.clicks: list[tuple[float, float]] = []

    async def click(self, x: float, y: float) -> None:
        self.clicks.append((x, y))


class CoordinateClickPage:
    def __init__(self) -> None:
        self.mouse = CoordinateClickMouse()

    async def evaluate(self, expression: str):
        if "Math.round(window.innerWidth * 0.515)" in expression:
            return False
        if "rect.top < window.innerHeight * 0.72" in expression:
            return {"x": 742.0, "y": 856.0}
        raise AssertionError("coordinate click path should return before fallback selectors")


def build_account_stub(account_id: int = 31):
    return type("AccountStub", (), {"id": account_id, "platform": "xiaohongshu", "account_uid": "xhs-001"})()


def test_xiaohongshu_publish_clicks_visible_chinese_bottom_button_by_coordinates() -> None:
    page = CoordinateClickPage()
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    clicked = asyncio.run(publisher._click_publish_submit_button(page))

    assert clicked == "dom-submit-button-event:publish"
    assert page.mouse.clicks == [(742.0, 856.0)]


class FixedBottomClickPage:
    def __init__(self) -> None:
        self.mouse = CoordinateClickMouse()

    async def evaluate(self, expression: str):
        if "Math.round(window.innerWidth * 0.515)" in expression:
            return {"x": 742, "y": 856, "text": "发布", "tag": "button"}
        raise AssertionError("fixed bottom click should return before DOM selector fallback")


def test_xiaohongshu_publish_clicks_fixed_bottom_button_when_dom_scan_misses_it() -> None:
    page = FixedBottomClickPage()
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    clicked = asyncio.run(publisher._click_publish_submit_button(page))

    assert clicked == "fixed-bottom-publish-button"
    assert page.mouse.clicks == [(742.0, 856.0)]


class BottomScanPublishPage:
    def __init__(self) -> None:
        self.mouse = CoordinateClickMouse()

    async def evaluate(self, expression: str):
        if "bottomCandidates.length" in expression:
            return {"x": 742.5, "y": 855.0, "text": "发布", "tag": "button", "source": "bottom-scan"}
        raise AssertionError("bottom scan should return before fallback selectors")


def test_xiaohongshu_publish_clicks_bottom_scan_publish_button() -> None:
    page = BottomScanPublishPage()
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    clicked = asyncio.run(publisher._click_publish_submit_button(page))

    assert clicked == "fixed-bottom-publish-button"
    assert page.mouse.clicks == [(742.5, 855.0)]


class TimedPublishOnlyPage:
    def __init__(self) -> None:
        self.mouse = CoordinateClickMouse()

    async def evaluate(self, expression: str):
        if "bottomCandidates.length" in expression:
            return False
        if "rect.top < window.innerHeight * 0.72" in expression:
            return None
        raise AssertionError("timed publish text must not be clicked")


def test_xiaohongshu_publish_does_not_click_timed_publish_only() -> None:
    page = TimedPublishOnlyPage()
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    try:
        asyncio.run(publisher._click_publish_submit_button(page))
    except AssertionError as exc:
        assert "timed publish text must not be clicked" in str(exc)
    else:
        raise AssertionError("publish click should not succeed when only timed publish is visible")
    assert page.mouse.clicks == []


class VerifiedEditorCoordinatePage:
    def __init__(self) -> None:
        self.mouse = CoordinateClickMouse()

    async def evaluate(self, expression: str):
        if r"bodyText.includes('\u53d1\u5e03\u7b14\u8bb0')" in expression and r"bodyText.includes('\u516c\u5f00\u53ef\u89c1')" in expression:
            return {"x": 742, "y": 856, "text": "发布", "tag": "coordinate", "source": "verified-editor-coordinate"}
        if "bottomCandidates.length" in expression:
            return False
        raise AssertionError("verified editor coordinate path should return before fallback selectors")


def test_xiaohongshu_publish_uses_verified_editor_coordinate_fallback() -> None:
    page = VerifiedEditorCoordinatePage()
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    clicked = asyncio.run(publisher._click_publish_submit_button(page))

    assert clicked == "fixed-bottom-publish-button"
    assert page.mouse.clicks == [(742.0, 856.0)]


class PublishResetPage:
    async def evaluate(self, expression: str):
        if "hasUploadSurface" in expression:
            return True
        raise AssertionError("unexpected script")


def test_xiaohongshu_publish_completion_accepts_reset_to_upload_surface() -> None:
    publisher = XiaohongshuLoginPublisher(build_account_stub(), action_timeout_ms=300)

    asyncio.run(publisher._wait_for_publish_reset_surface(PublishResetPage(), timeout_ms=100))
