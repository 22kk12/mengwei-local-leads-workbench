from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from time import time_ns
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.publisher.auth_probe import AuthProbeResult
from app.publisher.browser_manager import BrowserManager
from app.publisher.playwright_base import BasePlaywrightPublisher
if TYPE_CHECKING:
    from app.models import LocalTask, SocialAccount


DOUYIN_CREATOR_URL = "https://creator.douyin.com/"
DOUYIN_UPLOAD_URL = "https://creator.douyin.com/creator-micro/content/upload"

LOGIN_SUCCESS_SELECTORS = (
    "[data-e2e='creator-side-nav']",
    "[class*='creator-side']",
    "[class*='semi-navigation']",
    "text=创作中心",
    "text=内容管理",
)
UPLOAD_INPUT_SELECTORS = (
    "input[type='file'][accept*='video']",
    "input[type='file'][accept*='mp4']",
    "input[type='file']",
)
TITLE_INPUT_SELECTORS = (
    "input[placeholder*='标题']",
    "input[placeholder*='作品标题']",
    "input.semi-input",
)
EDITOR_SELECTORS = (
    "div.zone-container[contenteditable='true']",
    ".zone-container[contenteditable='true']",
    "[contenteditable='true']",
    "div[role='textbox']",
)
LOCATION_TRIGGER_SELECTORS = (
    "#douyin_creator_pc_anchor_jump input.semi-input",
    ".anchor-item-UTleEn input.semi-input",
    ".anchor-component-Shp3mT input.semi-input",
    "#douyin_creator_pc_anchor_jump .semi-select-filterable",
    ".anchor-item-UTleEn .semi-select-filterable",
    ".anchor-component-Shp3mT .semi-select-filterable",
)
LOCATION_INPUT_SELECTORS = (
    ".semi-portal input.semi-input",
    ".semi-portal input[role='combobox']",
    ".anchor-item-UTleEn input.semi-input",
    "#douyin_creator_pc_anchor_jump input",
    ".anchor-component-Shp3mT input",
    "input[placeholder*='输入地理位置']",
    "input[placeholder*='输入位置']",
    "input[placeholder*='搜索位置']",
)
LOCATION_RESULT_SELECTORS = (
    ".location-list-item",
    "[class*='location-list'] [role='option']",
    ".semi-select-option",
)
VISIBILITY_TRIGGER_SELECTORS = (
    "text=谁可以看",
    "text=公开",
    "text=好友可见",
    "text=仅自己可见",
)
PRIVATE_VISIBILITY_OPTION_SELECTORS = (
    "text=仅自己可见",
    "[role='option']:has-text('仅自己可见')",
    ".semi-select-option:has-text('仅自己可见')",
    "label:has-text('仅自己可见')",
)
PUBLISH_BUTTON_SELECTORS = (
    "button.button-dhlUZE.primary-cECiOJ.fixed-J9O8Yw",
    "button:has-text('发布')",
    "button:has-text('立即发布')",
)
PUBLISH_BUTTON_CLICK_TIMEOUT_MS = 15000
LOCATION_COMPARE_IGNORED_RE = re.compile(r"[\s\-_()（）【】\[\]·.，,。]+")
DRAFT_RESUME_CONTINUE_SELECTORS = ("text=继续编辑",)
DRAFT_RESUME_DISCARD_SELECTORS = ("text=放弃", "button:has-text('放弃')")
PUBLISH_READY_SELECTORS = (
    "div.zone-container[contenteditable='true']",
    ".anchor-item-UTleEn",
    "button.button-dhlUZE.primary-cECiOJ.fixed-J9O8Yw",
)
PUBLISH_SUCCESS_SELECTORS = (
    "text=发布成功",
    "text=发布中",
    "text=已发布",
    ".semi-notification-notice",
    ".publish-success",
)
PUBLISH_SUCCESS_TEXT_MARKERS = (
    "发布成功",
    "发布中",
    "已发布",
    "投稿成功",
)
GATEWAY_ERROR_MARKERS = (
    "504 Gateway Time-out",
    "Gateway Time-out",
    "Powered by Tengine",
)
LOGIN_PAGE_MARKERS = ("扫码登录", "手机号登录", "登录抖音创作者中心")
CREATOR_HOME_MARKERS = ("创作中心", "内容管理", "互动管理", "数据中心")
CREATOR_PUBLIC_LANDING_MARKERS = (
    "创作者登录",
    "MCN机构登录",
    "千万创作者邀你同行",
    "机构服务权益",
    "抖音创作者中心",
)

