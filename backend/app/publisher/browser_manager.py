from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.services.browser_profile_policy import (
    BrowserProfilePolicy,
    PROFILE_POLICY_MARKER,
    assert_profile_launch_allowed,
    build_browser_profile_policy,
)

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext


STEALTH_INIT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', {
  get: () => undefined,
});
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'languages', {
  get: () => ['zh-CN', 'zh', 'en-US', 'en'],
});
Object.defineProperty(navigator, 'plugins', {
  get: () => [1, 2, 3, 4, 5],
});
"""


class BrowserManager:
    """Manage isolated Playwright persistent browser profiles for each account."""

    BROWSER_PROCESS_NAMES = {"chrome.exe", "msedge.exe", "chromium.exe", "chrome", "msedge", "chromium"}

    def __init__(self) -> None:
        self.settings = get_settings()
        self.logger = logging.getLogger(__name__)
        self._playwright_handles: dict[int, Any] = {}

    def get_profile_dir(self, account_id: int, *, profile_key: str | None = None) -> Path:
        """Return the persistent profile directory for an account."""

        policy = build_browser_profile_policy(account_id, profile_key=profile_key)
        profile_dir = Path(self.settings.browser_profiles_dir).expanduser().resolve() / policy.profile_key
        profile_dir.mkdir(parents=True, exist_ok=True)
        return profile_dir

    async def get_context(
        self,
        account_id: int,
        headless: bool = True,
        *,
        platform: str | None = None,
        account: Any | None = None,
        profile_key: str | None = None,
        enforce_risk_policy: bool = True,
    ) -> BrowserContext:
        """Launch an isolated persistent browser context with profile self-healing."""

        policy = build_browser_profile_policy(account_id, platform=platform, account=account, profile_key=profile_key)
        profile_dir = self.get_profile_dir(account_id, profile_key=policy.profile_key)
        self._write_profile_policy_marker(profile_dir, policy)
        if enforce_risk_policy:
            assert_profile_launch_allowed(policy)
        async_playwright = self._load_async_playwright()
        self.logger.info(
            "启动持久化浏览器上下文 account=%s headless=%s profile_dir=%s",
            account_id,
            headless,
            profile_dir,
        )

        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                self._clean_profile_if_needed(profile_dir)
                return await self._launch_context(async_playwright, profile_dir, headless, policy)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                if self._is_missing_browser_binary(exc) or not self._is_recoverable_launch_error(exc) or attempt == 1:
                    raise

                self.logger.warning("检测到浏览器 profile 启动异常，先清理残留进程并保留登录态重试。")
                await asyncio.to_thread(self._kill_zombie_browser_processes, profile_dir)
                self._clean_profile_if_needed(profile_dir)

        raise RuntimeError("本地安全运行环境启动失败，请稍后重试。") from last_exc

    async def close_context(self, context: BrowserContext) -> None:
        """Close browser context and release the Playwright driver process."""

        playwright = self._playwright_handles.pop(id(context), None)
        try:
            await context.close()
        finally:
            if playwright is not None:
                await playwright.stop()

    async def _launch_context(
        self,
        async_playwright,
        profile_dir: Path,
        headless: bool,
        policy: BrowserProfilePolicy,
    ) -> BrowserContext:
        playwright = await async_playwright().start()
        try:
            context = await playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=headless,
                locale=policy.locale,
                timezone_id=policy.timezone_id,
                viewport=policy.viewport,
                user_agent=policy.user_agent,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--disable-infobars",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--start-maximized",
                ],
            )
            await context.add_init_script(STEALTH_INIT_SCRIPT)
            self._playwright_handles[id(context)] = playwright
            return context
        except Exception as exc:  # noqa: BLE001
            self.logger.exception("启动持久化浏览器上下文失败 profile_dir=%s", profile_dir)
            await playwright.stop()
            error_text = str(exc)
            if "Executable doesn't exist" in error_text or "Playwright was just installed or updated" in error_text:
                raise RuntimeError("本地安全运行组件缺失，请先完成自动化内核安装。") from exc
            raise RuntimeError("本地安全运行环境启动失败，请稍后重试。") from exc

    def _write_profile_policy_marker(self, profile_dir: Path, policy: BrowserProfilePolicy) -> Path:
        profile_dir.mkdir(parents=True, exist_ok=True)
        marker = profile_dir / PROFILE_POLICY_MARKER
        marker.write_text(
            json.dumps(policy.to_marker_payload(), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        return marker

    def _clean_profile_if_needed(self, profile_dir: Path) -> None:
        """Remove stale SingletonLock files before launching a browser profile."""

        profile_dir.mkdir(parents=True, exist_ok=True)
        lock_file = profile_dir / "SingletonLock"
        if not lock_file.exists():
            return

        if self._has_live_browser_process(profile_dir):
            self.logger.info("浏览器 profile 仍有活动进程，保留锁文件：%s", lock_file)
            return

        self.logger.warning("检测到浏览器死锁文件，正在解除：%s", lock_file)
        self._safe_remove_path(lock_file)

    def _has_live_browser_process(self, profile_dir: Path) -> bool:
        return bool(self._iter_matching_browser_processes(profile_dir))

    def _kill_zombie_browser_processes(self, profile_dir: Path) -> int:
        """Kill browser processes whose command line points to this profile dir."""

        killed_count = 0
        for process in self._iter_matching_browser_processes(profile_dir):
            try:
                self.logger.warning(
                    "正在结束残留浏览器进程 pid=%s name=%s profile=%s",
                    process.pid,
                    process.name(),
                    profile_dir,
                )
                process.kill()
                try:
                    process.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    self.logger.debug("等待残留浏览器进程退出超时 pid=%s", process.pid)
                killed_count += 1
            except Exception:  # noqa: BLE001
                self.logger.exception("结束残留浏览器进程失败 profile=%s", profile_dir)
        return killed_count

    def _iter_matching_browser_processes(self, profile_dir: Path) -> list[Any]:
        psutil = self._load_psutil()
        if psutil is None:
            self.logger.warning("psutil 未安装，无法扫描浏览器残留进程")
            return []

        matched: list[Any] = []
        for process in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                process_name = (process.info.get("name") or "").lower()
                if process_name not in self.BROWSER_PROCESS_NAMES:
                    continue
                cmdline = process.info.get("cmdline") or []
                if self._profile_path_in_cmdline(profile_dir, cmdline):
                    matched.append(process)
            except Exception:  # noqa: BLE001
                continue
        return matched

    def _profile_path_in_cmdline(self, profile_dir: Path, cmdline: list[str]) -> bool:
        profile_text = os.path.normcase(str(profile_dir.resolve())).replace("/", "\\")
        for raw_arg in cmdline:
            arg = os.path.normcase(str(raw_arg)).replace("/", "\\")
            if profile_text in arg:
                return True
        return False

    def _nuclear_reset_profile_dir(self, profile_dir: Path) -> None:
        """Quarantine a profile instead of deleting customer login state by default."""

        if not self.settings.browser_profile_auto_reset:
            marker = self._write_profile_reset_block_marker(profile_dir)
            raise RuntimeError(f"Profile 自动重置已禁用，已保留登录态。marker={marker}")

        backup_dir = self._quarantine_profile_dir(profile_dir)
        self.logger.warning("Profile 已隔离备份，准备创建空 profile：%s", backup_dir)
        profile_dir.mkdir(parents=True, exist_ok=True)

    def _quarantine_profile_dir(self, profile_dir: Path) -> Path:
        if not profile_dir.exists():
            profile_dir.mkdir(parents=True, exist_ok=True)
            return profile_dir

        backup_dir = self._next_profile_backup_dir(profile_dir)
        for _ in range(3):
            try:
                profile_dir.rename(backup_dir)
            except PermissionError:
                self.logger.warning("Profile 隔离时遇到占用，准备重试：%s", profile_dir)
            except FileExistsError:
                backup_dir = self._next_profile_backup_dir(profile_dir)
            except Exception:  # noqa: BLE001
                self.logger.exception("Profile 隔离失败：%s", profile_dir)
                break
            if not profile_dir.exists():
                return backup_dir

        raise RuntimeError("账号本地环境被占用，无法安全隔离 profile，请关闭重复浏览器后重试")

    def _next_profile_backup_dir(self, profile_dir: Path) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        candidate = profile_dir.with_name(f"{profile_dir.name}.quarantine.{stamp}")
        suffix = 1
        while candidate.exists():
            candidate = profile_dir.with_name(f"{profile_dir.name}.quarantine.{stamp}.{suffix}")
            suffix += 1
        return candidate

    def _write_profile_reset_block_marker(self, profile_dir: Path) -> Path:
        profile_dir.mkdir(parents=True, exist_ok=True)
        marker = profile_dir / "PROFILE_RESET_BLOCKED.txt"
        marker.write_text(
            "Profile automatic reset was blocked to preserve local login state.\n"
            "Close duplicate backend/browser processes and retry before manual reset.\n",
            encoding="utf-8",
        )
        return marker

    def _safe_remove_path(self, target: Path) -> None:
        if not target.exists() and not target.is_symlink():
            return
        try:
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
        except PermissionError:
            self.logger.warning("清理路径时遇到占用，准备重试：%s", target)
        except Exception:  # noqa: BLE001
            self.logger.exception("清理路径失败：%s", target)

    def _is_recoverable_launch_error(self, exc: Exception) -> bool:
        message = self._collect_exception_text(exc)
        recoverable_markers = (
            "Target page, context or browser has been closed",
            "BrowserType.launch_persistent_context",
            "Timeout",
            "exitCode=21",
            "SingletonLock",
            "本地安全运行环境启动失败",
        )
        return any(marker in message for marker in recoverable_markers)

    def _is_missing_browser_binary(self, exc: Exception) -> bool:
        message = self._collect_exception_text(exc)
        return "Executable doesn't exist" in message or "Playwright was just installed or updated" in message

    def _collect_exception_text(self, exc: Exception) -> str:
        fragments: list[str] = []
        current: BaseException | None = exc
        while current is not None:
            fragments.append(str(current))
            current = current.__cause__ or current.__context__
        return " ".join(fragments)

    def _load_psutil(self):
        try:
            import psutil
        except ImportError:
            return None
        return psutil

    def _load_async_playwright(self):
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError("本地安全运行环境未安装，请先完成自动化组件安装。") from exc
        return async_playwright
