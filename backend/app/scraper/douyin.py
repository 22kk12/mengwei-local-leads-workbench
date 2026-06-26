from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from inspect import signature
from pathlib import Path
from time import time_ns
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import SocialAccount
from app.publisher.browser_manager import BrowserManager
from app.services.scrm_engine import LeadCatcher


INTERACTION_URL = "https://creator.douyin.com/creator-micro/interaction/comment"
COMMENT_ITEM_SELECTORS = (
    ".comment-item",
    "[data-e2e='comment-item']",
    "[class*='commentItem']",
    "[class*='comment-item']",
)
AUTHOR_NAME_SELECTORS = (
    ".author-name",
    "[data-e2e='comment-author-name']",
    "[class*='author-name']",
    "[class*='nickname']",
)
COMMENT_TEXT_SELECTORS = (
    ".comment-content",
    "[data-e2e='comment-content']",
    "[class*='comment-content']",
    "[class*='content-text']",
)
VIDEO_LINK_SELECTOR = "a[href*='video'], a[href*='modal_id'], [data-video-id], [data-aweme-id]"  # Live DOM verification note.
VIDEO_ID_PATTERN = re.compile(r"(?:video/|modal_id=|item_id=|aweme_id=)(\d+)")
GATEWAY_ERROR_MARKERS = (
    "504 Gateway Time-out",
    "Gateway Time-out",
    "Powered by Tengine",
)


def _load_playwright_timeout_error():
    try:
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError
    except ImportError:
        return TimeoutError
    return PlaywrightTimeoutError


PLAYWRIGHT_TIMEOUT_ERROR = _load_playwright_timeout_error()


