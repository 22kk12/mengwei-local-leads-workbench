from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.db.session import SessionLocal
from app.models import SocialAccount
from app.publisher import BrowserManager
from app.services.log_distributor import ActionStatus, log_distributor
from app.services.matrix_rules import ACCOUNT_LEVEL_NEW, get_account_level, is_risk_account


try:
    from playwright.async_api import TimeoutError as PlaywrightTimeoutError
except ImportError:  # pragma: no cover
    class PlaywrightTimeoutError(Exception):
        pass


@dataclass(slots=True)
class WarmupConfig:
    video_count: int
    max_concurrent: int
    watch_seconds_min: int
    watch_seconds_max: int
    auto_append_zone: bool
    search_keywords: list[str]
    like_rate: int
    comment_rate: int
    follow_rate: int
    comment_corpus: list[str]


class WarmupRiskControlError(RuntimeError):
    """Raised when the platform shows captcha or risk-control prompts."""


class AccountWarmupEngine:
    """Run local web browsing actions to simulate lightweight daily account activity."""

    HOME_URL = "https://www.douyin.com/?recommend=1"
    WATCH_SECONDS_RANGE = (18, 42)
    ACCOUNT_COOLDOWN_RANGE = (900, 2700)
    SEARCH_ENTRY_SELECTORS = (
        '[data-e2e*="search"]',
        'input[type="search"]',
        'input[placeholder*="搜索"]',
    )
    VIDEO_TAB_SELECTORS = (
        'text=视频',
        '[data-e2e*="video-tab"]',
        'button:has-text("视频")',
    )
    SEARCH_RESULT_VIDEO_SELECTORS = (
        'a[href*="/video/"]',
        '[data-e2e*="video-item"] a',
        '[data-e2e*="search-result"] a',
        'div:has(video)',
    )
    SEARCH_VIDEO_LIST_SELECTORS = (
        'a[href*="/video/"]',
        '[data-e2e*="video-item"]',
        '[data-e2e*="search-result"]',
        'div:has(video)',
    )
    SEARCH_EMPTY_SELECTORS = (
        "text=暂无相关结果",
        "text=没有找到相关结果",
        "text=搜索无结果",
        "text=换个关键词试试",
    )
    RISK_CONTROL_SELECTORS = (
        "text=验证码",
        "text=滑块",
        "text=操作频繁",
        "text=安全验证",
        "text=请完成验证",
        "[class*='captcha']",
        "[class*='Captcha']",
        "[class*='verify']",
        "[class*='Verify']",
        "[id*='captcha']",
        "iframe[src*='captcha']",
        "iframe[src*='verify']",
    )
    VIDEO_FOCUS_SELECTORS = (
        "video",
        '[data-e2e*="feed"] video',
        '[class*="video"] video',
        "body",
    )
    LIKE_BUTTON_SELECTORS = (
        '[data-e2e*="like"]',
        '[data-e2e*="digg"]',
        '[aria-label*="点赞"]',
        '[aria-label*="喜欢"]',
        'button:has-text("赞")',
        '[class*="like"]',
        '[class*="digg"]',
        '.like-button',
    )
    COMMENT_TRIGGER_SELECTORS = (
        '[data-e2e*="comment"]',
        '[aria-label*="评论"]',
        'button:has-text("评论")',
        '[class*="comment"]',
    )
    COMMENT_INPUT_SELECTORS = (
        '[data-e2e="comment-input"]',
        'textarea[placeholder*="留下"]',
        'textarea[placeholder*="说点"]',
        'div[contenteditable="true"]',
    )
    COMMENT_SUBMIT_SELECTORS = (
        '[data-e2e="comment-post"]',
        'button:has-text("发送")',
        'button:has-text("发布")',
    )
    FOLLOW_BUTTON_SELECTORS = (
        '[data-e2e*="follow"]',
        '[aria-label*="关注"]',
        'button:has-text("关注")',
        '[class*="follow"]',
    )

    def __init__(
        self,
        *,
        browser_manager: BrowserManager | None = None,
        session_factory: sessionmaker[Session] | None = None,
        rng: random.Random | None = None,
        logger: logging.Logger | None = None,
        account_cooldown_range: tuple[int, int] = ACCOUNT_COOLDOWN_RANGE,
        action_logger: Any | None = None,
    ) -> None:
        self.browser_manager = browser_manager or BrowserManager()
        self.session_factory = session_factory or SessionLocal
        self.rng = rng or random.Random()
        self.logger = logger or logging.getLogger(__name__)
        self.account_cooldown_range = self._normalize_delay_range(account_cooldown_range)
        self.action_logger = action_logger or log_distributor

    def start_sync(self, account_ids: list[int], config: WarmupConfig) -> None:
        asyncio.run(self.run_batch(account_ids, config))

    async def run_batch(self, account_ids: list[int], config: WarmupConfig) -> None:
        max_concurrent = max(1, min(config.max_concurrent, len(account_ids)))
        semaphore = asyncio.Semaphore(max_concurrent)

        async def _run_with_slot(account_id: int) -> None:
            async with semaphore:
                try:
                    completed = await self.run_for_account(account_id, config)
                except Exception:  # noqa: BLE001
                    self.logger.exception("Warmup worker crashed outside account isolation account=%s", account_id)
                    completed = False
                if completed:
                    await self._sleep_with_account_cooldown(account_id)

        results = await asyncio.gather(
            *(_run_with_slot(account_id) for account_id in account_ids),
            return_exceptions=True,
        )
        for account_id, result in zip(account_ids, results, strict=False):
            if isinstance(result, Exception):
                self.logger.error(
                    "Warmup concurrent slot leaked an exception account=%s",
                    account_id,
                    exc_info=(type(result), result, result.__traceback__),
                )

    async def run_for_account(self, account_id: int, config: WarmupConfig) -> bool:
        context = None
        self._update_account_status(account_id, "warming_up")
        try:
            account = self._get_account(account_id)
            if account is None:
                raise LookupError(f"SocialAccount {account_id} does not exist")
            if is_risk_account(account):
                raise WarmupRiskControlError("risk_account is not allowed to run warmup")
            effective_config = self._build_effective_config_for_account(account, config)

            await self._report_action(account_id, "BROWSER_START", "启动独立运行环境", status="RETRY")
            context = await self.browser_manager.get_context(
                account_id=account_id,
                headless=False,
                platform=account.platform,
                account=account,
            )
            await self._report_action(account_id, "BROWSER_START", "独立运行环境已启动")
            page = context.pages[0] if context.pages else await context.new_page()
            await self._report_action(account_id, "NAVIGATE", "正在打开推荐视频流", status="RETRY")
            await page.goto(self.HOME_URL, wait_until="domcontentloaded")
            await self._report_action(account_id, "NAVIGATE", "推荐视频流加载完成")
            await page.bring_to_front()
            await self._guard_against_risk_control(page, account_id=account_id, node="home")
            await self._prepare_video_feed(page, account_id=account_id)
            await self._apply_search_strategy(page, account, effective_config)
            await self._run_warmup_loop(page, effective_config, account_id=account_id)
        except WarmupRiskControlError as exc:
            await self._report_action(account_id, "RISK_CONTROL", "检测到平台风控，本轮养号已中断", status="FAILED")
            self.logger.warning("Warmup aborted by risk-control guard account=%s: %s", account_id, exc)
            self._update_account_status(account_id, "warmup_failed")
            return False
        except PlaywrightTimeoutError as exc:
            await self._report_action(account_id, "TIMEOUT", "页面等待超时，本轮养号已安全停止", status="FAILED")
            self.logger.warning("Warmup timed out account=%s node=account_flow: %s", account_id, exc)
            self._update_account_status(account_id, "warmup_failed")
            return False
        except Exception:
            await self._report_action(account_id, "FAILED", "养号流程异常中断", status="FAILED")
            self.logger.exception("Warmup execution failed for account=%s", account_id)
            self._update_account_status(account_id, "warmup_failed")
            return False
        else:
            await self._report_action(account_id, "COMPLETE", "本轮养号任务完成")
            self._update_account_status(account_id, "connected")
            return True
        finally:
            if context is not None:
                try:
                    await self.browser_manager.close_context(context)
                    await self._report_action(account_id, "BROWSER_CLOSE", "独立运行环境已关闭")
                except Exception:
                    self.logger.exception("Failed to close warmup browser context for account=%s", account_id)

    async def _run_warmup_loop(self, page: Any, config: WarmupConfig, *, account_id: int) -> None:
        for round_index in range(1, config.video_count + 1):
            dwell_seconds = self.rng.uniform(config.watch_seconds_min, config.watch_seconds_max)
            await self._watch_current_video(page, dwell_seconds, round_index, account_id=account_id)

            if self.rng.randint(1, 100) <= config.like_rate:
                await self._human_reaction_pause(page)
                await self._try_like_current_video(page, account_id=account_id)

            if config.comment_corpus and self.rng.randint(1, 100) <= config.comment_rate:
                await self._human_reaction_pause(page)
                await self._try_comment_current_video(page, self.rng.choice(config.comment_corpus), account_id=account_id)

            if self.rng.randint(1, 100) <= config.follow_rate:
                await self._human_reaction_pause(page)
                await self._try_follow_current_video(page, account_id=account_id)

            await self._advance_to_next_video(page, account_id=account_id)

    async def _apply_search_strategy(self, page: Any, account: SocialAccount, config: WarmupConfig) -> None:
        search_terms = self._build_search_terms(account, config)
        if not search_terms:
            self.logger.info("Warmup account=%s has no search terms; staying in default feed", account.id)
            return

        keyword = self.rng.choice(search_terms)
        if not await self._try_search_keyword(page, keyword, account_id=account.id):
            return
        await self._guard_against_risk_control(page, account_id=account.id, node=f"search:{keyword}")
        await self._resolve_search_result_surface(page, keyword=keyword, account_id=account.id)

    def _build_search_terms(self, account: SocialAccount, config: WarmupConfig) -> list[str]:
        prefixes: list[str] = []
        if config.auto_append_zone:
            if account.target_city:
                prefixes.append(account.target_city.strip())
            if account.area_keyword:
                prefixes.append(account.area_keyword.strip())

        base_terms = [item.strip() for item in config.search_keywords if item.strip()]
        if not base_terms:
            fallback = " ".join(part for part in prefixes if part).strip()
            return [fallback] if fallback else []

        combined_terms: list[str] = []
        for term in base_terms:
            parts = [part for part in [*prefixes, term] if part]
            combined = "".join(parts) if config.auto_append_zone else term
            if combined:
                combined_terms.append(combined)

        seen: set[str] = set()
        deduped: list[str] = []
        for item in combined_terms:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    def _build_effective_config_for_account(self, account: SocialAccount, config: WarmupConfig) -> WarmupConfig:
        if get_account_level(account) != ACCOUNT_LEVEL_NEW:
            return config
        return replace(
            config,
            video_count=min(config.video_count, 20),
            like_rate=min(config.like_rate, 10),
            comment_rate=0,
            follow_rate=0,
        )

    async def _try_search_keyword(self, page: Any, keyword: str, *, account_id: int) -> bool:
        for selector in self.SEARCH_ENTRY_SELECTORS:
            try:
                search_input = page.locator(selector).first
                await search_input.wait_for(state="visible", timeout=1500)
                await self.my_click(search_input, account_id=account_id, action_name="SEARCH_FOCUS", detail="点击搜索框", timeout=1500)
                await self._human_reaction_pause(page)
                await self.my_fill(search_input, keyword, account_id=account_id, action_name="SEARCH_FILL", detail=f"键入关键词：{keyword}", timeout=1500)
                await self.my_press(page, "Enter", account_id=account_id, action_name="SEARCH_SUBMIT", detail=f"提交搜索：{keyword}")
                self.logger.info("Warmup searched keyword=%s by selector=%s", keyword, selector)
                await self._guard_against_risk_control(page, account_id=account_id, node="after_search_submit")
                await self._sleep_random_ms(1800, 3200)
                return True
            except PlaywrightTimeoutError:
                self.logger.debug("Warmup search selector timed out selector=%s account=%s", selector, account_id)
            except Exception:
                self.logger.debug("Warmup search selector failed selector=%s", selector, exc_info=True)
        self.logger.warning("Warmup could not submit search keyword account=%s keyword=%s", account_id, keyword)
        return False

    async def _resolve_search_result_surface(self, page: Any, *, keyword: str, account_id: int) -> bool:
        if await self._has_any_selector(page, self.SEARCH_EMPTY_SELECTORS, timeout_ms=1000):
            self.logger.warning("Warmup search has empty result account=%s keyword=%s; skip keyword", account_id, keyword)
            return False

        await self._try_switch_to_video_tab(page, account_id=account_id)
        await self._guard_against_risk_control(page, account_id=account_id, node="after_video_tab")

        if await self._has_any_selector(page, self.SEARCH_VIDEO_LIST_SELECTORS, timeout_ms=10_000):
            return await self._try_open_first_video(page, account_id=account_id)

        if await self._has_any_selector(page, self.SEARCH_EMPTY_SELECTORS, timeout_ms=500):
            self.logger.warning("Warmup search resolved to empty result account=%s keyword=%s", account_id, keyword)
            return False

        self.logger.warning(
            "Warmup search result did not expose a video list within 10s; skip keyword account=%s keyword=%s",
            account_id,
            keyword,
        )
        return False

    async def _try_switch_to_video_tab(self, page: Any, *, account_id: int) -> bool:
        for selector in self.VIDEO_TAB_SELECTORS:
            try:
                target = page.locator(selector).first
                await target.wait_for(state="visible", timeout=1200)
                await self.my_click(target, account_id=account_id, action_name="VIDEO_TAB", detail="切换到视频结果页", timeout=1500)
                self.logger.info("Warmup switched search result into video tab by selector=%s", selector)
                await self._sleep_random_ms(1200, 2500)
                return True
            except PlaywrightTimeoutError:
                self.logger.debug("Warmup video tab selector timed out selector=%s account=%s", selector, account_id)
            except Exception:
                self.logger.debug("Warmup video tab selector failed selector=%s", selector, exc_info=True)
        self.logger.warning("Warmup did not find video tab account=%s; will inspect current result page", account_id)
        return False

    async def _try_open_first_video(self, page: Any, *, account_id: int) -> bool:
        for selector in self.SEARCH_RESULT_VIDEO_SELECTORS:
            try:
                target = page.locator(selector).first
                await target.wait_for(state="visible", timeout=1600)
                await self.my_click(target, account_id=account_id, action_name="OPEN_VIDEO", detail="打开第一条视频", timeout=1500)
                self.logger.info("Warmup opened first video result by selector=%s", selector)
                await self._guard_against_risk_control(page, account_id=account_id, node="after_open_first_video")
                await self._sleep_random_ms(1500, 2800)
                return True
            except PlaywrightTimeoutError:
                self.logger.debug("Warmup first-video selector timed out selector=%s account=%s", selector, account_id)
            except Exception:
                self.logger.debug("Warmup first-video selector failed selector=%s", selector, exc_info=True)
        self.logger.warning("Warmup did not find a clickable video result account=%s", account_id)
        return False

    def _normalize_delay_range(self, delay_range: tuple[int, int]) -> tuple[int, int]:
        minimum, maximum = delay_range
        minimum = max(0, int(minimum))
        maximum = max(0, int(maximum))
        if minimum > maximum:
            minimum, maximum = maximum, minimum
        return minimum, maximum

    async def _sleep_with_account_cooldown(self, account_id: int) -> None:
        minimum, maximum = self.account_cooldown_range
        if maximum <= 0:
            return
        seconds = self.rng.randint(minimum, maximum)
        self.logger.info("Warmup account=%s enters cooldown for %s seconds", account_id, seconds)
        await asyncio.sleep(seconds)

    async def _watch_current_video(self, page: Any, dwell_seconds: float, round_index: int, *, account_id: int) -> None:
        await self._ensure_current_video_playing(page, account_id=account_id)
        self.logger.info("Warmup watching video round=%s dwell_seconds=%.1f", round_index, dwell_seconds)
        await self._report_action(account_id, "WATCH", f"停留观看第 {round_index} 条视频 {dwell_seconds:.1f} 秒")
        await self._sleep_ms(int(dwell_seconds * 1000))

    async def _ensure_current_video_playing(self, page: Any, *, account_id: int) -> None:
        try:
            video = page.locator("video").first
            await video.wait_for(state="visible", timeout=3000)
            await self.my_click(video, account_id=account_id, action_name="VIDEO_FOCUS", detail="点击当前视频以激活播放", timeout=1500)
        except PlaywrightTimeoutError:
            await self._report_action(account_id, "VIDEO_FOCUS", "未找到可见视频，继续停留后滑动", status="FAILED")
            self.logger.warning("Warmup did not find a visible video; will still dwell before swiping")
            return
        except Exception:
            self.logger.debug("Warmup video focus failed before playback activation", exc_info=True)

        try:
            await page.evaluate(
                """
                () => {
                  const video = document.querySelector('video');
                  if (!video) return false;
                  video.muted = false;
                  const result = video.play();
                  return Boolean(result);
                }
                """
            )
        except Exception:
            self.logger.debug("Warmup video play() activation failed; continuing", exc_info=True)

    async def _prepare_video_feed(self, page: Any, *, account_id: int) -> None:
        await self._sleep_ms(1500)
        for selector in self.VIDEO_FOCUS_SELECTORS:
            try:
                target = page.locator(selector).first
                await target.wait_for(state="visible", timeout=3000)
                await self.my_click(target, account_id=account_id, action_name="FEED_FOCUS", detail="聚焦视频流", timeout=1500)
                self.logger.info("Warmup feed focused by selector=%s", selector)
                return
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup focus attempt failed for selector=%s", selector, exc_info=True)

        try:
            await self._report_action(account_id, "FEED_FOCUS", "尝试坐标点击聚焦视频流", status="RETRY")
            await page.mouse.click(720, 450)
            await self._report_action(account_id, "FEED_FOCUS", "坐标点击聚焦视频流完成")
            self.logger.info("Warmup feed focused by fallback mouse click")
        except Exception:
            await self._report_action(account_id, "FEED_FOCUS", "无法聚焦视频流，继续执行", status="FAILED")
            self.logger.warning("Warmup could not focus feed; continuing", exc_info=True)

    async def _guard_against_risk_control(self, page: Any, *, account_id: int, node: str) -> None:
        if await self._has_any_selector(page, self.RISK_CONTROL_SELECTORS, timeout_ms=800):
            self.logger.warning("触发风控拦截 account=%s node=%s", account_id, node)
            raise WarmupRiskControlError(f"触发风控拦截 node={node}")

    async def _has_any_selector(self, page: Any, selectors: tuple[str, ...], *, timeout_ms: int) -> bool:
        deadline = asyncio.get_running_loop().time() + max(0, timeout_ms) / 1000
        while asyncio.get_running_loop().time() < deadline:
            remaining_ms = max(1, int((deadline - asyncio.get_running_loop().time()) * 1000))
            per_selector_timeout = min(750, remaining_ms)
            for selector in selectors:
                try:
                    target = page.locator(selector).first
                    await target.wait_for(state="visible", timeout=per_selector_timeout)
                    return True
                except PlaywrightTimeoutError:
                    continue
                except Exception:
                    self.logger.debug("Warmup optional selector check failed selector=%s", selector, exc_info=True)
            await asyncio.sleep(0)
        return False

    async def _advance_to_next_video(self, page: Any, *, account_id: int) -> None:
        await self._human_reaction_pause(page)
        wheel_offset = self.rng.randint(720, 1560)
        try:
            await self.my_wheel(page, 0, wheel_offset, account_id=account_id, action_name="SWIPE", detail="向上滑动切换视频")
            await self._sleep_random_ms(500, 1200)
        except Exception:
            await self._report_action(account_id, "SWIPE", "鼠标滚轮滑动失败，改用键盘导航", status="RETRY")
            self.logger.warning("Warmup wheel scroll failed; trying keyboard navigation", exc_info=True)

        for key in ("ArrowDown", "PageDown", "Space"):
            try:
                await self.my_press(page, key, account_id=account_id, action_name="SWIPE_KEY", detail="尝试用键盘切换视频")
                await self._sleep_random_ms(600, 1400)
                self.logger.info("Warmup advanced video by key=%s", key)
                return
            except Exception:
                self.logger.debug("Warmup key navigation failed key=%s", key, exc_info=True)

        self.logger.warning("Warmup could not advance video this round; continuing loop")

    async def _try_like_current_video(self, page: Any, *, account_id: int) -> bool:
        for selector in self.LIKE_BUTTON_SELECTORS:
            try:
                like_button = page.locator(selector).first
                await like_button.wait_for(state="visible", timeout=900)
                await self.my_click(like_button, account_id=account_id, action_name="LIKE", detail="尝试点赞", timeout=1500)
                self.logger.info("Warmup like action succeeded by selector=%s", selector)
                return True
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup like selector failed selector=%s", selector, exc_info=True)

        self.logger.warning("Warmup like button not ready in time; skip current video and continue scrolling")
        return False

    async def _try_comment_current_video(self, page: Any, content: str, *, account_id: int) -> bool:
        if not content.strip():
            return False

        for selector in self.COMMENT_TRIGGER_SELECTORS:
            try:
                trigger = page.locator(selector).first
                await trigger.wait_for(state="visible", timeout=900)
                await self.my_click(trigger, account_id=account_id, action_name="COMMENT_OPEN", detail="打开评论区", timeout=1500)
                break
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup comment trigger failed selector=%s", selector, exc_info=True)
        else:
            self.logger.warning("Warmup comment trigger not ready; skip current video")
            return False

        for selector in self.COMMENT_INPUT_SELECTORS:
            try:
                input_box = page.locator(selector).first
                await input_box.wait_for(state="visible", timeout=1200)
                await self.my_click(input_box, account_id=account_id, action_name="COMMENT_FOCUS", detail="聚焦评论输入框", timeout=1200)
                try:
                    await self.my_fill(input_box, content, account_id=account_id, action_name="COMMENT_FILL", detail="填入评论内容", timeout=1200)
                except Exception:
                    await self._report_action(account_id, "COMMENT_FILL", "常规填入失败，改用备用输入方式", status="RETRY")
                    await page.keyboard.insert_text(content)
                break
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup comment input failed selector=%s", selector, exc_info=True)
        else:
            self.logger.warning("Warmup comment input not ready; skip current video")
            return False

        for selector in self.COMMENT_SUBMIT_SELECTORS:
            try:
                submit = page.locator(selector).first
                await submit.wait_for(state="visible", timeout=900)
                await self.my_click(submit, account_id=account_id, action_name="COMMENT_SUBMIT", detail="提交评论", timeout=1200)
                self.logger.info("Warmup comment action succeeded by selector=%s", selector)
                await self._sleep_random_ms(700, 1400)
                return True
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup comment submit failed selector=%s", selector, exc_info=True)

        self.logger.warning("Warmup comment submit not ready; skip current video")
        return False

    async def _try_follow_current_video(self, page: Any, *, account_id: int) -> bool:
        for selector in self.FOLLOW_BUTTON_SELECTORS:
            try:
                button = page.locator(selector).first
                await button.wait_for(state="visible", timeout=900)
                await self.my_click(button, account_id=account_id, action_name="FOLLOW", detail="尝试关注", timeout=1500)
                self.logger.info("Warmup follow action succeeded by selector=%s", selector)
                return True
            except PlaywrightTimeoutError:
                pass
            except Exception:
                self.logger.debug("Warmup follow selector failed selector=%s", selector, exc_info=True)

        self.logger.warning("Warmup follow button not ready; skip current video")
        return False

    def _get_account(self, account_id: int) -> SocialAccount | None:
        with self.session_factory() as db:
            account = db.get(SocialAccount, account_id)
            if account is None:
                return None
            db.expunge(account)
            return account

    async def _human_reaction_pause(self, page: Any) -> None:
        await self._sleep_ms(int(self.rng.uniform(1.5, 4.0) * 1000))

    async def my_click(self, locator: Any, *, account_id: int, action_name: str, detail: str, timeout: int) -> None:
        await self._report_action(account_id, action_name, detail, status="RETRY")
        try:
            await locator.click(timeout=timeout)
        except Exception:
            await self._report_action(account_id, action_name, f"{detail} 失败", status="FAILED")
            raise
        await self._report_action(account_id, action_name, f"{detail} 成功")

    async def my_fill(self, locator: Any, value: str, *, account_id: int, action_name: str, detail: str, timeout: int) -> None:
        await self._report_action(account_id, action_name, detail, status="RETRY")
        try:
            await locator.fill(value, timeout=timeout)
        except Exception:
            await self._report_action(account_id, action_name, f"{detail} 失败", status="FAILED")
            raise
        await self._report_action(account_id, action_name, f"{detail} 成功")

    async def my_press(self, page: Any, key: str, *, account_id: int, action_name: str, detail: str) -> None:
        await self._report_action(account_id, action_name, detail, status="RETRY")
        try:
            await page.keyboard.press(key)
        except Exception:
            await self._report_action(account_id, action_name, f"{detail} 失败", status="FAILED")
            raise
        await self._report_action(account_id, action_name, f"{detail} 成功")

    async def my_wheel(self, page: Any, delta_x: int, delta_y: int, *, account_id: int, action_name: str, detail: str) -> None:
        await self._report_action(account_id, action_name, detail, status="RETRY")
        try:
            await page.mouse.wheel(delta_x, delta_y)
        except Exception:
            await self._report_action(account_id, action_name, f"{detail} 失败", status="FAILED")
            raise
        await self._report_action(account_id, action_name, f"{detail} 成功")

    async def _report_action(
        self,
        account_id: int,
        action_type: str,
        message: str,
        *,
        status: ActionStatus = "SUCCESS",
    ) -> None:
        try:
            await self.action_logger.report_action(
                account_id=account_id,
                action_type=action_type,
                message=message,
                status=status,
            )
        except Exception:
            self.logger.debug("Warmup action log report failed account=%s action=%s", account_id, action_type, exc_info=True)

    async def _sleep_ms(self, milliseconds: int) -> None:
        # [Fix] 移除了同步阻塞，保障多协程并发安全
        await asyncio.sleep(max(0, milliseconds) / 1000)

    async def _sleep_random_ms(self, minimum: int, maximum: int) -> None:
        await self._sleep_ms(self.rng.randint(minimum, maximum))

    def _update_account_status(self, account_id: int, status: str) -> None:
        with self.session_factory() as db:
            account = db.get(SocialAccount, account_id)
            if account is None:
                self.logger.warning("Warmup target account=%s no longer exists", account_id)
                return

            now = datetime.now(timezone.utc)
            account.auth_status = status
            account.last_synced_at = now
            if status == "connected":
                account.last_active_at = now
            db.commit()