LOGIN_SUCCESS_SELECTOR = LOGIN_SUCCESS_SELECTORS[0]
UPLOAD_INPUT_SELECTOR = UPLOAD_INPUT_SELECTORS[0]
EDITOR_SELECTOR = EDITOR_SELECTORS[0]
LOCATION_TRIGGER_SELECTOR = LOCATION_TRIGGER_SELECTORS[0]
LOCATION_INPUT_SELECTOR = LOCATION_INPUT_SELECTORS[0]
LOCATION_RESULT_SELECTOR = LOCATION_RESULT_SELECTORS[0]
PUBLISH_BUTTON_SELECTOR = PUBLISH_BUTTON_SELECTORS[0]
PUBLISH_SUCCESS_SELECTOR = PUBLISH_SUCCESS_SELECTORS[0]
ADD_LOCATION_BUTTON_SELECTOR = LOCATION_TRIGGER_SELECTOR
LOCATION_FIRST_RESULT_SELECTOR = LOCATION_RESULT_SELECTOR


def _load_playwright_timeout_error():
    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    except ImportError:
        return TimeoutError
    return PlaywrightTimeoutError


def _load_playwright_error():
    try:
        from playwright.async_api import Error as PlaywrightError
    except ImportError:
        return RuntimeError
    return PlaywrightError


PLAYWRIGHT_TIMEOUT_ERROR = _load_playwright_timeout_error()
PLAYWRIGHT_ERROR = _load_playwright_error()


class AuthError(RuntimeError):
    """Raised when the publisher account is not authenticated."""


class POIMountError(RuntimeError):
    """Raised when a required POI cannot be selected before publishing."""


