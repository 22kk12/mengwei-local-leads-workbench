from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from playwright.async_api import Error as PlaywrightError, Locator, Page, TimeoutError as PlaywrightTimeoutError, expect
from sqlalchemy.orm import Session

from app.db.session import get_session_factory_for_license, resolve_session
from app.models import LOCAL_TASK_STATUS_FAILED, LOCAL_TASK_STATUS_PUBLISHED, LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION, LocalTask
from app.publisher.auth_probe import AuthProbeResult
from app.publisher.browser_manager import BrowserManager
from app.publisher.playwright_base import BasePlaywrightPublisher, LoginHijackError, LoginHijackInterruptedError
from app.services.manual_action_hub import ManualActionFinalizeError, manual_action_hub
from app.utils.poi_filter import clean_poi_list
from app.core.config import get_settings

if TYPE_CHECKING:
    from app.models import LocalTask, SocialAccount


XIAOHONGSHU_LOGIN_URL = "https://creator.xiaohongshu.com/login"
XIAOHONGSHU_PUBLISH_URL = "https://creator.xiaohongshu.com/publish/publish"
XIAOHONGSHU_TITLE_PLACEHOLDERS = ("填写标题会有更多赞哦～", "填写标题")
XIAOHONGSHU_DESCRIPTION_PLACEHOLDERS = ("添加描述", "输入正文描述，真诚有价值的分享予人温暖")
XIAOHONGSHU_LOCATION_TRIGGER_SELECTORS = (
    "text=不显示位置",
    "text=添加位置",
    "text=选择位置",
    "text=添加地点",
    "text=标记地点或标记朋友",
)
XIAOHONGSHU_LOCATION_INPUT_PLACEHOLDERS = ("搜索位置", "输入位置", "添加位置", "选择位置", "搜索地点", "添加地点")
XIAOHONGSHU_PUBLISH_BUTTON_TEXTS = ("发布", "立即发布", "发表")
XIAOHONGSHU_PUBLISH_BUTTON_SELECTORS = (
    "text=/^发布$/",
    "text=/^立即发布$/",
    "text=/^发表$/",
)
XIAOHONGSHU_CONFIRM_BUTTON_TEXTS = ("确认发布", "确定发布", "仍要发布", "继续发布")
XIAOHONGSHU_PUBLISH_SUCCESS_TEXTS = ("发布成功", "已发布", "发表成功")

XIAOHONGSHU_PUBLISH_BUTTON_TEXTS = ("发布", "立即发布", "发表") + XIAOHONGSHU_PUBLISH_BUTTON_TEXTS
XIAOHONGSHU_CONFIRM_BUTTON_TEXTS = ("确认发布", "确定发布", "仍要发布", "继续发布") + XIAOHONGSHU_CONFIRM_BUTTON_TEXTS
XIAOHONGSHU_PUBLISH_SUCCESS_TEXTS = ("发布成功", "已发布", "发表成功") + XIAOHONGSHU_PUBLISH_SUCCESS_TEXTS

SessionFactory = Callable[[], Session]


class XiaohongshuPublishError(RuntimeError):
    """Raised when the Xiaohongshu publish flow cannot be completed."""


class XiaohongshuPublishVerificationError(XiaohongshuPublishError):
    """Raised when the final publish state cannot be verified."""


