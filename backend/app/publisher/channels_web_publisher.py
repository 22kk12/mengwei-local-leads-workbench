from __future__ import annotations

import argparse
import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from inspect import signature
from pathlib import Path
from typing import TYPE_CHECKING, Any, Sequence

from playwright.async_api import BrowserContext, Error as PlaywrightError, Locator, Page, TimeoutError as PlaywrightTimeoutError, expect
from sqlalchemy.orm import Session

from app.db.session import get_session_factory_for_license, resolve_session
from app.models import LOCAL_TASK_STATUS_FAILED, LOCAL_TASK_STATUS_PUBLISHED, LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION, LocalTask
from app.publisher.auth_probe import AuthProbeResult
from app.publisher.base import BasePublisher
from app.publisher.browser_manager import BrowserManager
from app.services.manual_action_hub import ManualActionFinalizeError, manual_action_hub
from app.utils.poi_filter import clean_poi_list

if TYPE_CHECKING:
    from app.models import SocialAccount


CHANNELS_POST_LIST_URL = "https://channels.weixin.qq.com/platform/post/list"
CHANNELS_SUCCESS_TEXTS = ("发表成功", "发布成功", "已发表", "已发布")
CHANNELS_PUBLISH_BUTTON_TEXTS = ("发表", "发布", "立即发表", "立即发布")
CHANNELS_CONFIRM_BUTTON_TEXTS = ("确认发表", "确定发表", "确认发布", "确定发布", "仍要发表", "仍要发布", "继续发表", "继续发布")


class ChannelsPublisherError(RuntimeError):
    """Base error for the WeChat Channels web publisher."""


class ChannelsLoginTimeoutError(ChannelsPublisherError):
    """Raised when QR login is still visible after the allowed manual window."""


class ChannelsElementNotFoundError(ChannelsPublisherError):
    """Raised when a required page element never becomes ready."""


class ChannelsUploadParseTimeoutError(ChannelsPublisherError):
    """Raised when the uploaded video never reaches a ready-to-publish state."""


class POINotFoundError(ChannelsPublisherError):
    """Raised when the target POI cannot be selected from the location search results."""


SessionFactory = Callable[[], Session]


