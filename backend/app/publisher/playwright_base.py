from __future__ import annotations

import logging
from inspect import signature
from typing import TYPE_CHECKING, Any

from app.publisher.base import BasePublisher
from app.publisher.browser_manager import BrowserManager

if TYPE_CHECKING:
    from app.models import LocalTask, SocialAccount


class LoginHijackInterruptedError(RuntimeError):
    """Raised when the user manually closes the local login window."""


class LoginHijackError(RuntimeError):
    """Raised when login hijack fails for a non-user-interrupt reason."""


class BasePlaywrightPublisher(BasePublisher):
    """Shared Playwright session utilities for platform publishers."""

    platform_name = "playwright-base"
    LOGIN_PAGE_OPEN_TIMEOUT_MS = 60_000
    LOGIN_SUCCESS_WAIT_TIMEOUT_MS = 10 * 60_000

    def __init__(
        self,
        account_data: SocialAccount | None,
        *,
        browser_manager: BrowserManager | None = None,
    ) -> None:
        super().__init__(account_data)
        self.browser_manager = browser_manager or BrowserManager()
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")

    async def healthcheck(self) -> bool:
        account_id = getattr(self.account_data, "id", "unknown")
        self.logger.info("默认 Playwright 健康检查通过 account=%s", account_id)
        return True

    async def ensure_login(self, login_url: str, success_selector: str) -> bool:
        """Open a persistent local browser and wait for the user to finish login."""

        if self.account_data is None:
            raise LoginHijackError("缺少账号信息，无法执行本地接管。")

        account_id = self.account_data.id
        self.logger.info(
            "开始本地接管登录 account=%s platform=%s login_url=%s",
            account_id,
            self.account_data.platform,
            login_url,
        )

        context = None
        try:
            context = await self._get_account_context(headless=False)
            page = context.pages[0] if context.pages else await context.new_page()
            await self._open_login_page(page, login_url)
            await page.bring_to_front()

            self.logger.info("浏览器已打开，等待登录成功选择器：%s", success_selector)
            await page.wait_for_selector(success_selector, timeout=self.LOGIN_SUCCESS_WAIT_TIMEOUT_MS)
            self.logger.info("账号 %s 本地接管登录成功", account_id)
            return True
        except Exception as exc:
            if self._is_target_closed_error(exc):
                self.logger.warning("账号 %s 的接管窗口被手动关闭", account_id)
                raise LoginHijackInterruptedError("接管已被手动终止，请重试") from exc
            if self._is_profile_reset_error(exc):
                self.logger.warning("账号 %s 的本地环境已重置，需要重新扫码授权", account_id)
                raise LoginHijackInterruptedError("账号本地环境已重置，请重新扫码授权") from exc

            self.logger.exception("账号 %s 本地接管失败", account_id)
            raise LoginHijackError(self._humanize_login_error(exc)) from exc
        finally:
            if context is not None:
                try:
                    await self.browser_manager.close_context(context)
                except Exception:
                    self.logger.exception("关闭持久化浏览器上下文失败 account=%s", account_id)

    async def publish(self, task: LocalTask) -> dict[str, Any]:
        raise NotImplementedError("BasePlaywrightPublisher only provides shared browser/session capabilities")

    async def _get_account_context(self, *, headless: bool):
        if self.account_data is None:
            raise LoginHijackError("Missing account data; cannot open browser context.")
        context_signature = signature(self.browser_manager.get_context)
        if "account" not in context_signature.parameters:
            return await self.browser_manager.get_context(account_id=self.account_data.id, headless=headless)
        return await self.browser_manager.get_context(
            account_id=self.account_data.id,
            headless=headless,
            platform=self.account_data.platform,
            account=self.account_data,
        )

    async def _open_login_page(self, page: Any, login_url: str) -> None:
        try:
            await page.goto(login_url, wait_until="domcontentloaded", timeout=self.LOGIN_PAGE_OPEN_TIMEOUT_MS)
        except TypeError:
            await page.goto(login_url, wait_until="domcontentloaded")
        except Exception as exc:
            if self._is_navigation_aborted_error(exc):
                self.logger.warning(
                    "登录页打开时发生平台跳转中断，继续等待登录确认。url=%s error=%s",
                    login_url,
                    exc,
                )
                return
            raise

    def _is_target_closed_error(self, exc: Exception) -> bool:
        error_name = exc.__class__.__name__
        return error_name in {"TargetClosedError", "BrowserClosedError"} or (
            "Target page, context or browser has been closed" in str(exc)
        )

    def _is_profile_reset_error(self, exc: Exception) -> bool:
        return "账号本地环境已重置" in str(exc)

    def _is_navigation_aborted_error(self, exc: Exception) -> bool:
        message = str(exc)
        return "net::ERR_ABORTED" in message or "maybe frame was detached" in message

    def _is_navigation_timeout_error(self, exc: Exception) -> bool:
        message = str(exc)
        return "Timeout" in exc.__class__.__name__ or "net::ERR_TIMED_OUT" in message or "Timeout" in message

    def _humanize_login_error(self, exc: Exception) -> str:
        if self._is_navigation_timeout_error(exc):
            return "平台登录页打开超时，请检查网络/代理，关闭重复打开的账号窗口后再重试。"
        if self._is_navigation_aborted_error(exc):
            return "平台登录页发生跳转中断，请重新点击接管；如果已经扫码，请先点强制刷新状态确认。"
        raw_message = str(exc).strip()
        return raw_message or "账号接管失败，请稍后重试。"
