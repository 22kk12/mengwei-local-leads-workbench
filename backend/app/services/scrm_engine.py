from __future__ import annotations

import inspect
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import LocalLead, SocialAccount


ALERT_RED = "\033[91m"
ALERT_YELLOW = "\033[93m"
ALERT_RESET = "\033[0m"


class IntentAnalyzer:
    """Use lightweight keyword groups and regex rules to score local-business intent."""

    HIGH_INTENT = (
        "多少钱",
        "怎么收费",
        "价格",
        "报价",
        "怎么约",
        "怎么买",
        "地址",
        "在哪",
        "怎么走",
        "联系",
        "电话",
        "微信",
        "加微",
        "预约",
        "有空去",
        "私我",
        "私信",
        "想买",
        "到店",
        "能看货吗",
    )
    MEDIUM_INTENT = (
        "好看",
        "不错",
        "想了解",
        "求推荐",
        "营业时间",
        "案例",
        "有活动吗",
        "还有吗",
        "我想看看",
        "私",
        "能发我吗",
    )
    PHONE_PATTERN = re.compile(r"1[3-9]\d{9}")
    WECHAT_PATTERN = re.compile(r"(微信|vx|v信|wechat)", re.IGNORECASE)
    URL_ONLY_PATTERN = re.compile(r"^(?:https?://\S+|www\.\S+|\W+)$", re.IGNORECASE)

    def analyze(self, text: str) -> str:
        normalized = self._normalize(text)
        if not normalized:
            return "spam"
        if self.URL_ONLY_PATTERN.fullmatch(normalized):
            return "spam"
        if self._match_keywords(normalized, self.HIGH_INTENT) or self._match_high_signal_patterns(normalized):
            return "high"
        if self._match_keywords(normalized, self.MEDIUM_INTENT):
            return "medium"
        return "low"

    def extract_keywords(self, text: str) -> list[str]:
        normalized = self._normalize(text)
        if not normalized:
            return []

        matches: list[str] = []
        matches.extend(self._find_keyword_hits(normalized, self.HIGH_INTENT))
        matches.extend(self._find_keyword_hits(normalized, self.MEDIUM_INTENT))
        if self.PHONE_PATTERN.search(normalized):
            matches.append("手机号")
        if self.WECHAT_PATTERN.search(normalized):
            matches.append("微信")

        seen: set[str] = set()
        deduped: list[str] = []
        for item in matches:
            if item not in seen:
                seen.add(item)
                deduped.append(item)
        return deduped

    def _normalize(self, text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "").strip().lower())

    def _match_keywords(self, text: str, keywords: tuple[str, ...]) -> bool:
        return any(keyword.lower() in text for keyword in keywords)

    def _find_keyword_hits(self, text: str, keywords: tuple[str, ...]) -> list[str]:
        return [keyword for keyword in keywords if keyword.lower() in text]

    def _match_high_signal_patterns(self, text: str) -> bool:
        return bool(self.PHONE_PATTERN.search(text) or self.WECHAT_PATTERN.search(text))