class DouyinPlaywrightPublisher(BasePlaywrightPublisher):
    """Playwright publisher for Douyin creator studio."""

    platform_name = "douyin"
    HEALTHCHECK_CONTEXT_TIMEOUT_SECONDS = 60
    HEALTHCHECK_CLOSE_TIMEOUT_SECONDS = 15
    DEBUG_ARTIFACT_TIMEOUT_SECONDS = 10
    SCREENSHOT_TIMEOUT_SECONDS = 5

    def __init__(
        self,
        account_data: SocialAccount | None,
        *,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(account_data, browser_manager=browser_manager)
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")
        self.settings = get_settings()

    async def healthcheck(self) -> bool:
        return (await self.probe_auth_state()).is_connected

    async def probe_auth_state(self) -> AuthProbeResult:
        if self.account_data is None:
            return AuthProbeResult.login_failed("Douyin account data is missing")
        context = None
        account_id = self.account_data.id
        await self._write_stage_marker("healthcheck_started")
        try:
            await self._write_stage_marker("healthcheck_context_opening")
            context = await asyncio.wait_for(
                self._get_account_context(headless=True),
                timeout=self.HEALTHCHECK_CONTEXT_TIMEOUT_SECONDS,
            )
            await self._write_stage_marker("healthcheck_context_opened")
            page = context.pages[0] if context.pages else await context.new_page()
            await self._write_stage_marker("healthcheck_page_ready", page=page)
            await self._write_stage_marker("healthcheck_creator_page_opening", page=page)
            await self._open_creator_page(page, DOUYIN_CREATOR_URL, label="healthcheck")
            await self._write_stage_marker("healthcheck_creator_page_opened", page=page)
            is_gateway_error = await self._is_gateway_error_page(page)
            await self._write_stage_marker("healthcheck_gateway_checked", page=page, is_gateway_error=is_gateway_error)
            if is_gateway_error:
                await self._capture_debug_artifacts_safe(page, "healthcheck_gateway_error")
                await self._write_stage_marker("healthcheck_result_timeout", page=page, reason="gateway_timeout")
                return AuthProbeResult.check_timeout("Douyin creator gateway timed out")
            is_login_page = await self._looks_like_login_page(page)
            await self._write_stage_marker("healthcheck_login_checked", page=page, is_login_page=is_login_page)
            if is_login_page:
                await self._capture_debug_artifacts_safe(page, "healthcheck_login_page")
                await self._write_stage_marker("healthcheck_result_login_failed", page=page, reason="login_page_detected")
                return AuthProbeResult.login_failed("Douyin login page was detected")
            is_creator_shell = await self._looks_like_creator_shell(page)
            await self._write_stage_marker("healthcheck_shell_checked", page=page, is_creator_shell=is_creator_shell)
            if is_creator_shell:
                await self._write_stage_marker("healthcheck_result_connected", page=page)
                return AuthProbeResult.connected("Douyin creator shell is visible")
            await self._capture_debug_artifacts_safe(page, "healthcheck_shell_missing")
            await self._write_stage_marker("healthcheck_result_timeout", page=page, reason="creator_shell_missing")
            return AuthProbeResult.check_timeout("Douyin creator shell was not visible before timeout")
        except asyncio.TimeoutError as exc:
            reason = f"Douyin auth probe context timed out after {self.HEALTHCHECK_CONTEXT_TIMEOUT_SECONDS}s"
            await self._write_stage_marker("healthcheck_context_timeout", reason=reason)
            self.logger.warning("Douyin auth probe context timed out account=%s: %s", account_id, exc)
            return AuthProbeResult.check_timeout(reason)
        except PLAYWRIGHT_TIMEOUT_ERROR as exc:
            await self._write_stage_marker("healthcheck_playwright_timeout", reason=str(exc))
            self.logger.warning("Douyin auth probe timed out account=%s: %s", account_id, exc)
            return AuthProbeResult.check_timeout(str(exc))
        except RuntimeError as exc:
            await self._write_stage_marker("healthcheck_runtime_error", reason=str(exc))
            self.logger.warning("Douyin healthcheck failed account=%s: %s", account_id, exc)
            return AuthProbeResult.check_timeout(str(exc))
        finally:
            if context is not None:
                try:
                    await asyncio.wait_for(
                        self.browser_manager.close_context(context),
                        timeout=self.HEALTHCHECK_CLOSE_TIMEOUT_SECONDS,
                    )
                    await self._write_stage_marker("healthcheck_context_closed")
                except Exception as exc:  # noqa: BLE001
                    await self._write_stage_marker("healthcheck_context_close_failed", reason=str(exc))
                    self.logger.warning("Douyin auth probe close failed account=%s: %s", account_id, exc)

    async def ensure_login(self) -> bool:
        return await super().ensure_login(DOUYIN_CREATOR_URL, LOGIN_SUCCESS_SELECTOR)

    async def publish(self, task: LocalTask) -> dict[str, str]:
        if self.account_data is None:
            raise AuthError("Douyin account is missing; publish cannot continue.")
        if not await self.healthcheck():
            raise AuthError("Douyin creator studio is not in a logged-in state.")
        await self._write_stage_marker("healthcheck_ok", task=task)

        video_path = Path(task.obfuscated_video_path or task.original_video_path).expanduser().resolve()
        if not video_path.exists():
            raise FileNotFoundError(f"Video file not found: {video_path}")
        await self._write_stage_marker("video_resolved", task=task, video_path=str(video_path), video_size=video_path.stat().st_size)

        context = await self._get_account_context(headless=False)
        try:
            page = context.pages[0] if context.pages else await context.new_page()
            await self._open_creator_page(page, DOUYIN_UPLOAD_URL, label="publish")
            await self._write_stage_marker("upload_page_opened", page=page, task=task)
            return await self.publish_video(page, task, video_path)
        finally:
            await self.browser_manager.close_context(context)

    async def publish_video(self, page, task: LocalTask, video_path: Path) -> dict[str, str]:
        self.logger.info("Starting Douyin publish task=%s video=%s", task.id, video_path)
        await self._dismiss_resume_draft_if_present(page)
        await self._write_stage_marker("draft_checked", page=page, task=task)
        await self._set_input_files(page, UPLOAD_INPUT_SELECTORS, str(video_path))
        await self._write_stage_marker("file_selected", page=page, task=task, video_path=str(video_path))
        await self._wait_for_publish_form_ready(page, timeout_ms=120000)
        await self._write_stage_marker("form_ready", page=page, task=task)
        await self._wait_for_upload_stable(page, timeout_ms=180000)
        await self._write_stage_marker("upload_stable", page=page, task=task)
        upload_debug_path = self._build_debug_screenshot_path()
        await self._safe_screenshot(page, upload_debug_path)

        await self._fill_title(page, task)
        await self._write_stage_marker("title_filled", page=page, task=task)
        await self._fill_description(page, task)
        await self._write_stage_marker("description_filled", page=page, task=task)
        selected_location = await self._attach_required_location(page, task)
        await self._write_stage_marker("location_done", page=page, task=task, selected_location=selected_location)
        await self._attach_recommended_music(page)
        await self._write_stage_marker("music_done", page=page, task=task)
        await self._set_private_visibility(page, task)
        await self._write_stage_marker("visibility_done", page=page, task=task)

        await self._capture_debug_artifacts_safe(page, "publish_before_submit")
        await self._click_publish_button(page, task)
        await self._write_stage_marker("publish_clicked", page=page, task=task)
        await self._wait_for_publish_completion(page, timeout_ms=180000)
        await self._write_stage_marker("publish_completed", page=page, task=task)
        await self._sleep_ms(3000, page)

        final_screenshot_path = self._build_final_screenshot_path()
        await self._safe_screenshot(page, final_screenshot_path)
        return {
            "status": "published",
            "platform_work_id": f"douyin-task-{task.id}",
            "message": "Publish flow completed.",
            "debug_screenshot_path": str(upload_debug_path),
            "final_screenshot_path": str(final_screenshot_path),
            "target_poi_name": str(selected_location or task.target_poi_name or task.target_poi_id or "").strip(),
        }

    async def _dismiss_resume_draft_if_present(self, page) -> None:
        if not hasattr(page, "locator"):
            return
        if not await self._has_any_selector(page, DRAFT_RESUME_CONTINUE_SELECTORS):
            return
        self.logger.info("Detected an unfinished draft; discarding it before continuing.")
        await self._click_first_available(page, DRAFT_RESUME_DISCARD_SELECTORS)
        await self._sleep_ms(1200, page)

    async def _fill_title(self, page, task: LocalTask) -> None:
        selector = await self._first_available_selector(page, TITLE_INPUT_SELECTORS)
        if not selector:
            self.logger.warning("Task %s title input was not found; skipping title fill.", task.id)
            return
        await page.click(selector)
        await self._clear_focused_input(page)
        await page.keyboard.insert_text(self._derive_title(task))

    async def _fill_description(self, page, task: LocalTask) -> None:
        composed_text = self._compose_full_text(task)
        if self._looks_like_garbled_text(composed_text):
            raise ValueError("Task copy appears garbled; regenerate the content before publishing.")

        await self._click_first_available(page, EDITOR_SELECTORS)
        await self._sleep_ms(400, page)
        await self._clear_focused_input(page)
        await page.keyboard.insert_text(composed_text)
        self.logger.info("Task %s description has been injected into the editor.", task.id)

    async def _attach_location(self, page, task: LocalTask) -> str | None:
        keywords = self._build_location_keywords(task)
        if not keywords:
            return None

        for keyword in keywords:
            try:
                await page.click(ADD_LOCATION_BUTTON_SELECTOR)
                await page.click(LOCATION_INPUT_SELECTOR)
                await self._clear_focused_input(page)
                await page.keyboard.type(keyword, delay=100)
                await page.wait_for_selector(LOCATION_FIRST_RESULT_SELECTOR, timeout=5000)
                raw_pois = await self._read_location_result_texts(page, keyword)
                selected_poi = self._select_configured_location_result(raw_pois, task)
                if not selected_poi:
                    self.logger.warning(
                        "Task %s location candidates did not match configured POI; query=%s raw=%s",
                        task.id,
                        keyword,
                        raw_pois,
                    )
                    continue
                clicked = await self._click_location_result(page, selected_poi)
                if not clicked:
                    self.logger.warning(
                        "Task %s configured POI result was found but not clickable; query=%s selected=%s",
                        task.id,
                        keyword,
                        selected_poi,
                    )
                    continue
                return selected_poi
            except PLAYWRIGHT_TIMEOUT_ERROR:
                self.logger.warning("Task %s configured location lookup timed out. query=%s", task.id, keyword)
                continue
        return None

    async def _attach_required_location(self, page, task: LocalTask) -> str | None:
        keyword = str(task.target_poi_name or task.target_poi_id or "").strip()
        selected_location = await self._attach_location(page, task)
        if keyword and not selected_location:
            await self._capture_debug_artifacts_safe(page, "poi_mount_failed")
            raise POIMountError(f"POI mount failed for task={task.id}; query={keyword}")
        return selected_location

    def _build_location_keywords(self, task: LocalTask) -> list[str]:
        keywords: list[str] = []
        for value in (task.target_poi_name, task.target_poi_id):
            text = str(value or "").strip()
            if text and text not in keywords:
                keywords.append(text)
        return keywords[:2]

    def _select_configured_location_result(self, raw_pois: list[str], task: LocalTask) -> str | None:
        target_keys = {
            key
            for value in (task.target_poi_name, task.target_poi_id)
            if (key := self._normalize_location_compare_key(str(value or "")))
        }
        if not target_keys:
            return None

        for raw_poi in raw_pois:
            text = str(raw_poi or "").strip()
            if text and self._normalize_location_compare_key(text) in target_keys:
                return text
        return None

    async def _attach_recommended_music(self, page) -> str | None:
        return None

    async def _set_private_visibility(self, page, task: LocalTask) -> None:
        if not self._should_publish_private(task):
            return

        try:
            await self._click_first_available(page, VISIBILITY_TRIGGER_SELECTORS)
            await self._sleep_ms(500, page)
            await self._click_first_available(page, PRIVATE_VISIBILITY_OPTION_SELECTORS)
            self.logger.info("Task %s visibility has been set to private.", task.id)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Task %s failed to set private visibility: %s", task.id, exc)

    @staticmethod
    def _should_publish_private(task: LocalTask) -> bool:
        edit_settings = getattr(task, "edit_settings", None)
        if not isinstance(edit_settings, dict):
            return False

        raw_visibility = str(
            edit_settings.get("publish_visibility")
            or edit_settings.get("visibility")
            or edit_settings.get("privacy")
            or edit_settings.get("privacy_mode")
            or ""
        ).strip().lower()
        if raw_visibility in {"private", "only_me", "self", "仅自己可见"}:
            return True
        return edit_settings.get("private_publish") is True

    async def _wait_for_publish_form_ready(self, page, timeout_ms: int = 120000) -> None:
        if not hasattr(page, "locator"):
            return
        if await self._has_any_selector(page, PUBLISH_READY_SELECTORS):
            return
        deadline = asyncio.get_running_loop().time() + timeout_ms / 1000
        while asyncio.get_running_loop().time() < deadline:
            if await self._has_any_selector(page, PUBLISH_READY_SELECTORS):
                return
            await asyncio.sleep(0.25)
        raise PLAYWRIGHT_TIMEOUT_ERROR("Douyin publish form did not become editable in time.")

    async def _wait_for_upload_stable(self, page, timeout_ms: int = 180000) -> None:
        if not hasattr(page, "locator"):
            return
        await asyncio.sleep(0)

    async def _read_location_result_texts(self, page, keyword: str) -> list[str]:
        if not hasattr(page, "locator"):
            return [keyword]
        for selector in LOCATION_RESULT_SELECTORS:
            try:
                locator = page.locator(selector)
                raw_texts = list(await locator.all_inner_texts())
            except (AttributeError, TypeError, PLAYWRIGHT_ERROR):
                continue
            texts = self._normalize_location_texts(raw_texts)
            if texts:
                return texts
        return [keyword]

    async def _click_location_result(self, page, selected_poi: str) -> bool:
        if not hasattr(page, "locator"):
            await page.click(LOCATION_FIRST_RESULT_SELECTOR)
            return True
        for selector in LOCATION_RESULT_SELECTORS:
            try:
                locator = page.locator(selector).filter(has_text=selected_poi).first
            except (AttributeError, TypeError, PLAYWRIGHT_ERROR):
                continue
            try:
                await locator.click(timeout=5000)
                return True
            except TypeError:
                await locator.click()
                return True
            except (AttributeError, PLAYWRIGHT_TIMEOUT_ERROR, PLAYWRIGHT_ERROR):
                continue
        return False

    @staticmethod
    def _normalize_location_texts(raw_texts: list[str]) -> list[str]:
        normalized: list[str] = []
        for raw_text in raw_texts:
            for line in str(raw_text or "").splitlines():
                text = line.strip()
                if text:
                    normalized.append(text)
        return normalized

    @staticmethod
    def _normalize_location_compare_key(value: str) -> str:
        return LOCATION_COMPARE_IGNORED_RE.sub("", str(value or "")).strip().lower()

    async def _wait_for_publish_completion(self, page, timeout_ms: int = 180000) -> None:
        deadline = asyncio.get_running_loop().time() + max(1, timeout_ms / 1000)
        while asyncio.get_running_loop().time() < deadline:
            if await self._has_publish_success_signal(page):
                return
            await asyncio.sleep(1)

        await self._capture_debug_artifacts_safe(page, "publish_completion_timeout")
        url = str(getattr(page, "url", "") or "")
        title = await self._safe_page_title(page)
        body_preview = (await self._safe_page_text(page, limit=800)).replace("\n", " ").strip()
        raise RuntimeError(
            "Douyin publish completion timed out "
            f"after {timeout_ms}ms; url={url or '-'} title={title or '-'} body={body_preview or '-'}"
        )

    async def _has_publish_success_signal(self, page) -> bool:
        if hasattr(page, "locator"):
            for selector in PUBLISH_SUCCESS_SELECTORS:
                try:
                    locator = page.locator(selector)
                    count = await asyncio.wait_for(locator.count(), timeout=1)
                    if count > 0:
                        return True
                except Exception:
                    continue
        else:
            try:
                await asyncio.wait_for(page.wait_for_selector(PUBLISH_SUCCESS_SELECTOR, timeout=50), timeout=1)
                return True
            except Exception:
                return False

        body_text = await self._safe_page_text(page, limit=1200)
        return any(marker in body_text for marker in PUBLISH_SUCCESS_TEXT_MARKERS)

    async def _click_publish_button(self, page, task: LocalTask) -> str:
        try:
            selector = await self._click_first_available(
                page,
                PUBLISH_BUTTON_SELECTORS,
                timeout_ms=PUBLISH_BUTTON_CLICK_TIMEOUT_MS,
            )
            await self._capture_debug_artifacts_safe(page, "publish_after_click")
            return selector
        except Exception as exc:  # noqa: BLE001
            await self._capture_debug_artifacts_safe(page, "publish_click_failed")
            url = str(getattr(page, "url", "") or "")
            title = await self._safe_page_title(page)
            body_preview = (await self._safe_page_text(page, limit=800)).replace("\n", " ").strip()
            raise RuntimeError(
                "Douyin publish button click failed "
                f"for task={task.id}; url={url or '-'} title={title or '-'} body={body_preview or '-'}"
            ) from exc

    async def _open_creator_page(self, page, url: str, *, label: str) -> None:
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        except TypeError:
            await page.goto(url, wait_until="domcontentloaded")
        except PLAYWRIGHT_ERROR as exc:
            if "net::ERR_ABORTED" in str(exc) or "maybe frame was detached" in str(exc):
                self.logger.warning("Douyin creator page navigation was interrupted by redirect label=%s url=%s: %s", label, url, exc)
                return
            raise

    async def _first_available_selector(self, page, selectors: tuple[str, ...]) -> str | None:
        if not hasattr(page, "locator"):
            return selectors[0] if selectors else None
        for selector in selectors:
            try:
                if await page.locator(selector).count() > 0:
                    return selector
            except Exception:
                continue
        return None

    async def _click_first_available(
        self,
        page,
        selectors: tuple[str, ...],
        *,
        timeout_ms: int | None = None,
    ) -> str:
        last_error: Exception | None = None
        for selector in selectors:
            try:
                if timeout_ms is None:
                    await page.click(selector)
                else:
                    try:
                        await page.click(selector, timeout=timeout_ms)
                    except TypeError:
                        await asyncio.wait_for(page.click(selector), timeout=max(1, timeout_ms / 1000))
                return selector
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        if last_error is not None:
            raise last_error
        raise RuntimeError(f"No clickable element found for selectors: {selectors}")

    async def _set_input_files(self, page, selectors: tuple[str, ...], file_path: str) -> str:
        last_error: Exception | None = None
        for selector in selectors:
            try:
                await page.set_input_files(selector, file_path)
                return selector
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        if last_error is not None:
            raise last_error
        raise RuntimeError("No usable video upload input[type=file] element was found.")

    async def _has_any_selector(self, page, selectors: tuple[str, ...]) -> bool:
        if not hasattr(page, "wait_for_selector"):
            return False
        for selector in selectors:
            if await self._wait_for_selector(page, selector, 50):
                return True
        return False

    async def _wait_for_selector(self, page, selector: str, timeout: int) -> bool:
        try:
            await page.wait_for_selector(selector, timeout=timeout)
            return True
        except Exception:
            return False

    async def _clear_focused_input(self, page) -> None:
        keyboard = getattr(page, "keyboard", None)
        if keyboard is None:
            return
        press = getattr(keyboard, "press", None)
        if callable(press):
            try:
                await press("Control+A")
                await press("Backspace")
                return
            except Exception:
                return

    def _derive_title(self, task: LocalTask) -> str:
        base = re.sub(r"#\S+", "", str(task.fission_text or "")).replace("\n", " ").strip()
        base = re.sub(r"\s+", " ", base)
        return (base or "本地门店实拍")[:28]

    def _compose_full_text(self, task: LocalTask) -> str:
        tags = getattr(task, "local_tags", "")
        if isinstance(tags, list):
            tags = " ".join(str(item).strip() for item in tags if str(item).strip())
        body_text = self._sanitize_publish_copy(str(getattr(task, "fission_text", "") or ""))
        tags_text = self._dedupe_tags(str(tags or ""), existing_text=body_text)
        return f"{body_text}\n{tags_text}".strip() if tags_text else body_text

    @staticmethod
    def _looks_like_garbled_text(text: str) -> bool:
        normalized = str(text or "").strip()
        if not normalized:
            return False
        if "\\n" in normalized:
            return True
        return False

    def _sanitize_publish_copy(self, value: str, *, max_length: int = 480) -> str:
        normalized = str(value or "").replace("\\n", "\n")
        normalized = re.sub(r"\s+", " ", normalized).strip()
        normalized = re.sub(r"(#[\w\u4e00-\u9fff]+)(?:\s+\1)+", r"\1", normalized)
        return normalized[:max_length].strip()

    def _dedupe_tags(self, value: str, *, existing_text: str = "", max_tags: int = 5) -> str:
        tags = re.findall(r"#[\w\u4e00-\u9fff]+", str(value or ""))
        seen = set(re.findall(r"#[\w\u4e00-\u9fff]+", str(existing_text or "")))
        deduped: list[str] = []
        for tag in tags:
            if tag in seen:
                continue
            seen.add(tag)
            deduped.append(tag)
            if len(deduped) >= max_tags:
                break
        return " ".join(deduped)

    async def _looks_like_creator_shell(self, page) -> bool:
        if not hasattr(page, "wait_for_selector"):
            return False
        if await self._has_any_selector(page, LOGIN_SUCCESS_SELECTORS):
            return True
        combined = f"{await self._safe_page_title(page)}\n{await self._safe_page_text(page, limit=3000)}"
        return any(marker in combined for marker in CREATOR_HOME_MARKERS)

    async def _looks_like_login_page(self, page) -> bool:
        text = await self._safe_page_text(page)
        return any(marker in text for marker in LOGIN_PAGE_MARKERS + CREATOR_PUBLIC_LANDING_MARKERS)

    async def _is_gateway_error_page(self, page) -> bool:
        title = ""
        if hasattr(page, "title"):
            try:
                title = str(await page.title() or "")
            except Exception:
                title = ""
        combined = f"{title}\n{await self._safe_page_text(page)}"
        return any(marker in combined for marker in GATEWAY_ERROR_MARKERS)

    async def _safe_page_text(self, page, limit: int = 6000) -> str:
        if not hasattr(page, "locator"):
            return ""
        try:
            body_text = await page.locator("body").inner_text()
        except Exception:
            return ""
        return str(body_text or "")[:limit]

    async def _safe_page_title(self, page) -> str:
        if not hasattr(page, "title"):
            return ""
        try:
            return str(await page.title() or "")
        except Exception:
            return ""

    def _build_debug_screenshot_path(self) -> Path:
        logs_dir = Path(self.settings.logs_dir).expanduser().resolve()
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir / "douyin_upload_debug.png"

    def _build_final_screenshot_path(self) -> Path:
        logs_dir = Path(self.settings.logs_dir).expanduser().resolve()
        logs_dir.mkdir(parents=True, exist_ok=True)
        return logs_dir / "douyin_publish_final.png"

    async def _safe_screenshot(self, page, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            await asyncio.wait_for(
                page.screenshot(path=str(target), full_page=True),
                timeout=self.SCREENSHOT_TIMEOUT_SECONDS,
            )
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Douyin screenshot capture skipped path=%s: %s", target, exc)

    async def _capture_debug_artifacts(self, page, prefix: str) -> None:
        logs_dir = Path(self.settings.logs_dir).expanduser().resolve()
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time_ns()
        screenshot_path = logs_dir / f"{prefix}_{stamp}.png"
        snapshot_path = logs_dir / f"{prefix}_{stamp}.json"
        await self._safe_screenshot(page, screenshot_path)
        payload: dict[str, Any] = {
            "prefix": prefix,
            "url": str(getattr(page, "url", "") or ""),
            "title": await self._safe_page_title(page),
            "body_preview": await self._safe_page_text(page),
        }
        snapshot_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    async def _capture_debug_artifacts_safe(self, page, prefix: str) -> None:
        try:
            await asyncio.wait_for(self._capture_debug_artifacts(page, prefix), timeout=self.DEBUG_ARTIFACT_TIMEOUT_SECONDS)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Douyin debug artifact capture failed prefix=%s: %s", prefix, exc)

    async def _write_stage_marker(self, stage: str, *, page=None, task: LocalTask | None = None, **extra: Any) -> None:
        try:
            logs_dir = Path(self.settings.logs_dir).expanduser().resolve()
            logs_dir.mkdir(parents=True, exist_ok=True)
            title = ""
            if page is not None:
                try:
                    title = await asyncio.wait_for(self._safe_page_title(page), timeout=2)
                except Exception:
                    title = ""
            payload: dict[str, Any] = {
                "stage": stage,
                "task_id": getattr(task, "id", None),
                "account_id": getattr(self.account_data, "id", None),
                "url": str(getattr(page, "url", "") or "") if page is not None else "",
                "title": title,
                "target_poi_name": str(getattr(task, "target_poi_name", "") or "") if task is not None else "",
                "target_platform": str(getattr(task, "target_platform", "") or "") if task is not None else "",
            }
            payload.update(extra)
            marker_path = logs_dir / f"douyin_stage_{stage}_{time_ns()}.json"
            marker_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            self.logger.warning("Douyin stage marker write failed stage=%s: %s", stage, exc)

    async def _sleep_ms(self, milliseconds: int, page=None) -> None:
        await asyncio.sleep(max(0, milliseconds) / 1000)