class DouyinPlaywrightScraper:
    """Scrape recent Douyin comments in headless mode and forward them to the lead catcher."""

    def __init__(
        self,
        *,
        browser_manager: BrowserManager | None = None,
        lead_analyzer: object | None = None,
        logger: logging.Logger | None = None,
        max_comments: int = 20,
    ) -> None:
        self.browser_manager = browser_manager or BrowserManager()
        self.lead_analyzer = lead_analyzer
        self.logger = logger or logging.getLogger(__name__)
        self.max_comments = max(1, max_comments)
        self.settings = get_settings()

    async def scrape_recent_comments(self, account_id: int, db: Session) -> dict[str, Any]:
        """Scan the latest interaction comments and persist medium/high-intent leads."""

        context_signature = signature(self.browser_manager.get_context)
        if "account" in context_signature.parameters:
            account = db.get(SocialAccount, account_id)
            context = await self.browser_manager.get_context(
                account_id=account_id,
                headless=True,
                platform="douyin",
                account=account,
            )
        else:
            context = await self.browser_manager.get_context(account_id=account_id, headless=True)
        scanned_count = 0
        created_count = 0
        processed_results: list[dict[str, Any]] = []

        try:
            page = context.pages[0] if context.pages else await context.new_page()
            self.logger.info("[私域巡逻] 账号 %s 正在打开抖音互动页", account_id)
            try:
                await page.goto(INTERACTION_URL, wait_until="domcontentloaded", timeout=45000)
            except TypeError as exc:
                if "timeout" not in str(exc):
                    raise
                await page.goto(INTERACTION_URL, wait_until="domcontentloaded")
            await self._wait_for_comment_surface(page, timeout=5000)

            if await self._is_gateway_error_page(page):
                await self._capture_debug_artifacts(page, "comment_gateway_timeout")
                raise RuntimeError("抖音创作者中心评论页当前不可达（Gateway Timeout），无法执行评论抓取。")

            comment_items = self._resolve_comment_items(page)
            try:
                await comment_items.first.wait_for(timeout=5000)
            except PLAYWRIGHT_TIMEOUT_ERROR:
                await self._capture_debug_artifacts(page, "comment_empty_or_dom_changed")
                self.logger.info("[私域巡逻] 账号 %s 暂无可扫描评论或页面尚未加载完成", account_id)
                return {"scanned_count": 0, "created_count": 0, "results": []}

            catcher = LeadCatcher(db, analyzer=self.lead_analyzer, logger=self.logger)
            total_items = min(await comment_items.count(), self.max_comments)
            for index in range(total_items):
                item = comment_items.nth(index)
                try:
                    author_text = await self._extract_text(item, AUTHOR_NAME_SELECTORS, timeout=3000)
                    comment_text = await self._extract_text(item, COMMENT_TEXT_SELECTORS, timeout=3000)
                except PLAYWRIGHT_TIMEOUT_ERROR:
                    self.logger.warning("[私域巡逻] 账号 %s 第 %s 条评论 DOM 解析超时，已跳过", account_id, index + 1)
                    continue

                author = str(author_text or "").strip() or f"user-{index + 1}"
                content = str(comment_text or "").strip()
                if not content:
                    continue

                scanned_count += 1
                video_id = await self._extract_video_id(item)
                result = await catcher.process_incoming_message(
                    account_id=account_id,
                    platform="douyin",
                    customer_name=author,
                    content=content,
                    source_url=self._build_source_url(video_id),
                    video_id=video_id or "",
                )
                if result.get("created"):
                    created_count += 1
                processed_results.append(result)

            self.logger.info("[私域巡逻] 账号 %s 完成抓取，共扫描 %s 条互动", account_id, scanned_count)
            return {
                "scanned_count": scanned_count,
                "created_count": created_count,
                "results": processed_results,
            }
        finally:
            try:
                await self.browser_manager.close_context(context)
            except Exception:
                self.logger.exception("[私域巡逻] 账号 %s 关闭浏览器上下文失败", account_id)

    def _resolve_comment_items(self, page):
        for selector in COMMENT_ITEM_SELECTORS:
            locator = page.locator(selector)
            try:
                return locator
            except Exception:
                continue
        return page.locator(COMMENT_ITEM_SELECTORS[0])

    async def _extract_text(self, item, selectors: tuple[str, ...], *, timeout: int) -> str:
        last_error: Exception | None = None
        for selector in selectors:
            try:
                locator = item.locator(selector).first
                wait_for = getattr(locator, "wait_for", None)
                if wait_for is not None:
                    await wait_for(timeout=timeout)
                text = await locator.inner_text(timeout=timeout)
                normalized = str(text or "").strip()
                if normalized:
                    return normalized
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                continue
        if last_error is not None:
            raise last_error
        raise PLAYWRIGHT_TIMEOUT_ERROR("未提取到评论文本")

    async def _extract_video_id(self, item) -> str | None:
        for attr_name in ("data-video-id", "data-aweme-id", "data-item-id"):
            value = await self._safe_get_attribute(item, attr_name)
            if value:
                return value

        try:
            link_locator = item.locator(VIDEO_LINK_SELECTOR).first  # Live DOM verification note.
        except Exception:
            return None

        for attr_name in ("data-video-id", "data-aweme-id", "data-item-id", "href"):
            value = await self._safe_get_attribute(link_locator, attr_name)
            if not value:
                continue
            extracted = self._extract_video_id_from_text(value)
            if extracted:
                return extracted
        return None

    async def _safe_get_attribute(self, locator, attr_name: str) -> str | None:
        getter = getattr(locator, "get_attribute", None)
        if getter is None:
            return None
        try:
            value = await getter(attr_name)
        except Exception:
            return None
        normalized = str(value or "").strip()
        return normalized or None

    def _extract_video_id_from_text(self, raw_text: str) -> str | None:
        normalized = str(raw_text or "").strip()
        if not normalized:
            return None
        if normalized.isdigit():
            return normalized
        match = VIDEO_ID_PATTERN.search(normalized)
        if match:
            return match.group(1)
        return None

    def _build_source_url(self, video_id: str | None) -> str:
        if not video_id:
            return INTERACTION_URL
        return f"{INTERACTION_URL}?video_id={video_id}"

    async def _is_gateway_error_page(self, page) -> bool:
        title_getter = getattr(page, "title", None)
        if title_getter is None:
            title = ""
        else:
            try:
                title = str(await title_getter() or "")
            except Exception:
                title = ""
        body_text = await self._safe_page_text(page)
        combined = f"{title}\n{body_text}"
        return any(marker in combined for marker in GATEWAY_ERROR_MARKERS)

    async def _wait_for_comment_surface(self, page, timeout: int) -> None:
        deadline = time.monotonic() + timeout / 1000
        while time.monotonic() < deadline:
            if await self._is_gateway_error_page(page):
                return
            for selector in COMMENT_ITEM_SELECTORS:
                try:
                    await page.locator(selector).first.wait_for(timeout=500)
                    return
                except PLAYWRIGHT_TIMEOUT_ERROR:
                    continue
                except Exception:
                    self.logger.debug("Comment surface probe failed selector=%s", selector, exc_info=True)
            await asyncio.sleep(0.25)

    async def _safe_page_text(self, page, limit: int = 2000) -> str:
        try:
            body_text = await page.locator("body").inner_text()
        except Exception:
            return ""
        return str(body_text or "")[:limit]

    async def _capture_debug_artifacts(self, page, prefix: str) -> None:
        logs_dir = Path(self.settings.logs_dir).expanduser().resolve()
        logs_dir.mkdir(parents=True, exist_ok=True)
        stamp = time_ns()
        screenshot_path = logs_dir / f"{prefix}_{stamp}.png"
        snapshot_path = logs_dir / f"{prefix}_{stamp}.json"
        try:
            await page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception:
            self.logger.exception("保存评论页调试截图失败 prefix=%s", prefix)
        try:
            payload = {
                "prefix": prefix,
                "url": page.url,
                "title": await page.title(),
                "body_preview": await self._safe_page_text(page),
            }
            snapshot_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            self.logger.exception("保存评论页调试快照失败 prefix=%s", prefix)