class LeadCatcher:
    """Persist medium/high-value leads captured from comments or DMs."""

    def __init__(
        self,
        db: Session,
        *,
        analyzer: Any | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.db = db
        self.analyzer = analyzer or IntentAnalyzer()
        self.rule_analyzer = IntentAnalyzer()
        self.logger = logger or logging.getLogger(__name__)

    async def process_incoming_message(
        self,
        account_id: int,
        platform: str,
        customer_name: str,
        content: str,
        source_url: str = "",
        video_id: str = "",
    ) -> dict[str, Any]:
        account = self.db.get(SocialAccount, account_id)
        if account is None:
            raise LookupError(f"SocialAccount {account_id} does not exist")

        normalized_content = str(content or "").strip()
        normalized_platform = str(platform or "").strip().lower()
        normalized_customer = str(customer_name or "").strip() or "匿名客户"
        normalized_source_url = str(source_url or "").strip()
        normalized_video_id = str(video_id or "").strip()

        intent_payload = await self._analyze_intent(normalized_content)
        intent_level = str(intent_payload["intent_level"])
        intent_score = int(intent_payload["intent_score"])
        intent_summary = str(intent_payload["intent_summary"])
        matched_keywords = self.rule_analyzer.extract_keywords(normalized_content)

        if intent_level not in {"high", "medium"}:
            self.logger.debug(
                "[SCRM] 忽略低意向消息 account=%s platform=%s customer=%s intent=%s",
                account_id,
                normalized_platform,
                normalized_customer,
                intent_level,
            )
            return {
                "created": False,
                "intent_level": intent_level,
                "intent_score": intent_score,
                "intent_summary": intent_summary,
                "lead_id": None,
                "matched_keywords": matched_keywords,
                "message": "消息意向较低，已忽略。",
            }

        duplicate_lead = self._find_duplicate_lead(
            account_id=account_id,
            customer_name=normalized_customer,
            content=normalized_content,
        )
        if duplicate_lead is not None:
            self.logger.debug("[SCRM] 跳过重复线索 account=%s customer=%s", account_id, normalized_customer)
            return {
                "created": False,
                "intent_level": intent_level,
                "intent_score": getattr(duplicate_lead, "intent_score", intent_score),
                "intent_summary": getattr(duplicate_lead, "intent_summary", intent_summary),
                "lead_id": duplicate_lead.id,
                "matched_keywords": matched_keywords,
                "message": "重复线索已跳过。",
            }

        lead = LocalLead(
            license_id=account.license_id,
            account_id=account_id,
            source_platform=normalized_platform,
            source_channel="comment",
            source_url=normalized_source_url or None,
            video_id=normalized_video_id or None,
            lead_nickname=normalized_customer,
            message_content=normalized_content,
            intent_level=intent_level,
            intent_score=intent_score,
            intent_summary=intent_summary,
            intent_keywords=matched_keywords,
            conversion_status="new",
            is_followed=False,
            owner_name=account.display_name or account.login_name,
        )

        try:
            self.db.add(lead)
            self.db.commit()
            self.db.refresh(lead)
        except Exception:
            self.db.rollback()
            self.logger.exception(
                "[SCRM] 线索入库失败 account=%s platform=%s customer=%s",
                account_id,
                normalized_platform,
                normalized_customer,
            )
            raise

        color = ALERT_RED if intent_level == "high" else ALERT_YELLOW
        level_label = "高意向" if intent_level == "high" else "中意向"
        self.logger.warning(
            "%s🚨 [线索警报] 账号ID %s 捕获%s客户 %s：%s%s",
            color,
            account_id,
            level_label,
            normalized_customer,
            normalized_content,
            ALERT_RESET,
        )
        return {
            "created": True,
            "intent_level": intent_level,
            "intent_score": intent_score,
            "intent_summary": intent_summary,
            "lead_id": lead.id,
            "matched_keywords": matched_keywords,
            "message": "线索已成功入库。",
        }

    async def _analyze_intent(self, content: str) -> dict[str, str | int]:
        analyzer_result = self.analyzer.analyze(content)
        if inspect.isawaitable(analyzer_result):
            analyzer_result = await analyzer_result

        if isinstance(analyzer_result, str):
            return self._from_rule_level(analyzer_result)

        if isinstance(analyzer_result, dict):
            return {
                "intent_level": self._normalize_level(analyzer_result.get("intent_level")),
                "intent_score": self._normalize_score(analyzer_result.get("score")),
                "intent_summary": str(analyzer_result.get("summary") or "未给出摘要"),
            }

        if hasattr(analyzer_result, "intent_level"):
            return {
                "intent_level": self._normalize_level(getattr(analyzer_result, "intent_level")),
                "intent_score": self._normalize_score(getattr(analyzer_result, "score", 0)),
                "intent_summary": str(getattr(analyzer_result, "summary", "") or "未给出摘要"),
            }

        return self._from_rule_level(self.rule_analyzer.analyze(content))

    def _from_rule_level(self, intent_level: str) -> dict[str, str | int]:
        normalized_level = self._normalize_level(intent_level)
        if normalized_level == "high":
            return {"intent_level": "high", "intent_score": 85, "intent_summary": "明确询价或索要联系方式"}
        if normalized_level == "medium":
            return {"intent_level": "medium", "intent_score": 55, "intent_summary": "在咨询细节或表达了解意向"}
        return {"intent_level": "low", "intent_score": 20, "intent_summary": "普通浏览或闲聊"}

    def _normalize_level(self, raw_level: Any) -> str:
        normalized = str(raw_level or "low").strip().lower()
        if normalized not in {"high", "medium", "low"}:
            return "low"
        return normalized

    def _normalize_score(self, raw_score: Any) -> int:
        try:
            score = int(raw_score)
        except (TypeError, ValueError):
            score = 0
        return max(0, min(100, score))

    def _find_duplicate_lead(self, *, account_id: int, customer_name: str, content: str) -> LocalLead | None:
        statement = select(LocalLead).where(
            LocalLead.account_id == account_id,
            LocalLead.lead_nickname == customer_name,
            LocalLead.message_content == content,
        )
        return self.db.scalar(statement)
