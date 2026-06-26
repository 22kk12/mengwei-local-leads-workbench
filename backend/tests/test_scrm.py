from __future__ import annotations

import asyncio
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine
from app.models import LocalLead, Merchant, SocialAccount
from app.services import IntentAnalyzer, LeadCatcher


def test_intent_analyzer_scores_messages_by_contact_signals() -> None:
    analyzer = IntentAnalyzer()

    assert analyzer.analyze("vx 13800138000") == "high"
    assert analyzer.analyze("just saying hello") == "low"
    assert analyzer.analyze("https://example.com/promo") == "spam"


def test_lead_catcher_persists_high_intent_leads(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "scrm-high.db")
    try:
        account_id = seed_account(session_factory)
        with session_factory() as db:
            catcher = LeadCatcher(db)
            result = asyncio.run(
                catcher.process_incoming_message(
                    account_id=account_id,
                    platform="douyin",
                    customer_name="customer-a",
                    content="vx 13800138000",
                    source_url="https://example.com/comment/1",
                    video_id="998877",
                )
            )

            assert result["created"] is True
            assert result["intent_level"] == "high"
            assert result["intent_score"] >= 80
            assert result["lead_id"] is not None

            lead = db.get(LocalLead, result["lead_id"])
            assert lead is not None
            assert lead.lead_nickname == "customer-a"
            assert lead.intent_level == "high"
            assert lead.intent_score >= 80
            assert lead.intent_summary
            assert lead.video_id == "998877"
            assert lead.is_followed is False
            assert lead.source_url == "https://example.com/comment/1"
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_lead_catcher_ignores_low_intent_messages(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "scrm-low.db")
    try:
        account_id = seed_account(session_factory)
        with session_factory() as db:
            catcher = LeadCatcher(db)
            result = asyncio.run(
                catcher.process_incoming_message(
                    account_id=account_id,
                    platform="xiaohongshu",
                    customer_name="customer-b",
                    content="just saying hello",
                )
            )

            assert result["created"] is False
            assert result["intent_level"] == "low"
            assert db.query(LocalLead).count() == 0
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scrm_webhook_creates_lead_for_high_intent(client) -> None:
    merchant = client.post("/api/v1/merchants", json={"name": "merchant-scrm"}).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-scrm-001",
            "target_city": "Nanjing",
            "area_keyword": "Jianye",
        },
    ).json()

    response = client.post(
        "/api/scrm/webhook/test_inject",
        json={
            "account_id": account["id"],
            "platform": "douyin",
            "customer_name": "customer-c",
            "content": "vx 13800138000",
            "source_url": "https://example.com/comment/2",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["created"] is True
    assert payload["intent_level"] == "high"

    leads = client.get(f"/api/v1/local-leads?account_id={account['id']}").json()
    assert len(leads) == 1
    assert leads[0]["lead_nickname"] == "customer-c"
    assert leads[0]["source_url"] == "https://example.com/comment/2"
    assert leads[0]["intent_level"] == "high"
    assert leads[0]["intent_score"] >= 80
    assert leads[0]["intent_summary"]
    assert leads[0]["is_followed"] is False


def build_test_session_factory(database_file: Path):
    engine = build_engine(f"sqlite:///{database_file.as_posix()}", sql_echo=False)
    Base.metadata.create_all(engine)
    testing_session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    return engine, testing_session_local


def seed_account(session_factory) -> int:
    with session_factory() as db:
        merchant = Merchant(name="merchant-seed")
        account = SocialAccount(
            merchant=merchant,
            platform="douyin",
            account_uid="account-seed",
            target_city="Nanjing",
            area_keyword="Jianye",
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        return account.id
