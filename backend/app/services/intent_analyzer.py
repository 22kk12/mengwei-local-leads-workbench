from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

from openai import APIConnectionError, APIError, APITimeoutError, AsyncOpenAI, OpenAIError, RateLimitError

from app.core.config import get_settings
from app.services.scrm_engine import IntentAnalyzer as RuleIntentAnalyzer


logger = logging.getLogger(__name__)


@dataclass(slots=True)
class IntentAnalysisResult:
    score: int
    intent_level: str
    summary: str

    def to_dict(self) -> dict[str, int | str]:
        return {
            "score": self.score,
            "intent_level": self.intent_level,
            "summary": self.summary,
        }


class IntentAnalyzer:
    """Use the branded LLM engine to score private-domain intent with a safe fallback."""

    SYSTEM_PROMPT = (
        "你是梦未科技的私域商机意图分析器，只负责为已授权账号收到的评论和私信做合规评分。"
        "你必须严格返回 JSON，禁止输出多余解释。"
        "评分规则如下："
        "低意向(0-30)：闲聊、打卡、表情包、路过、没有明确需求。"
        "中意向(31-70)：询问细节、功能、效果、营业时间、是否还有。"
        "高意向(71-100)：明确询问价格、怎么卖、店铺位置、预约、私信、联系方式。"
        '返回格式固定为 {"score": 85, "intent_level": "high", "summary": "明确询价"}。'
    )

    def __init__(
        self,
        *,
        client: AsyncOpenAI | None = None,
        logger_: logging.Logger | None = None,
    ) -> None:
        self.settings = get_settings()
        self.logger = logger_ or logger
        self._client = client
        self._rule_analyzer = RuleIntentAnalyzer()

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.llm_api_key.strip())

    @property
    def client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.llm_api_key,
                base_url=self.settings.llm_base_url,
                timeout=60.0,
            )
        return self._client

    async def analyze(self, text: str) -> dict[str, int | str]:
        normalized = str(text or "").strip()
        if not normalized:
            return IntentAnalysisResult(score=0, intent_level="low", summary="空白消息").to_dict()

        if not self.is_configured:
            return self._fallback(normalized).to_dict()

        try:
            response = await self.client.chat.completions.create(
                model=self.settings.llm_model_name,
                temperature=0.1,
                messages=[
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": f"请评分以下评论内容：{normalized}"},
                ],
            )
            content = response.choices[0].message.content if response.choices else ""
            return self._parse_json(content or "").to_dict()
        except (APITimeoutError, APIConnectionError, RateLimitError, APIError, OpenAIError, ValueError, KeyError) as exc:
            self.logger.warning("Intent analyzer fell back to heuristic scoring: %s", exc)
            return self._fallback(normalized).to_dict()

    def _parse_json(self, raw_content: str) -> IntentAnalysisResult:
        normalized = raw_content.strip()
        match = re.search(r"\{.*\}", normalized, re.S)
        payload_text = match.group(0) if match else normalized
        payload = json.loads(payload_text)

        score = max(0, min(100, int(payload.get("score", 0))))
        intent_level = str(payload.get("intent_level", "low")).strip().lower()
        summary = str(payload.get("summary", "")).strip() or "未给出摘要"

        if intent_level not in {"low", "medium", "high"}:
            raise ValueError("invalid intent level")

        return IntentAnalysisResult(score=score, intent_level=intent_level, summary=summary)

    def _fallback(self, text: str) -> IntentAnalysisResult:
        intent_level = self._rule_analyzer.analyze(text)
        if intent_level == "high":
            return IntentAnalysisResult(score=85, intent_level="high", summary="明确询价或索要联系方式")
        if intent_level == "medium":
            return IntentAnalysisResult(score=55, intent_level="medium", summary="询问细节或表达进一步了解意向")
        if intent_level == "spam":
            return IntentAnalysisResult(score=5, intent_level="low", summary="无效或广告内容")
        return IntentAnalysisResult(score=20, intent_level="low", summary="普通浏览或闲聊")
