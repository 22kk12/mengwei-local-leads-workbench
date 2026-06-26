from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models import SocialAccount
from app.scraper import DouyinPlaywrightScraper
from app.services.intent_analyzer import IntentAnalyzer as AIIntentAnalyzer
from app.services.license_context import get_active_license_id


SessionFactory = Callable[[], Session]
ScraperFactory = Callable[[], object]


class LeadMonitor:
    """Background polling monitor that scans authorized accounts for new private leads."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory = SessionLocal,
        poll_interval: float = 900.0,
        account_pause_seconds: float = 10.0,
        scraper_factories: dict[str, ScraperFactory] | None = None,
        intent_analyzer: AIIntentAnalyzer | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.poll_interval = max(60.0, poll_interval)
        self.account_pause_seconds = max(0.0, account_pause_seconds)
        self.intent_analyzer = intent_analyzer or AIIntentAnalyzer()
        self.logger = logger or logging.getLogger(__name__)
        self.scraper_factories = scraper_factories or {"douyin": self._build_douyin_scraper}
        self._stop_event = asyncio.Event()

    async def start_loop(self) -> None:
        """Continuously poll active accounts and scrape their latest interactions."""

        self._stop_event.clear()
        self.logger.info(
            "私域巡逻器已启动，poll_interval=%s account_pause_seconds=%s",
            self.poll_interval,
            self.account_pause_seconds,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    accounts = await asyncio.to_thread(self._fetch_monitorable_accounts_sync)
                    for account in accounts:
                        if self._stop_event.is_set():
                            break
                        await self._process_account(account)
                        if self.account_pause_seconds > 0 and not self._stop_event.is_set():
                            await self._wait_or_stop(self.account_pause_seconds)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self.logger.exception("[私域巡逻] 监控循环出现未处理异常")

                sleep_seconds = self._next_cycle_sleep_seconds()
                self.logger.debug("[私域巡逻] 下一轮巡检将在 %s 秒后启动", sleep_seconds)
                await self._wait_or_stop(sleep_seconds)
        finally:
            self.logger.info("私域巡逻器已停止")

    def request_stop(self) -> None:
        """Signal the monitor loop to stop on the next wake-up."""

        self._stop_event.set()

    async def _process_account(self, account: SocialAccount) -> None:
        scraper = self._build_scraper(account.platform)
        if scraper is None:
            self.logger.warning(
                "[私域巡逻] 账号 %s 的平台 %s 暂无匹配抓取器，已跳过",
                account.account_uid,
                account.platform,
            )
            return

        try:
            with self.session_factory() as db:
                await scraper.scrape_recent_comments(account.id, db)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.logger.exception("[私域巡逻] 账号 %s 平台 %s 抓取失败", account.account_uid, account.platform)

    def _build_scraper(self, platform: str | None):
        normalized_platform = str(platform or "").strip().lower()
        factory = self.scraper_factories.get(normalized_platform)
        if factory is None:
            return None
        return factory()

    def _build_douyin_scraper(self) -> DouyinPlaywrightScraper:
        return DouyinPlaywrightScraper(lead_analyzer=self.intent_analyzer, logger=self.logger)

    def _fetch_monitorable_accounts_sync(self) -> list[SocialAccount]:
        with self.session_factory() as db:
            statement = select(SocialAccount).where(SocialAccount.auth_status.in_(("connected", "active")))
            active_license_id = get_active_license_id()
            if active_license_id is not None:
                statement = statement.where(
                    or_(
                        SocialAccount.license_id == active_license_id,
                        SocialAccount.license_id.is_(None),
                    )
                )
            statement = statement.order_by(SocialAccount.last_active_at.desc().nullslast(), SocialAccount.id.asc())
            accounts = list(db.scalars(statement))
            db.expunge_all()
            return accounts

    def _next_cycle_sleep_seconds(self) -> int:
        minimum = int(self.poll_interval)
        maximum = max(minimum, int(self.poll_interval * 1.15))
        return random.randint(minimum, maximum)

    async def _wait_or_stop(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return


MonitorEngine = LeadMonitor