class WeChatChannelsWebPublisher(BasePublisher):
    platform_name = "wechat_channels_web"

    def __init__(
        self,
        account_data: SocialAccount | None,
        *,
        browser_manager: BrowserManager | None = None,
        login_timeout_ms: int = 60_000,
        action_timeout_ms: int = 30_000,
        upload_timeout_ms: int = 180_000,
        manual_publish_verify_timeout_ms: int = 60_000,
        session_factory: SessionFactory | None = None,
    ) -> None:
        super().__init__(account_data)
        self.account_id = getattr(account_data, "id", None)
        if self.account_id is None:
            raise ValueError("WeChatChannelsWebPublisher requires account_data.id")
        self.browser_manager = browser_manager or BrowserManager()
        self.login_timeout_ms = login_timeout_ms
        self.action_timeout_ms = action_timeout_ms
        self.upload_timeout_ms = upload_timeout_ms
        self.manual_publish_verify_timeout_ms = manual_publish_verify_timeout_ms
        self.session_factory = session_factory

    async def healthcheck(self) -> bool:
        return (await self.probe_auth_state()).is_connected

    async def probe_auth_state(self) -> AuthProbeResult:
        context: BrowserContext | None = None
        try:
            context, page = await self._open_channels_page(headless=True)
            if await self._any_visible(self._login_qr_locators(page), timeout_ms=2_000):
                return AuthProbeResult.login_failed("Channels QR login is visible")
            if await self._any_visible(self._creator_shell_locators(page), timeout_ms=self.action_timeout_ms):
                return AuthProbeResult.connected("Channels creator shell is visible")
            return AuthProbeResult.check_timeout("Channels creator shell was not visible before timeout")
        except (PlaywrightTimeoutError, ChannelsElementNotFoundError, PlaywrightError) as exc:
            self.logger.warning("Channels auth probe timed out for account=%s: %s", self.account_id, exc)
            return AuthProbeResult.check_timeout(str(exc))
        except RuntimeError as exc:
            self.logger.warning("Channels healthcheck failed for account=%s: %s", self.account_id, exc)
            return AuthProbeResult.check_timeout(str(exc))
        finally:
            if context is not None:
                await self.browser_manager.close_context(context)

    async def ensure_login(self) -> bool:
        context: BrowserContext | None = None
        try:
            context, page = await self._open_channels_page()
            await self._ensure_logged_in(page, wait_for_scan=True)
            return True
        except ChannelsLoginTimeoutError:
            self.logger.warning("Channels login timeout for account=%s", self.account_id)
            return False
        except Exception:  # noqa: BLE001
            self.logger.warning("Channels ensure_login failed for account=%s", self.account_id, exc_info=True)
            return False
        finally:
            if context is not None:
                await self.browser_manager.close_context(context)

    async def publish(self, task: LocalTask) -> dict[str, Any]:
        video_path = str(task.obfuscated_video_path or task.original_video_path or "").strip()
        text_content = str(task.fission_text or "").strip()
        poi_name = str(task.target_poi_name or task.target_zone_tag or "").strip()
        task_session_factory = self._resolve_task_session_factory(task)
        if not video_path:
            raise ValueError("Video path is required for channels publishing")
        if not text_content:
            raise ValueError("Text content is required for channels publishing")
        if not poi_name:
            raise ValueError("POI name is required for channels publishing")

        resolved_video_path = Path(video_path).expanduser().resolve()
        if not resolved_video_path.exists():
            raise FileNotFoundError(f"Video file not found: {resolved_video_path}")

        context: BrowserContext | None = None
        handoff_to_manual_hub = False
        try:
            context, page = await self._open_channels_page()
            await self._ensure_logged_in(page, wait_for_scan=True)
            publish_surface = await self._open_publish_surface(page)
            await self._inject_video(publish_surface, resolved_video_path)
            await self._inject_description(publish_surface, text_content)
            await self._inject_short_title(publish_surface, self._compose_short_title(task, text_content))
            selected_poi_name = await self._inject_poi(publish_surface, poi_name)

            if self._auto_click_publish_enabled(task):
                try:
                    clicked_selector = await self._click_publish_button(publish_surface)
                    await self._verify_manual_publish_success(publish_surface)
                    self.logger.info(
                        "Channels auto publish verified task=%s account=%s selector=%s poi=%s",
                        task.id,
                        self.account_id,
                        clicked_selector,
                        selected_poi_name or "skipped",
                    )
                    return {
                        "status": LOCAL_TASK_STATUS_PUBLISHED,
                        "task_id": task.id,
                        "account_id": self.account_id,
                        "target_poi_name": selected_poi_name,
                        "message": "Channels auto publish completed and verified.",
                    }
                except Exception as exc:  # noqa: BLE001
                    self.logger.warning(
                        "Channels auto publish attempt fell back to manual action task=%s account=%s: %s",
                        task.id,
                        self.account_id,
                        exc,
                    )

            async def _finalize_manual_session() -> None:
                try:
                    await self._verify_manual_publish_success(publish_surface)
                    await self._mark_task_published_after_manual(task.id, task_session_factory)
                finally:
                    if context is not None:
                        await self.browser_manager.close_context(context)

            async def _handle_manual_finalize_error(exc: Exception) -> None:
                await self._mark_task_failed_after_manual(task.id, exc, task_session_factory)
                if context is not None:
                    await self.browser_manager.close_context(context)

            await manual_action_hub.register(
                task_id=task.id,
                account_id=self.account_id,
                finalize=_finalize_manual_session,
                on_finalize_error=_handle_manual_finalize_error,
            )
            handoff_to_manual_hub = True

            if selected_poi_name:
                success_message = (
                    "视频、描述与同城位置已自动填充。请在已打开的页面中人工检查并点击发表，"
                    "完成后再回到系统点击“我已手动发表完成”。"
                )
            else:
                success_message = (
                    "视频与描述已自动填充；视频号位置仅支持当前城市候选，异地 POI 不作为失败，已跳过位置挂载。"
                    "请在已打开的页面中人工检查并点击发表，完成后再回到系统点击“我已手动发表完成”。"
                )
            self.logger.info(
                "%s task=%s account=%s poi=%s",
                success_message,
                task.id,
                self.account_id,
                selected_poi_name or "skipped",
            )
            return {
                "status": LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
                "task_id": task.id,
                "account_id": self.account_id,
                "target_poi_name": selected_poi_name,
                "manual_hint": success_message,
            }
        finally:
            if not handoff_to_manual_hub and context is not None:
                await self.browser_manager.close_context(context)

    async def run_task(self, video_path: str, text_content: str, poi_name: str) -> bool:
        context: BrowserContext | None = None
        try:
            resolved_video_path = Path(video_path).expanduser().resolve()
            context, page = await self._open_channels_page()
            await self._ensure_logged_in(page, wait_for_scan=True)
            publish_surface = await self._open_publish_surface(page)
            await self._inject_video(publish_surface, resolved_video_path)
            await self._inject_description(publish_surface, text_content)
            await self._inject_poi(publish_surface, poi_name)
            self.logger.info("Manual CLI run is ready for final publish confirmation.")
            await asyncio.to_thread(input, "")
            await self._verify_manual_publish_success(publish_surface)
            return True
        finally:
            if context is not None:
                await self.browser_manager.close_context(context)

    async def _open_channels_page(self, *, headless: bool = False) -> tuple[BrowserContext, Page]:
        context_signature = signature(self.browser_manager.get_context)
        if "account" in context_signature.parameters:
            context = await self.browser_manager.get_context(
                account_id=self.account_id,
                headless=headless,
                platform=self.platform_name,
                account=self.account_data,
            )
        else:
            context = await self.browser_manager.get_context(account_id=self.account_id, headless=headless)
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto(CHANNELS_POST_LIST_URL, wait_until="domcontentloaded")
        await page.bring_to_front()
        return context, page

    async def _ensure_logged_in(self, page: Page, *, wait_for_scan: bool) -> None:
        if await self._any_visible(self._login_qr_locators(page), timeout_ms=2_000):
            if not wait_for_scan:
                raise ChannelsLoginTimeoutError("Channels login QR is visible")
            self.logger.warning("Detected channels QR login, waiting for manual scan. account=%s", self.account_id)
            await self._wait_for_first_visible(
                self._creator_shell_locators(page),
                timeout_ms=self.login_timeout_ms,
                label="channels creator shell",
            )
            return
        await self._wait_for_first_visible(
            self._creator_shell_locators(page),
            timeout_ms=self.action_timeout_ms,
            label="channels creator shell",
        )

    async def _open_publish_surface(self, page: Page) -> Page:
        publish_entry = await self._wait_for_first_visible(
            self._publish_entry_locators(page),
            timeout_ms=self.action_timeout_ms,
            label="publish entry",
        )
        popup_task = asyncio.create_task(page.context.wait_for_event("page", timeout=3_000))
        create_url_task = asyncio.create_task(page.wait_for_url("**/platform/post/create**", timeout=self.action_timeout_ms))
        await publish_entry.click()
        await asyncio.wait({popup_task, create_url_task}, return_when=asyncio.FIRST_COMPLETED)
        try:
            popup = await popup_task
        except (PlaywrightTimeoutError, asyncio.TimeoutError):
            popup_task.cancel()
            await page.wait_for_load_state("domcontentloaded")
            surface = page
        else:
            await popup.wait_for_load_state("domcontentloaded")
            await popup.bring_to_front()
            surface = popup
        finally:
            if not create_url_task.done():
                create_url_task.cancel()
            await asyncio.gather(create_url_task, return_exceptions=True)
        await self._wait_for_first_visible(
            self._publish_surface_ready_locators(surface),
            timeout_ms=self.action_timeout_ms,
            label="publish surface",
        )
        return surface

    async def _inject_video(self, page: Page, video_path: Path) -> None:
        # [Core Logic] Strict DOM entity injection replaces timeout-based upload probing.
        await page.locator("input[type='file']").set_input_files(str(video_path))
        try:
            await self._wait_for_first_visible(
                self._upload_ready_locators(page),
                timeout_ms=self.upload_timeout_ms,
                label="upload ready state",
            )
        except ChannelsElementNotFoundError as exc:
            raise ChannelsUploadParseTimeoutError(
                "Video upload finished, but parse did not become ready in time"
            ) from exc

    async def _inject_description(self, page: Page, text_content: str) -> None:
        description_input = await self._wait_for_first_visible(
            self._description_editor_locators(page),
            timeout_ms=self.action_timeout_ms,
            label="channels description editor",
        )
        await self._fill_rich_text_editor(page, description_input, text_content)

    async def _inject_short_title(self, page: Page, title_content: str) -> None:
        if not title_content:
            return
        try:
            title_input = await self._wait_for_first_visible(
                self._short_title_locators(page),
                timeout_ms=min(self.action_timeout_ms, 5_000),
                label="channels short title",
            )
            await title_input.fill(title_content)
        except Exception as exc:  # noqa: BLE001
            self.logger.warning(
                "Channels short title input is unavailable; continuing without it. account=%s reason=%s",
                self.account_id,
                str(exc)[:300],
            )

    async def _inject_poi(self, page: Page, poi_name: str) -> str | None:
        # [Core Logic] Semantic DOM locators replace the last placeholder and all blind sleeps.
        await self._scroll_to_publish_options(page)
        try:
            location_trigger = page.locator("text=不显示位置").first
            await expect(location_trigger).to_be_visible(timeout=self.action_timeout_ms)
        except (AssertionError, PlaywrightTimeoutError):
            self.logger.warning(
                "Channels location trigger is not available; falling back to manual confirmation. account=%s query=%s",
                self.account_id,
                poi_name,
            )
            return None
        await location_trigger.click()

        try:
            search_input = await self._wait_for_first_visible(
                self._location_search_input_locators(page),
                timeout_ms=self.action_timeout_ms,
                label="location search input",
            )
        except ChannelsElementNotFoundError:
            self.logger.warning(
                "Channels location search input is not available; falling back to manual confirmation. account=%s query=%s",
                self.account_id,
                poi_name,
            )
            return None
        await search_input.fill(poi_name)
        await expect(search_input).to_have_value(poi_name, timeout=self.action_timeout_ms)

        raw_pois = await self._read_location_suggestion_texts(page, poi_name)
        clean_pois = clean_poi_list(raw_pois)
        if not clean_pois:
            self.logger.warning(
                "Channels POI candidates were all filtered as child landmarks; skipping location. account=%s query=%s raw=%s",
                self.account_id,
                poi_name,
                raw_pois,
            )
            return None

        selected_poi = clean_pois[0]
        suggestion = await self._wait_for_first_visible(
            self._location_suggestion_locators(page, selected_poi),
            timeout_ms=self.action_timeout_ms,
            label=f"location suggestion for {selected_poi}",
        )
        await suggestion.click()
        if not await self._location_selected(page, selected_poi):
            self.logger.warning(
                "Channels POI candidate was clicked but could not be verified; skipping hard failure. account=%s poi=%s",
                self.account_id,
                selected_poi,
            )
            return None
        return selected_poi

    async def _scroll_to_publish_options(self, page: Page) -> None:
        try:
            await page.evaluate(
                "() => {"
                "  window.scrollTo({ top: document.body.scrollHeight, behavior: 'instant' });"
                "  document.querySelectorAll('[class*=scroll], [class*=container], [class*=content]').forEach((el) => {"
                "    if (el.scrollHeight > el.clientHeight) el.scrollTop = el.scrollHeight;"
                "  });"
                "}"
            )
        except (AttributeError, PlaywrightError):
            pass
        try:
            await page.mouse.wheel(0, 1800)
        except (AttributeError, PlaywrightError):
            pass
        try:
            await page.wait_for_timeout(800)
        except (AttributeError, PlaywrightError):
            await asyncio.sleep(0.8)

    async def _verify_manual_publish_success(self, page: Page) -> None:
        # [Core Logic] Resume must verify a real publish success instead of assuming the user clicked publish.
        checks = [
            asyncio.create_task(page.wait_for_url("**/post/list**", timeout=self.manual_publish_verify_timeout_ms)),
            asyncio.create_task(self._wait_for_publish_success_indicator(page)),
        ]
        errors: list[BaseException] = []
        try:
            for completed in asyncio.as_completed(checks):
                try:
                    await completed
                    return
                except (PlaywrightTimeoutError, ChannelsElementNotFoundError, ManualActionFinalizeError, asyncio.TimeoutError) as exc:
                    errors.append(exc)
        finally:
            for task in checks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*checks, return_exceptions=True)

        error_summary = "; ".join(str(exc) for exc in errors if str(exc))
        raise ManualActionFinalizeError(
            "Manual publish could not be verified from page URL or success indicators"
            + (f": {error_summary}" if error_summary else "")
        )

    async def _wait_for_publish_success_indicator(self, page: Page) -> None:
        await self._wait_for_first_visible(
            tuple(page.get_by_text(text) for text in CHANNELS_SUCCESS_TEXTS),
            timeout_ms=self.manual_publish_verify_timeout_ms,
            label="manual publish success",
        )

    async def _click_publish_button(self, page: Page) -> str:
        await self._scroll_to_publish_options(page)
        last_error: Exception | None = None
        for label, locator in self._publish_submit_locators(page):
            try:
                target = locator.last if hasattr(locator, "last") else locator.first
                await expect(target).to_be_visible(timeout=1_000)
                await target.click()
                await self._click_optional_confirmation_buttons(page)
                return label
            except Exception as exc:  # noqa: BLE001
                last_error = exc
        raise ChannelsElementNotFoundError("Timeout locating publish submit button") from last_error

    async def _click_optional_confirmation_buttons(self, page: Page) -> list[str]:
        clicked: list[str] = []
        deadline = asyncio.get_running_loop().time() + min(12.0, max(2.0, self.action_timeout_ms / 1000))
        while asyncio.get_running_loop().time() < deadline and len(clicked) < 3:
            did_click = False
            for text in CHANNELS_CONFIRM_BUTTON_TEXTS:
                if text in clicked:
                    continue
                locator = page.get_by_text(text).first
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

    def _auto_click_publish_enabled(self, task: LocalTask) -> bool:
        settings = task.edit_settings if isinstance(task.edit_settings, dict) else {}
        return bool(settings.get("auto_click_publish") or settings.get("auto_publish_attempt"))

    def _compose_short_title(self, task: LocalTask, text_content: str) -> str:
        explicit = ""
        settings = task.edit_settings if isinstance(task.edit_settings, dict) else {}
        if settings:
            explicit = str(settings.get("short_title") or settings.get("title") or "").strip()
        source = explicit or text_content
        first_line = next((line.strip() for line in source.splitlines() if line.strip()), "")
        cleaned = "".join(ch for ch in first_line if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")
        if len(cleaned) < 6:
            fallback = str(task.target_city or task.target_zone_tag or task.target_poi_name or "").strip()
            cleaned = (cleaned + fallback + "同城案例").strip()
        return cleaned[:16] or "同城案例发布"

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
                task.failure_reason = str(exc)[:2000] or "Manual publish verification failed"
                db.commit()

        await asyncio.to_thread(_mark)

    def _resolve_task_session_factory(self, task: LocalTask) -> SessionFactory:
        # [Core Logic] Detached manual-action callbacks must write back into the same
        # tenant database as the task instead of relying on ambient global context.
        if task.license_id is not None:
            return get_session_factory_for_license(task.license_id)
        if self.session_factory is not None:
            return self.session_factory
        return resolve_session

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
        raise ChannelsElementNotFoundError(f"Timeout locating {label}") from last_error

    async def _any_visible(self, candidates: Sequence[Locator], *, timeout_ms: int) -> bool:
        try:
            await self._wait_for_first_visible(candidates, timeout_ms=timeout_ms, label="optional locator")
            return True
        except ChannelsElementNotFoundError:
            return False

    async def _read_location_suggestion_texts(self, page: Page, poi_name: str) -> list[str]:
        candidates = self._location_result_collection_locators(page)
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

    def _login_qr_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_text("扫码登录"),
            page.get_by_text("微信扫码登录"),
            page.locator("canvas"),
        )

    def _creator_shell_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_role("button", name="发表视频"),
            page.get_by_text("发表视频"),
            page.get_by_text("草稿"),
            page.get_by_text("视频号助手"),
            page.get_by_text("内容管理"),
            page.get_by_text("视频管理"),
        )

    def _publish_entry_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_role("button", name="发表视频"),
            page.get_by_text("发表视频"),
        )

    def _publish_surface_ready_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_placeholder("添加描述"),
            page.locator("input[type='file']"),
            page.locator(".input-editor"),
            page.get_by_text("视频描述"),
            page.get_by_text("上传时长"),
        )

    def _upload_ready_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_placeholder("添加描述"),
            page.locator(".input-editor"),
            page.get_by_text("不显示位置"),
            page.get_by_text("封面预览"),
            page.get_by_text("视频描述"),
            page.get_by_role("button", name="发表"),
        )

    def _description_editor_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_placeholder("添加描述"),
            page.locator(".input-editor"),
            page.locator("[class*='input-editor']"),
        )

    def _short_title_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_placeholder("概括视频主要内容，字数建议6-16个字符"),
            page.locator("input[placeholder*='概括视频主要内容']"),
            page.locator("input[placeholder*='短标题']"),
        )

    def _location_search_input_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.get_by_placeholder("搜索位置"),
            page.get_by_placeholder("输入位置"),
            page.locator("input[placeholder*='位置']"),
        )

    def _location_suggestion_locators(self, page: Page, poi_name: str) -> tuple[Locator, ...]:
        return (
            page.get_by_role("option", name=poi_name),
            page.locator("[role='listbox'] [role='option']").filter(has_text=poi_name),
            page.get_by_text(poi_name),
        )

    def _location_result_collection_locators(self, page: Page) -> tuple[Locator, ...]:
        return (
            page.locator("[role='listbox'] [role='option']"),
            page.locator("[role='option']"),
            page.locator("[class*='location'] [role='option']"),
        )

    def _publish_success_locators(self, page: Page) -> tuple[Locator, ...]:
        locators = [page.get_by_text(text) for text in CHANNELS_SUCCESS_TEXTS]
        locators.append(page.get_by_role("button", name="发表视频"))
        return tuple(locators)

    def _publish_submit_locators(self, page: Page) -> tuple[tuple[str, Locator], ...]:
        locators: list[tuple[str, Locator]] = []
        for text in CHANNELS_PUBLISH_BUTTON_TEXTS:
            locators.append((f"css-button:{text}", page.locator(f"button:has-text('{text}')")))
            locators.append((f"button:{text}", page.get_by_role("button", name=text)))
            locators.append((f"text:{text}", page.get_by_text(text)))
        return tuple(locators)

    async def _fill_rich_text_editor(self, page: Page, locator: Locator, text_content: str) -> None:
        await locator.fill(text_content)
        if await self._locator_contains_text(locator, text_content):
            return
        try:
            await expect(locator).to_have_value(text_content, timeout=self.action_timeout_ms)
            return
        except (AssertionError, PlaywrightError):
            pass

        try:
            await locator.click()
            await page.keyboard.insert_text(text_content)
        except (AttributeError, PlaywrightError):
            pass
        if await self._locator_contains_text(locator, text_content):
            return

        try:
            await locator.evaluate(
                "(el, value) => { el.focus(); el.textContent = value; "
                "el.dispatchEvent(new InputEvent('input', {inputType:'insertText', data:value, bubbles:true})); "
                "el.dispatchEvent(new Event('change', {bubbles:true})); }",
                text_content,
            )
        except (AttributeError, PlaywrightError):
            pass
        if await self._locator_contains_text(locator, text_content):
            return
        raise ChannelsElementNotFoundError("Channels description editor did not accept generated copy")

    async def _locator_contains_text(self, locator: Locator, expected_text: str) -> bool:
        try:
            current_text = (await locator.inner_text()).strip()
        except (AttributeError, PlaywrightError):
            return False
        return expected_text.strip() in current_text


def _looks_like_selector_text(value: str) -> bool:
    return any(marker in value for marker in ("[", "]", "=", ":has", "text="))


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="WeChat Channels web semi-auto publisher")
    parser.add_argument("--account-id", type=int, required=True)
    parser.add_argument("--video", dest="video_path", required=True)
    parser.add_argument("--text", dest="text_content", required=True)
    parser.add_argument("--poi", dest="poi_name", required=True)
    return parser


async def _async_main() -> int:
    args = _build_parser().parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    publisher = WeChatChannelsWebPublisher(account_data=type("AccountStub", (), {"id": args.account_id})())
    ok = await publisher.run_task(args.video_path, args.text_content, args.poi_name)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_async_main()))
