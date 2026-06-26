from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine
from app.models import LocalLead, Merchant, SocialAccount
from app.scraper.douyin import DouyinPlaywrightScraper
from app.services.lead_monitor import LeadMonitor


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class FakeTextLocator:
    def __init__(self, text: str) -> None:
        self.text = text

    @property
    def first(self) -> "FakeTextLocator":
        return self

    async def inner_text(self, timeout: int = 0) -> str:
        return self.text


class FakeCommentRowLocator:
    def __init__(self, row: dict[str, str]) -> None:
        self.row = row

    def locator(self, selector: str):
        if selector == ".author-name":
            return FakeTextLocator(self.row["author"])
        if selector == ".comment-content":
            return FakeTextLocator(self.row["content"])
        raise AssertionError(f"Unexpected nested selector: {selector}")

    async def get_attribute(self, name: str) -> str | None:
        return self.row.get(name)


class FakeCommentListLocator:
    def __init__(self, rows: list[dict[str, str]], *, raise_timeout: bool = False) -> None:
        self.rows = rows
        self.raise_timeout = raise_timeout

    @property
    def first(self) -> "FakeCommentListLocator":
        return self

    async def wait_for(self, timeout: int = 0) -> None:
        if self.raise_timeout or not self.rows:
            raise TimeoutError("no comments found")

    async def count(self) -> int:
        return len(self.rows)

    def nth(self, index: int) -> FakeCommentRowLocator:
        return FakeCommentRowLocator(self.rows[index])


class FakePage:
    def __init__(self, rows: list[dict[str, str]], *, raise_timeout: bool = False) -> None:
        self.rows = rows
        self.raise_timeout = raise_timeout
        self.goto_calls: list[tuple[str, str]] = []

    async def goto(self, url: str, wait_until: str) -> None:
        self.goto_calls.append((url, wait_until))

    def locator(self, selector: str):
        if selector == ".comment-item":
            return FakeCommentListLocator(self.rows, raise_timeout=self.raise_timeout)
        raise AssertionError(f"Unexpected selector: {selector}")


class FakeContext:
    def __init__(self, page: FakePage) -> None:
        self.pages = [page]


class FakeBrowserManager:
    def __init__(self, page: FakePage) -> None:
        self.page = page
        self.closed = False
        self.calls: list[tuple[int, bool]] = []

    async def get_context(self, account_id: int, headless: bool = True) -> FakeContext:
        self.calls.append((account_id, headless))
        self.closed = False
        return FakeContext(self.page)

    async def close_context(self, context: FakeContext) -> None:
        self.closed = True


class FakeAIAnalyzer:
    async def analyze(self, text: str) -> dict[str, int | str]:
        if "vx" in text:
            return {"score": 90, "intent_level": "high", "summary": "明确索要联系方式"}
        return {"score": 20, "intent_level": "low", "summary": "普通闲聊"}


def test_douyin_scraper_scans_recent_comments_and_creates_high_intent_lead(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "douyin-scraper.db")
    rows = [
        {"author": "customer-a", "content": "vx 13800138000", "data-video-id": "987654321"},
        {"author": "customer-b", "content": "just passing by"},
    ]
    try:
        account_id = seed_account(session_factory, auth_status="connected", account_uid="douyin-scraper-1")
        fake_page = FakePage(rows)
        scraper = DouyinPlaywrightScraper(
            browser_manager=FakeBrowserManager(fake_page),
            lead_analyzer=FakeAIAnalyzer(),
        )

        with session_factory() as db:
            result = asyncio.run(scraper.scrape_recent_comments(account_id=account_id, db=db))

            assert result["scanned_count"] == 2
            assert result["created_count"] == 1
            assert db.query(LocalLead).count() == 1
            lead = db.query(LocalLead).first()
            assert lead is not None
            assert lead.lead_nickname == "customer-a"
            assert lead.intent_level == "high"
            assert lead.intent_score == 90
            assert lead.intent_summary == "明确索要联系方式"
            assert lead.video_id == "987654321"
            assert lead.source_url.endswith("video_id=987654321")
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_lead_monitor_only_processes_connected_accounts(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "lead-monitor.db")
    calls: list[int] = []

    class FakeScraper:
        async def scrape_recent_comments(self, account_id: int, db) -> dict[str, int]:
            calls.append(account_id)
            return {"scanned_count": 0, "created_count": 0}

    try:
        connected_id = seed_account(session_factory, auth_status="connected", account_uid="connected-1")
        seed_account(session_factory, auth_status="pending", account_uid="pending-1")

        monitor = LeadMonitor(
            session_factory=session_factory,
            poll_interval=60,
            account_pause_seconds=0,
            scraper_factories={"douyin": lambda: FakeScraper()},
        )

        async def run_monitor_once() -> None:
            runner = asyncio.create_task(monitor.start_loop())
            await asyncio.sleep(0.15)
            monitor.request_stop()
            await asyncio.wait_for(runner, timeout=2)

        asyncio.run(run_monitor_once())

        assert calls == [connected_id]
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def build_test_session_factory(database_file: Path):
    engine = build_engine(f"sqlite:///{database_file.as_posix()}", sql_echo=False)
    Base.metadata.create_all(engine)
    testing_session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, testing_session_local


def seed_account(session_factory, *, auth_status: str, account_uid: str) -> int:
    with session_factory() as db:
        merchant = Merchant(name=f"merchant-{account_uid}")
        account = SocialAccount(
            merchant=merchant,
            platform="douyin",
            account_uid=account_uid,
            auth_status=auth_status,
            target_city="Nanjing",
            area_keyword="Jianye",
            last_active_at=utc_now(),
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        return account.id