class XiaohongshuLoginPublisher(BasePlaywrightPublisher):
    """Playwright adapter for Xiaohongshu creator web."""

    platform_name = "xiaohongshu"

    def __init__(
        self,
        account_data: SocialAccount | None,
        *,
        browser_manager: BrowserManager | None = None,
        login_timeout_ms: int = 120_000,
        action_timeout_ms: int = 10_000,
        publish_timeout_ms: int = 180_000,
        auto_verify_timeout_ms: int = 30_000,
        session_factory: SessionFactory | None = None,
    ) -> None:
        super().__init__(account_data, browser_manager=browser_manager)
        self.login_timeout_ms = login_timeout_ms
        self.action_timeout_ms = action_timeout_ms
        self.publish_timeout_ms = publish_timeout_ms
        self.auto_verify_timeout_ms = max(1_000, int(auto_verify_timeout_ms))
        self.session_factory = session_factory
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")

    async def healthcheck(self) -> bool:
        return (await self.probe_auth_state()).is_connected

    async def probe_auth_state(self) -> AuthProbeResult:
        if self.account_data is None:
            return AuthProbeResult.login_failed("Xiaohongshu account data is missing")

        context = None
        try:
            context = await self._get_account_context(headless=True)
            page = context.pages[0] if context.pages else await context.new_page()
            await self._goto_publish_page(page)
            await page.bring_to_front()
            await self._wait_for_publish_surface(page)
            current_url = str(getattr(page, "url", ""))
            if "/login" in current_url or "redirectReason=401" in current_url:
                return AuthProbeResult.login_failed("Xiaohongshu login redirect was detected")
            return AuthProbeResult.connected("Xiaohongshu publish surface is visible")
        except (PlaywrightTimeoutError, XiaohongshuPublishError) as exc:
            self.logger.warning(
                "Xiaohongshu auth probe timed out account=%s: %s",
                getattr(self.account_data, "id", "?"),
                exc,
            )
            return AuthProbeResult.check_timeout(str(exc))
        except RuntimeError as exc:
            self.logger.warning(
                "Xiaohongshu healthcheck failed account=%s: %s",
                getattr(self.account_data, "id", "?"),
                exc,
            )
            return AuthProbeResult.check_timeout(str(exc))
        finally:
            if context is not None:
                await self.browser_manager.close_context(context)

    async def ensure_login(self) -> bool:
        if self.account_data is None:
            raise LoginHijackError("缺少账号信息，无法执行小红书本地接管。")

        account_id = self.account_data.id
        context = None
        try:
            context = await self._get_account_context(headless=False)
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(XIAOHONGSHU_LOGIN_URL, wait_until="domcontentloaded")
            await page.bring_to_front()
            self.logger.info("Waiting for Xiaohongshu creator shell after manual login: account=%s", account_id)
            await page.wait_for_url("**/publish/publish**", timeout=self.login_timeout_ms)
            return True
        except Exception as exc:
            if self._is_target_closed_error(exc):
                self.logger.warning("Xiaohongshu login window was manually closed account=%s", account_id)
                raise LoginHijackInterruptedError("接管已被手动终止，请重试。") from exc
            if self._is_profile_reset_error(exc):
                self.logger.warning("Xiaohongshu local profile reset detected account=%s", account_id)
                raise LoginHijackInterruptedError("本地环境已重置，请重新扫码登录。") from exc

            self.logger.exception("Xiaohongshu login hijack failed account=%s", account_id)
            raise LoginHijackError(str(exc) or "小红书账号接管失败，请稍后重试。") from exc
        finally:
            if context is not None:
                try:
                    await self.browser_manager.close_context(context)
                except Exception:  # noqa: BLE001
                    self.logger.exception("Failed to close Xiaohongshu browser context account=%s", account_id)

    async def publish(self, task: LocalTask) -> dict[str, Any]:
        if self.account_data is None:
            raise XiaohongshuPublishError("缺少账号信息，无法发布。")

        if not await self.healthcheck():
            raise XiaohongshuPublishError("小红书创作服务平台当前不是已登录状态。")

        title_content = self._compose_title(task)
        video_path = Path(task.obfuscated_video_path or task.original_video_path).expanduser().resolve()
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")

        text_content = self._compose_description(task)
        poi_name = str(task.target_poi_name or task.target_poi_id or "").strip()
        task_session_factory = self._resolve_task_session_factory(task)

        context = await self._get_account_context(headless=False)
        handoff_to_manual_hub = False
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await page.goto(XIAOHONGSHU_PUBLISH_URL, wait_until="domcontentloaded")
            await page.bring_to_front()
            await self._wait_for_publish_surface(page)

            await self._inject_video(page, video_path)
            await self._wait_for_upload_ready(page)
            await self._inject_title(page, title_content)
            await self._inject_description(page, text_content)
            selected_poi_name = None
            if poi_name:
                selected_poi_name = await self._inject_location(page, poi_name)

            click_result = ""
            try:
                click_result = await self._click_publish_and_confirm(page)
                await self._wait_for_publish_completion(page, timeout_ms=self.auto_verify_timeout_ms)
            except Exception as exc:  # noqa: BLE001
                self.logger.warning(
                    "Xiaohongshu auto publish attempt requires manual takeover task=%s account=%s: %s",
                    task.id,
                    getattr(self.account_data, "id", "?"),
                    exc,
                )
                await self._register_manual_action(
                    task=task,
                    page=page,
                    context=context,
                    task_session_factory=task_session_factory,
                )
                handoff_to_manual_hub = True
                return {
                    "status": LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
                    "platform_work_id": f"xiaohongshu-task-{task.id}",
                    "account_id": getattr(self.account_data, "id", None),
                    "message": "Xiaohongshu auto click was attempted; manual verification is required.",
                    "target_poi_name": selected_poi_name,
                    "debug": await self._build_debug_snapshot(page, auto_click_result=click_result),
                    "manual_hint": "小红书已尝试点击发布，但未验证成功；请在已打开窗口检查验证码、审核或风控提示，处理后回到系统确认。",
                }

            return {
                "status": LOCAL_TASK_STATUS_PUBLISHED,
                "platform_work_id": f"xiaohongshu-task-{task.id}",
                "message": "Xiaohongshu publish flow completed.",
                "target_poi_name": selected_poi_name,
            }
        finally:
            if not handoff_to_manual_hub:
                await self.browser_manager.close_context(context)

    async def _wait_for_publish_surface(self, page: Page) -> None:
        await self._wait_for_first_visible(
            (
                page.locator("input[type='file']"),
                page.get_by_placeholder(XIAOHONGSHU_DESCRIPTION_PLACEHOLDERS[0]),
                page.get_by_text("发布笔记"),
                page.get_by_text("上传视频"),
            ),
            timeout_ms=self.action_timeout_ms,
            label="xiaohongshu publish surface",
        )

    async def _goto_publish_page(self, page: Page) -> None:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                await page.goto(XIAOHONGSHU_PUBLISH_URL, wait_until="domcontentloaded")
                return
            except PlaywrightError as exc:
                last_error = exc
                self.logger.warning(
                    "Xiaohongshu publish page navigation failed attempt=%s account=%s: %s",
                    attempt + 1,
                    getattr(self.account_data, "id", "?"),
                    str(exc)[:500],
                )
                await asyncio.sleep(1.5 * (attempt + 1))
        if last_error is not None:
            raise last_error

    async def _inject_video(self, page: Page, video_path: Path) -> None:
        # [Core Logic] Use a real file input instead of timeout-based probing.
        await page.locator("input[type='file']").set_input_files(str(video_path))

    async def _wait_for_upload_ready(self, page: Page) -> None:
        await self._wait_for_first_visible(
            (
                page.locator("text=重新上传"),
                page.locator("text=检测为高清视频"),
            ),
            timeout_ms=self.publish_timeout_ms,
            label="xiaohongshu upload ready state",
        )
        stabilize_ms = min(30_000, self.publish_timeout_ms)
        if hasattr(page, "wait_for_timeout"):
            await page.wait_for_timeout(stabilize_ms)
        else:
            await asyncio.sleep(stabilize_ms / 1000)

    async def _inject_title(self, page: Page, title_content: str) -> None:
        if not title_content:
            return

        try:
            title_input = await self._wait_for_first_visible(
                tuple(page.get_by_placeholder(placeholder) for placeholder in XIAOHONGSHU_TITLE_PLACEHOLDERS)
                + (
                    page.locator("input[placeholder*='标题']"),
                    page.locator("textarea[placeholder*='标题']"),
                ),
                timeout_ms=self.action_timeout_ms,
                label="xiaohongshu title input",
            )
            await title_input.fill(title_content)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(
                "Xiaohongshu title input is unavailable; continuing with description only. account=%s reason=%s",
                getattr(self.account_data, "id", "?"),
                str(exc)[:300],
            )

    async def _inject_description(self, page: Page, text_content: str) -> None:
        description_input = await self._wait_for_first_visible(
            (
                page.locator(".tiptap.ProseMirror"),
                page.locator("[contenteditable='true']"),
            )
            + tuple(page.get_by_placeholder(placeholder) for placeholder in XIAOHONGSHU_DESCRIPTION_PLACEHOLDERS),
            timeout_ms=self.action_timeout_ms,
            label="xiaohongshu description editor",
        )
        if await self._is_contenteditable_locator(description_input):
            if await self._fill_rich_text_editor(page, description_input, text_content):
                return
            raise XiaohongshuPublishError("Xiaohongshu description editor did not accept generated copy")

        try:
            await description_input.click()
            await page.keyboard.insert_text(text_content)
            if await self._locator_contains_text(description_input, text_content):
                return
        except (AssertionError, AttributeError, PlaywrightError):
            pass

        await description_input.fill(text_content)
        if await self._locator_contains_text(description_input, text_content):
            return

        try:
            await expect(description_input).to_have_value(text_content, timeout=self.action_timeout_ms)
            return
        except (AssertionError, PlaywrightError) as exc:
            raise XiaohongshuPublishError("Xiaohongshu description editor did not accept generated copy") from exc

    async def _is_contenteditable_locator(self, locator: Locator) -> bool:
        try:
            return bool(
                await locator.evaluate(
                    "(el) => el.isContentEditable || el.getAttribute('contenteditable') !== null "
                    "|| el.classList.contains('ProseMirror')"
                )
            )
        except (AttributeError, PlaywrightError):
            name = str(getattr(locator, "name", "") or "")
            return "ProseMirror" in name or "contenteditable" in name

    async def _fill_rich_text_editor(self, page: Page, locator: Locator, text_content: str) -> bool:
        try:
            await locator.click()
            await page.keyboard.insert_text(text_content)
            if await self._locator_contains_text(locator, text_content):
                return True
        except (AssertionError, AttributeError, PlaywrightError):
            pass

        try:
            await locator.evaluate(
                "(el, value) => { el.focus(); el.textContent = value; "
                "el.dispatchEvent(new InputEvent('input', {inputType:'insertText', data:value, bubbles:true})); "
                "el.dispatchEvent(new Event('change', {bubbles:true})); }",
                text_content,
            )
            return await self._locator_contains_text(locator, text_content)
        except (AttributeError, PlaywrightError):
            return False

    async def _locator_contains_text(self, locator: Locator, expected_text: str) -> bool:
        try:
            current_text = (await locator.inner_text()).strip()
        except (AttributeError, PlaywrightError):
            return False
        expected = expected_text.strip()
        if expected in current_text:
            return True
        normalized_current = " ".join(current_text.split())
        expected_lines = [line.strip() for line in expected.splitlines() if line.strip()]
        return bool(expected_lines) and all(" ".join(line.split()) in normalized_current for line in expected_lines)

    async def _inject_location(self, page: Page, poi_name: str) -> str | None:
        # [Core Logic] Location injection must go through semantic DOM states, not blind waits.
        await self._scroll_to_publish_options(page)
        try:
            await self._click_first_available(page, XIAOHONGSHU_LOCATION_TRIGGER_SELECTORS)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(
                "Xiaohongshu location trigger is unavailable; continuing without POI. account=%s query=%s reason=%s",
                getattr(self.account_data, "id", "?"),
                poi_name,
                str(exc)[:300],
            )
            await self._dismiss_optional_overlays(page)
            return None

        try:
            search_input = await self._wait_for_first_visible(
                tuple(page.get_by_placeholder(placeholder) for placeholder in XIAOHONGSHU_LOCATION_INPUT_PLACEHOLDERS)
                + (
                    page.locator("input[placeholder*='位置']"),
                    page.locator("input[placeholder*='地点']"),
                ),
                timeout_ms=self.action_timeout_ms,
                label="location search input",
            )
        except XiaohongshuPublishError as exc:
            self.logger.warning(
                "Xiaohongshu location search input is unavailable; continuing without POI. account=%s query=%s reason=%s",
                getattr(self.account_data, "id", "?"),
                poi_name,
                str(exc)[:300],
            )
            await self._dismiss_optional_overlays(page)
            return None
        await search_input.fill(poi_name)
        await expect(search_input).to_have_value(poi_name, timeout=self.action_timeout_ms)

        raw_pois = await self._read_location_suggestion_texts(page, poi_name)
        clean_pois = clean_poi_list(raw_pois)
        if not clean_pois:
            self.logger.warning(
                "Xiaohongshu POI candidates were all filtered as child landmarks; skipping location. account=%s query=%s raw=%s",
                getattr(self.account_data, "id", "?"),
                poi_name,
                raw_pois,
            )
            await self._dismiss_optional_overlays(page)
            return None

        selected_poi = clean_pois[0]
        suggestion = await self._wait_for_first_visible(
            (
                page.get_by_role("option", name=selected_poi),
                page.locator("[role='listbox'] [role='option']").filter(has_text=selected_poi),
                page.get_by_text(selected_poi),
            ),
            timeout_ms=self.action_timeout_ms,
            label=f"location suggestion for {selected_poi}",
        )
        await suggestion.click()

        if not await self._location_selected(page, selected_poi):
            self.logger.warning(
                "Xiaohongshu POI candidate was clicked but could not be verified; skipping hard failure. account=%s poi=%s",
                getattr(self.account_data, "id", "?"),
                selected_poi,
            )
            await self._dismiss_optional_overlays(page)
            return None
        return selected_poi

    async def _scroll_to_publish_options(self, page: Page) -> None:
        try:
            await page.evaluate(
                "() => {"
                "  const scrollBottom = (el) => { if (!el) return; try { el.scrollTop = el.scrollHeight; } catch (_) {} };"
                "  const scrollRight = (el) => { if (!el) return; try { el.scrollLeft = el.scrollWidth; } catch (_) {} };"
                "  for (let round = 0; round < 4; round += 1) {"
                "    window.scrollTo({ top: document.body.scrollHeight, behavior: 'instant' });"
                "    scrollBottom(document.scrollingElement);"
                "    scrollBottom(document.documentElement);"
                "    scrollBottom(document.body);"
                "    Array.from(document.querySelectorAll('*')).forEach((el) => {"
                "      const style = window.getComputedStyle(el);"
                "      const canY = el.scrollHeight > el.clientHeight + 8 && ['auto','scroll','overlay'].includes(style.overflowY);"
                "      const canX = el.scrollWidth > el.clientWidth + 8 && ['auto','scroll','overlay'].includes(style.overflowX);"
                "      if (canY) scrollBottom(el);"
                "      if (canX) scrollRight(el);"
                "    });"
                "  }"
                "}"
            )
        except (AttributeError, PlaywrightError):
            pass
        keyboard = getattr(page, "keyboard", None)
        if keyboard is not None and hasattr(keyboard, "press"):
            for key in ("End", "PageDown", "PageDown"):
                try:
                    await keyboard.press(key)
                    await page.wait_for_timeout(300)
                except (AttributeError, PlaywrightError):
                    pass
        try:
            for _ in range(8):
                await page.mouse.wheel(0, 6000)
                await page.wait_for_timeout(150)
        except (AttributeError, PlaywrightError):
            pass
        try:
            await page.wait_for_timeout(1200)
        except (AttributeError, PlaywrightError):
            await asyncio.sleep(1.2)

    async def _wait_for_publish_completion(self, page: Page, *, timeout_ms: int | None = None) -> None:
        timeout_ms = int(timeout_ms or self.publish_timeout_ms)
        initial_url = str(getattr(page, "url", ""))
        url_task = asyncio.create_task(self._wait_for_url_change(page, initial_url, timeout_ms=timeout_ms))
        success_task = asyncio.create_task(self._wait_for_success_indicator(page, timeout_ms=timeout_ms))
        reset_task = asyncio.create_task(self._wait_for_publish_reset_surface(page, timeout_ms=timeout_ms))
        errors: list[BaseException] = []

        try:
            done, pending = await asyncio.wait({url_task, success_task, reset_task}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                try:
                    await task
                    return
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            for task in pending:
                try:
                    await task
                    return
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)
        finally:
            for task in (url_task, success_task, reset_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(url_task, success_task, reset_task, return_exceptions=True)

        error_text = "; ".join(str(exc) for exc in errors if str(exc))
        raise XiaohongshuPublishVerificationError(
            "Xiaohongshu publish could not be verified"
            + (f": {error_text}" if error_text else "")
        )

    async def _wait_for_url_change(self, page: Page, initial_url: str, *, timeout_ms: int | None = None) -> str:
        timeout_ms = int(timeout_ms or self.publish_timeout_ms)
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1000
        while asyncio.get_running_loop().time() < deadline:
            current_url = str(getattr(page, "url", ""))
            if current_url != initial_url and "/login" not in current_url and "redirectReason=401" not in current_url:
                return current_url
            await asyncio.sleep(0.25)
        raise PlaywrightTimeoutError("Xiaohongshu publish URL did not change in time")

    async def _wait_for_success_indicator(self, page: Page, *, timeout_ms: int | None = None) -> Locator:
        return await self._wait_for_first_visible(
            tuple(page.get_by_text(text) for text in XIAOHONGSHU_PUBLISH_SUCCESS_TEXTS),
            timeout_ms=int(timeout_ms or self.publish_timeout_ms),
            label="xiaohongshu publish success",
        )

    async def _wait_for_publish_reset_surface(self, page: Page, *, timeout_ms: int | None = None) -> None:
        timeout_ms = int(timeout_ms or self.publish_timeout_ms)
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1000
        while asyncio.get_running_loop().time() < deadline:
            try:
                reset_visible = await page.evaluate(
                    """() => {
                      const bodyText = (document.body && document.body.innerText || '').replace(/\\s+/g, '');
                      const hasUploadSurface = bodyText.includes('\\u62d6\\u62fd\\u89c6\\u9891\\u5230\\u6b64\\u6216\\u70b9\\u51fb\\u4e0a\\u4f20')
                        || bodyText.includes('\\u4e0a\\u4f20\\u89c6\\u9891');
                      const hasDraftBox = /\\u8349\\u7a3f\\u7bb1\\(\\d+\\)/.test(bodyText);
                      const stillEditing = bodyText.includes('\\u91cd\\u65b0\\u4e0a\\u4f20')
                        || bodyText.includes('\\u5185\\u5bb9\\u8bbe\\u7f6e')
                        || bodyText.includes('\\u7b14\\u8bb0\\u9884\\u89c8')
                        || bodyText.includes('\\u5c01\\u9762\\u9884\\u89c8');
                      const risky = ['\\u9a8c\\u8bc1\\u7801', '\\u5b89\\u5168\\u9a8c\\u8bc1', '\\u98ce\\u9669', '\\u5ba1\\u6838\\u5f02\\u5e38'];
                      if (risky.some((text) => bodyText.includes(text))) return false;
                      return hasUploadSurface && hasDraftBox && !stillEditing;
                    }"""
                )
                if reset_visible is True:
                    return
            except (AttributeError, PlaywrightError):
                pass
            await asyncio.sleep(0.5)
        raise PlaywrightTimeoutError("Xiaohongshu publish reset surface did not appear in time")

    async def _click_publish_and_confirm(self, page: Page) -> str:
        await self._dismiss_optional_overlays(page)
        await self._scroll_to_publish_options(page)
        clicked_selector = await self._click_publish_submit_button(page)
        await self._click_optional_confirmation_buttons(page)
        return clicked_selector

    async def _dismiss_optional_overlays(self, page: Page) -> None:
        keyboard = getattr(page, "keyboard", None)
        for _ in range(3):
            if keyboard is not None and hasattr(keyboard, "press"):
                try:
                    await keyboard.press("Escape")
                except (AttributeError, PlaywrightError):
                    pass
            try:
                await page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
            except (AttributeError, PlaywrightError):
                pass
            try:
                await page.wait_for_timeout(300)
            except (AttributeError, PlaywrightError):
                await asyncio.sleep(0.3)

    async def _click_publish_submit_button(self, page: Page) -> str:
        if await self._click_fixed_bottom_publish_button(page):
            return "fixed-bottom-publish-button"

        try:
            click_payload = await page.evaluate(
                """() => {
                  const nodes = Array.from(document.querySelectorAll('*'));
                  const normalizedText = (el) => (el.innerText || el.textContent || '').replace(/\\s+/g, '').trim();
                  const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0
                      && style.visibility !== 'hidden'
                      && style.display !== 'none'
                      && style.pointerEvents !== 'none'
                      && rect.bottom > 0
                      && rect.top < window.innerHeight
                      && rect.right > 0
                      && rect.left < window.innerWidth;
                  };
                  const candidates = nodes.filter((el) => {
                    const text = normalizedText(el);
                    if (!visible(el)) return false;
                    if (!/^(.*\\u53d1\\u5e03.*|.*\\u53d1\\u8868.*)$/.test(text)) return false;
                    if (text.includes('\\u53d1\\u5e03\\u7b14\\u8bb0') || text.includes('\\u5b9a\\u65f6\\u53d1\\u5e03')) return false;
                    const rect = el.getBoundingClientRect();
                    if (rect.left < 208) return false;
                    if (rect.top < window.innerHeight * 0.72) return false;
                    if (rect.width < 40 || rect.width > 260 || rect.height < 24 || rect.height > 90) return false;
                    return true;
                  });
                  const submit = candidates.sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    const aText = normalizedText(a);
                    const bText = normalizedText(b);
                    const aExact = (aText === '\\u53d1\\u5e03' || aText === '\\u7acb\\u5373\\u53d1\\u5e03' || aText === '\\u53d1\\u8868') ? 1000 : 0;
                    const bExact = (bText === '\\u53d1\\u5e03' || bText === '\\u7acb\\u5373\\u53d1\\u5e03' || bText === '\\u53d1\\u8868') ? 1000 : 0;
                    const aScore = aExact + ar.top + ar.left * 0.15 - Math.abs(ar.width - 120) * 0.02 - Math.abs(ar.height - 40) * 0.05;
                    const bScore = bExact + br.top + br.left * 0.15 - Math.abs(br.width - 120) * 0.02 - Math.abs(br.height - 40) * 0.05;
                    return bScore - aScore;
                  })[0];
                  if (!submit) return null;
                  submit.scrollIntoView({ block: 'center', inline: 'center' });
                  const rect = submit.getBoundingClientRect();
                  const x = rect.left + rect.width / 2;
                  const y = rect.top + rect.height / 2;
                  const topElement = document.elementFromPoint(x, y);
                  const target = topElement && submit.contains(topElement) ? topElement : submit;
                  const beforeUrl = window.location.href;
                  for (const eventType of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click']) {
                    target.dispatchEvent(new MouseEvent(eventType, { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y }));
                  }
                  if (typeof target.click === 'function') target.click();
                  return {
                    x,
                    y,
                    text: normalizedText(submit),
                    tag: submit.tagName.toLowerCase(),
                    className: String(submit.className || '').slice(0, 160),
                    beforeUrl,
                    afterUrl: window.location.href,
                  };
                }"""
            )
            if isinstance(click_payload, dict) and click_payload.get("x") is not None and click_payload.get("y") is not None:
                try:
                    await page.mouse.click(float(click_payload["x"]), float(click_payload["y"]))
                except (AttributeError, PlaywrightError):
                    pass
                text = str(click_payload.get("text") or "publish")
                return f"dom-submit-button-event:{text}"
        except (AttributeError, PlaywrightError):
            pass

        try:
            clicked = await page.evaluate(
                """() => {
                  const labels = ['发布', '立即发布', '发表'];
                  const nodes = Array.from(document.querySelectorAll('button, [role="button"], a, div, span'));
                  const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none'
                      && style.pointerEvents !== 'none'
                      && rect.bottom > 0 && rect.top < window.innerHeight
                      && rect.right > 0 && rect.left < window.innerWidth;
                  };
                  const normalizedText = (el) => (el.innerText || el.textContent || '').replace(/\\s+/g, '').trim();
                  const candidates = nodes.filter((el) => {
                    const text = normalizedText(el);
                    if (!labels.includes(text) || !visible(el)) return false;
                    const rect = el.getBoundingClientRect();
                    if (rect.left < 208) return false;
                    return rect.top > window.innerHeight * 0.55 || rect.left > window.innerWidth * 0.35;
                  });
                  const submit = candidates.sort((a, b) => {
                    const ar = a.getBoundingClientRect();
                    const br = b.getBoundingClientRect();
                    const as = ar.top + ar.left * 0.15 - Math.abs(ar.width - 120) * 0.02;
                    const bs = br.top + br.left * 0.15 - Math.abs(br.width - 120) * 0.02;
                    return bs - as;
                  })[0];
                  if (!submit) return false;
                  submit.scrollIntoView({ block: 'center', inline: 'center' });
                  submit.click();
                  return true;
                }"""
            )
            if clicked is True:
                return "dom-submit-button"
        except (AttributeError, PlaywrightError):
            pass

        last_error: Exception | None = None
        for label, locator in self._publish_submit_locators(page):
            try:
                target = locator.last if hasattr(locator, "last") else locator.first
                await expect(target).to_be_visible(timeout=1_000)
                await target.click()
                return label
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        try:
            return await self._click_first_available(page, XIAOHONGSHU_PUBLISH_BUTTON_SELECTORS)
        except Exception as exc:  # noqa: BLE001
            raise exc from last_error

    async def _click_fixed_bottom_publish_button(self, page: Page) -> bool:
        try:
            fixed_button = await page.evaluate(
                """() => {
                  const bodyText = (document.body && document.body.innerText || '').replace(/\\s+/g, '');
                  const risky = [
                    '\\u9a8c\\u8bc1\\u7801',
                    '\\u626b\\u7801\\u767b\\u5f55',
                    '\\u8bf7\\u767b\\u5f55',
                    '\\u91cd\\u65b0\\u767b\\u5f55',
                    '\\u5b89\\u5168\\u9a8c\\u8bc1',
                    '\\u8d26\\u53f7\\u5f02\\u5e38',
                    '\\u98ce\\u9669',
                    '\\u5ba1\\u6838\\u5f02\\u5e38'
                  ];
                  if (risky.some((text) => bodyText.includes(text))) return false;
                  const normalizedText = (el) => (el && (el.innerText || el.textContent) || '').replace(/\\s+/g, '').trim();
                  const isPublishText = (text) => {
                    if (!text.includes('\\u53d1\\u5e03') && !text.includes('\\u53d1\\u8868')) return false;
                    if (text.includes('\\u5b9a\\u65f6\\u53d1\\u5e03') || text.includes('\\u53d1\\u5e03\\u7b14\\u8bb0')) return false;
                    return true;
                  };
                  const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0
                      && style.visibility !== 'hidden'
                      && style.display !== 'none'
                      && style.pointerEvents !== 'none'
                      && rect.bottom > 0
                      && rect.top < window.innerHeight
                      && rect.right > 0
                      && rect.left < window.innerWidth;
                  };
                  const bottomCandidates = Array.from(document.querySelectorAll('button, [role="button"], a, div, span'))
                    .filter((el) => visible(el))
                    .map((el) => {
                      const rect = el.getBoundingClientRect();
                      return { el, rect, text: normalizedText(el) };
                    })
                    .filter((item) => {
                      if (!isPublishText(item.text)) return false;
                      if (item.rect.left < 208) return false;
                      if (item.rect.top < window.innerHeight * 0.72) return false;
                      if (item.rect.width < 40 || item.rect.width > 280) return false;
                      if (item.rect.height < 24 || item.rect.height > 96) return false;
                      return true;
                    })
                    .sort((a, b) => {
                      const aExact = (a.text === '\\u53d1\\u5e03' || a.text === '\\u53d1\\u8868') ? 1000 : 0;
                      const bExact = (b.text === '\\u53d1\\u5e03' || b.text === '\\u53d1\\u8868') ? 1000 : 0;
                      const aScore = aExact + a.rect.top - Math.abs((a.rect.left + a.rect.width / 2) - window.innerWidth * 0.515) * 0.05;
                      const bScore = bExact + b.rect.top - Math.abs((b.rect.left + b.rect.width / 2) - window.innerWidth * 0.515) * 0.05;
                      return bScore - aScore;
                    });
                  if (bottomCandidates.length) {
                    const item = bottomCandidates[0];
                    const x = item.rect.left + item.rect.width / 2;
                    const y = item.rect.top + item.rect.height / 2;
                    return { x, y, text: item.text, tag: item.el.tagName.toLowerCase(), source: 'bottom-scan' };
                  }
                  const onPublishEditor = bodyText.includes('\\u53d1\\u5e03\\u7b14\\u8bb0')
                    && (bodyText.includes('\\u89c6\\u9891\\u6587\\u4ef6') || bodyText.includes('\\u91cd\\u65b0\\u4e0a\\u4f20'))
                    && bodyText.includes('\\u516c\\u5f00\\u53ef\\u89c1');
                  if (onPublishEditor) {
                    return {
                      x: Math.round(window.innerWidth * 0.515),
                      y: Math.max(0, window.innerHeight - 44),
                      text: '\\u53d1\\u5e03',
                      tag: 'coordinate',
                      source: 'verified-editor-coordinate'
                    };
                  }
                  const x = Math.round(window.innerWidth * 0.515);
                  const y = Math.max(0, window.innerHeight - 44);
                  const el = document.elementFromPoint(x, y);
                  let node = el;
                  for (let depth = 0; node && depth < 5; depth += 1) {
                    const text = normalizedText(node);
                    if (isPublishText(text)) {
                      return { x, y, text, tag: node.tagName.toLowerCase(), source: 'point-parent' };
                    }
                    node = node.parentElement;
                  }
                  return false;
                }"""
            )
            if not isinstance(fixed_button, dict):
                return False
            if fixed_button.get("x") is None or fixed_button.get("y") is None:
                return False
            await page.mouse.click(float(fixed_button["x"]), float(fixed_button["y"]))
            return True

            safe_to_click = await page.evaluate(
                """() => {
                  const bodyText = (document.body && document.body.innerText || '').replace(/\\s+/g, '');
                  const risky = ['验证码', '扫码登录', '登录', '账号异常', '安全验证', '风险', '审核异常'];
                  if (risky.some((text) => bodyText.includes(text))) return false;
                  const x = Math.round(window.innerWidth * 0.515);
                  const y = Math.max(0, window.innerHeight - 44);
                  const el = document.elementFromPoint(x, y);
                  const text = (el && (el.innerText || el.textContent) || '').replace(/\\s+/g, '');
                  return { x, y, text, tag: el ? el.tagName.toLowerCase() : '' };
                }"""
            )
            if not isinstance(safe_to_click, dict):
                return False
            if safe_to_click.get("x") is None or safe_to_click.get("y") is None:
                return False
            await page.mouse.click(float(safe_to_click["x"]), float(safe_to_click["y"]))
            return True
        except (AttributeError, PlaywrightError):
            return False

    def _publish_submit_locators(self, page: Page) -> tuple[tuple[str, Locator], ...]:
        locators: list[tuple[str, Locator]] = []
        for text in XIAOHONGSHU_PUBLISH_BUTTON_TEXTS:
            locators.append((f"css-button:{text}", page.locator(f"button:has-text('{text}')")))
            locators.append((f"role-button:{text}", page.get_by_role("button", name=text, exact=True)))
            locators.append((f"text:{text}", page.get_by_text(text, exact=True)))
        return tuple(locators)

    async def _click_optional_confirmation_buttons(self, page: Page) -> list[str]:
        clicked: list[str] = []
        deadline = asyncio.get_running_loop().time() + min(12.0, max(2.0, self.action_timeout_ms / 1000))
        while asyncio.get_running_loop().time() < deadline and len(clicked) < 3:
            did_click = False
            for text in XIAOHONGSHU_CONFIRM_BUTTON_TEXTS:
                if text in clicked:
                    continue
                locator = page.get_by_text(text, exact=True).first
                try:
                    await expect(locator).to_be_visible(timeout=500)
                    await locator.click()
                except (AssertionError, PlaywrightError, PlaywrightTimeoutError):
                    continue
                clicked.append(text)
                did_click = True
                try:
                    await page.wait_for_timeout(500)
                except (AttributeError, PlaywrightError):
                    await asyncio.sleep(0.5)
                break
            if not did_click:
                await asyncio.sleep(0.25)
        return clicked

    async def _build_debug_snapshot(self, page: Page, *, auto_click_result: str = "") -> dict[str, Any]:
        try:
            visible_text = await page.evaluate(
                """() => Array.from(document.querySelectorAll('body *'))
                  .filter((el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
                  })
                  .map((el) => (el.innerText || el.textContent || '').trim())
                  .filter(Boolean)
                  .slice(0, 120)
                  .join('\\n')
                """
            )
        except (AttributeError, PlaywrightError):
            visible_text = ""
        try:
            clickable_payload = await page.evaluate(
                """() => {
                  const nodes = Array.from(document.querySelectorAll('button, [role="button"], a, div, span, input'));
                  const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
                  };
                  const clickable = (el) => {
                    const style = window.getComputedStyle(el);
                    return el.tagName === 'BUTTON' || el.tagName === 'A' || el.getAttribute('role') === 'button'
                      || style.cursor === 'pointer' || typeof el.onclick === 'function';
                  };
                  return nodes
                    .filter((el) => visible(el) && clickable(el))
                    .map((el) => {
                      const rect = el.getBoundingClientRect();
                      const text = (el.innerText || el.textContent || el.value || '').trim().replace(/\\s+/g, ' ');
                      return {
                        tag: el.tagName.toLowerCase(),
                        role: el.getAttribute('role') || '',
                        text,
                        className: String(el.className || '').slice(0, 160),
                        x: Math.round(rect.left),
                        y: Math.round(rect.top),
                        w: Math.round(rect.width),
                        h: Math.round(rect.height),
                      };
                    })
                    .filter((item) => item.text)
                    .slice(0, 120);
                }"""
            )
        except (AttributeError, PlaywrightError):
            clickable_payload = []
        try:
            bottom_publish_payload = await page.evaluate(
                """() => Array.from(document.querySelectorAll('*'))
                  .map((el) => {
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);
                    const text = (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ');
                    return {
                      tag: el.tagName.toLowerCase(),
                      text,
                      className: String(el.className || '').slice(0, 160),
                      role: el.getAttribute('role') || '',
                      cursor: style.cursor || '',
                      pointerEvents: style.pointerEvents || '',
                      display: style.display || '',
                      visibility: style.visibility || '',
                      x: Math.round(rect.left),
                      y: Math.round(rect.top),
                      w: Math.round(rect.width),
                      h: Math.round(rect.height),
                    };
                  })
                  .filter((item) => item.w > 0 && item.h > 0 && item.visibility !== 'hidden' && item.display !== 'none')
                  .filter((item) => item.y > window.innerHeight * 0.68)
                  .filter((item) => item.text.includes('\\u53d1') || item.text.includes('\\u8868') || item.className.includes('btn'))
                  .slice(0, 80)
                """
            )
        except (AttributeError, PlaywrightError):
            bottom_publish_payload = []
        try:
            scrollable_payload = await page.evaluate(
                """() => Array.from(document.querySelectorAll('*'))
                  .map((el) => {
                    const rect = el.getBoundingClientRect();
                    return {
                      tag: el.tagName.toLowerCase(),
                      className: String(el.className || '').slice(0, 120),
                      text: (el.innerText || el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 80),
                      x: Math.round(rect.left),
                      y: Math.round(rect.top),
                      w: Math.round(rect.width),
                      h: Math.round(rect.height),
                      scrollTop: Math.round(el.scrollTop || 0),
                      clientHeight: Math.round(el.clientHeight || 0),
                      scrollHeight: Math.round(el.scrollHeight || 0),
                    };
                  })
                  .filter((item) => item.scrollHeight > item.clientHeight + 8)
                  .sort((a, b) => (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight))
                  .slice(0, 20)
                """
            )
        except (AttributeError, PlaywrightError):
            scrollable_payload = []
        clickable_items = clickable_payload if isinstance(clickable_payload, list) else []
        scrollable_items = scrollable_payload if isinstance(scrollable_payload, list) else []
        bottom_publish_items = bottom_publish_payload if isinstance(bottom_publish_payload, list) else []
        publish_candidates = [
            item
            for item in clickable_items
            if str(item.get("text") or "").strip() in set(XIAOHONGSHU_PUBLISH_BUTTON_TEXTS)
        ][:20]
        screenshot_path = await self._capture_debug_screenshot(page)
        return {
            "url": str(getattr(page, "url", "")),
            "visible_text": str(visible_text or "")[:4000],
            "clickable_items": clickable_items[:60],
            "publish_candidates": publish_candidates,
            "bottom_publish_items": bottom_publish_items[:80],
            "scrollable_items": scrollable_items,
            "screenshot_path": str(screenshot_path) if screenshot_path is not None else "",
            "auto_click_result": auto_click_result,
        }

    async def _capture_debug_screenshot(self, page: Page) -> Path | None:
        if not hasattr(page, "screenshot"):
            return None
        try:
            logs_dir = Path(get_settings().logs_dir).expanduser().resolve() / "xiaohongshu_debug"
            logs_dir.mkdir(parents=True, exist_ok=True)
            account_id = re.sub(r"[^0-9A-Za-z_-]+", "_", str(getattr(self.account_data, "id", "unknown")))
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
            screenshot_path = logs_dir / f"xhs_account_{account_id}_{stamp}.png"
            await asyncio.wait_for(page.screenshot(path=str(screenshot_path), full_page=True), timeout=5)
            return screenshot_path
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Xiaohongshu debug screenshot capture skipped: %s", exc)
            return None

    async def _mark_task_published_after_manual(self, task_id: int, session_factory: SessionFactory) -> None:
        def _mark() -> None:
            with session_factory() as db:
                task = db.get(LocalTask, task_id)
                if task is None:
                    return
                task.status = LOCAL_TASK_STATUS_PUBLISHED
                task.published_at = datetime.now(timezone.utc)
                task.failure_reason = None
                db.commit()

        await asyncio.to_thread(_mark)

    async def _mark_task_failed_after_manual(self, task_id: int, exc: Exception, session_factory: SessionFactory) -> None:
        def _mark() -> None:
            with session_factory() as db:
                task = db.get(LocalTask, task_id)
                if task is None:
                    return
                task.status = LOCAL_TASK_STATUS_FAILED
                task.failure_reason = str(exc)[:2000] or "Manual Xiaohongshu publish verification failed"
                db.commit()

        await asyncio.to_thread(_mark)

    def _resolve_task_session_factory(self, task: LocalTask) -> SessionFactory:
        if getattr(task, "license_id", None) is not None:
            return get_session_factory_for_license(task.license_id)
        if self.session_factory is not None:
            return self.session_factory
        return resolve_session

    async def _location_selected(self, page: Page, poi_name: str) -> bool:
        normalized = poi_name.strip()
        if not normalized:
            return False

        candidates = (
            page.get_by_text(normalized),
            page.locator(f"text={normalized}"),
        )
        for locator in candidates:
            try:
                await expect(locator.first).to_be_visible(timeout=2_000)
                return True
            except PlaywrightTimeoutError:
                continue
        return False

    async def _read_location_suggestion_texts(self, page: Page, poi_name: str) -> list[str]:
        candidates = (
            page.locator("[role='listbox'] [role='option']"),
            page.locator("[role='option']"),
            page.locator("[class*='location'] [role='option']"),
        )
        for locator in candidates:
            texts = await self._read_locator_texts(locator)
            if texts:
                return texts
        return [poi_name]

    async def _read_locator_texts(self, locator: Locator) -> list[str]:
        raw_texts: list[str] = []
        try:
            await expect(locator.first).to_be_visible(timeout=self.action_timeout_ms)
        except PlaywrightTimeoutError:
            return []

        try:
            raw_texts = list(await locator.all_inner_texts())
        except (AttributeError, TypeError, PlaywrightError):
            try:
                raw_texts = [await locator.first.inner_text()]
            except (AttributeError, TypeError, PlaywrightError):
                fallback_name = str(getattr(locator, "name", "") or "").strip()
                raw_texts = [fallback_name] if fallback_name and not _looks_like_selector_text(fallback_name) else []

        normalized: list[str] = []
        for raw_text in raw_texts:
            for line in str(raw_text or "").splitlines():
                text = line.strip()
                if text:
                    normalized.append(text)
        return normalized

    async def _wait_for_first_visible(self, candidates: Sequence[Locator], *, timeout_ms: int, label: str) -> Locator:
        last_error: Exception | None = None
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1000
        while asyncio.get_running_loop().time() < deadline:
            for locator in candidates:
                try:
                    await expect(locator.first).to_be_visible(timeout=750)
                    return locator.first
                except (AssertionError, PlaywrightTimeoutError) as exc:
                    last_error = exc
            await asyncio.sleep(0.25)
        raise XiaohongshuPublishError(f"Timeout locating {label}") from last_error

    async def _click_first_available(self, page: Page, selectors: Sequence[str]) -> str:
        last_error: Exception | None = None
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                await expect(locator).to_be_visible(timeout=1_000)
                await locator.click()
                return selector
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        if last_error is not None:
            raise last_error
        raise XiaohongshuPublishError(f"No clickable element found for selectors: {selectors}")

    def _compose_description(self, task: LocalTask) -> str:
        body = str(task.fission_text or "").strip()
        tags = getattr(task, "local_tags", "")
        if isinstance(tags, list):
            tags = " ".join(str(item).strip() for item in tags if str(item).strip())
        tags_text = str(tags or "").strip()
        return f"{body}\n{tags_text}".strip()

    def _compose_title(self, task: LocalTask) -> str:
        body = str(task.fission_text or "").strip()
        first_line = next((line.strip() for line in body.splitlines() if line.strip()), "")
        title = first_line or str(task.target_poi_name or task.target_poi_id or "").strip() or "同城探店"
        return title[:20]

    async def _register_manual_action(
        self,
        *,
        task: LocalTask,
        page: Page,
        context: Any,
        task_session_factory: SessionFactory,
    ) -> None:
        async def _finalize_manual_session() -> None:
            try:
                await self._wait_for_publish_completion(page)
                await self._mark_task_published_after_manual(task.id, task_session_factory)
            finally:
                await self.browser_manager.close_context(context)

        async def _handle_manual_finalize_error(error: Exception) -> None:
            await self._mark_task_failed_after_manual(task.id, error, task_session_factory)
            await self.browser_manager.close_context(context)

        await manual_action_hub.register(
            task_id=task.id,
            account_id=getattr(self.account_data, "id"),
            finalize=_finalize_manual_session,
            on_finalize_error=_handle_manual_finalize_error,
        )

    def _is_target_closed_error(self, exc: Exception) -> bool:
        error_name = exc.__class__.__name__
        return error_name in {"TargetClosedError", "BrowserClosedError"} or (
            "Target page, context or browser has been closed" in str(exc)
        )

    def _is_profile_reset_error(self, exc: Exception) -> bool:
        return "账号本地环境已重置" in str(exc)


def _looks_like_selector_text(value: str) -> bool:
    return any(marker in value for marker in ("[", "]", "=", ":has", "text="))
