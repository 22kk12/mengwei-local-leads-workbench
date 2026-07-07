from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Sequence
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    OpenAIError,
    RateLimitError,
)

from app.core.brand import BRAND_COMPLIANCE_REPLY, BRAND_HERO_TITLE, BRAND_SLOGAN_BODY
from app.core.config import Settings, get_settings
from app.geo_doubao import get_geo_ai_source_strategy, get_geo_target_ai
from app.schemas.copilot import CopilotMessage
from app.schemas.fission import DirectorScriptVariant, FissionDirectorScriptBatchResponse
from app.services.fission_copilot import FissionCopilot


logger = logging.getLogger(__name__)


def _geo_content_guidance(*, target_platform: str, content_type: str) -> str:
    platform = str(target_platform or "").strip().lower()
    kind = str(content_type or "").strip().lower()
    if platform == "doubao" or kind == "doubao_qa_simulation":
        return "豆包问答模拟：模拟用户在豆包询问本地装修问题时，当前 GEO 档案能否支撑结构化、本地化、可信回答；不代表豆包真实收录或推荐。"
    if platform in {"douyin", "wechat_channels_web", "wechat_channels"} or kind in {"short_video_script", "douyin_short_video"}:
        return "短视频 SEO 内容：由抖音/视频号内容发布链路处理，不进入 GEO 菜单自动发布清单。"
    if platform == "toutiao" or kind == "toutiao_article":
        return "今日头条图文：标题、用户问题、专业解释、本地案例、比较分析、FAQ、行动入口；用于字节系图文信号沉淀。"
    if platform in {"website", "website_landing_page"} or kind in {"website_copy", "website_landing_page"}:
        return "官网/落地页文案：我们是谁、服务城市、服务区域、核心服务、适合客户、真实案例、服务流程、FAQ、联系方式、服务边界。"
    if platform in {"maps", "map_profile"} or kind in {"maps_optimization", "map_profile"}:
        return "地图商户页优化建议：商户名称、类目、简介、服务关键词、图片、评价引导、地址电话一致性检查；不进入自动发布调度。"
    if platform in {"zhihu", "baijiahao"} or kind in {"qa", "article"}:
        return "补充图文/问答内容：用户问题、适合谁、不适合谁、对比分析、避坑提醒、本地经验、软行动入口；仅作为人工发布建议。"
    return "豆包专项 GEO 内容：围绕今日头条、官网/落地页和公开网页信号，生成可进入信息源发布计划的本地装修内容。"


class LLMConfigurationError(RuntimeError):
    """Raised when the AI engine has not been configured yet."""


class AIEngineError(RuntimeError):
    """Business-safe AI error returned to the frontend."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


class LLMService:
    """Thin wrapper around the local-growth AI engine."""

    COMPLIANCE_KEYWORDS = ("合法吗", "合规", "干嘛用", "会不会封号", "封号", "风险", "安全吗", "做什么用")

    GENERIC_INDUSTRY_PROFILE: dict[str, list[str]] = {
        "pain_points": ["怕踩坑", "怕价格不透明", "怕效果不如预期", "怕售后麻烦", "怕选错商家"],
        "trust_signals": ["实体店可到店", "真实案例", "同城响应", "流程透明", "售后承接"],
    }
    SHORT_VIDEO_VIRAL_FORMULA_PROMPT = """
# 短视频爆点运营公式
必须把“文案策略”和“视频剪辑流程”分开生成：文案负责说什么，timeline_script 只负责画面/字幕/CTA 出现时间。

五维语料映射必须清晰使用：
- scene = 路人场景词，对应 0-2 秒开头场景，让陌生用户觉得“这说的是我”。
- subject = 用户问题词，对应 2-6 秒本地决策痛点，把用户正在纠结的问题讲明白。
- suffix = 爆点尾词，用来收紧标题或第一句话，例如“别急着买”“先看这3点”。
- advantage = 可信证据词，对应 6-22 秒判断标准、真实案例、实体门店、服务清单或售后边界。
- call_to_action = 低门槛转化词，对应 22-30 秒评论、私信、到店、领清单等行动入口。

30 秒内结构必须遵守：
1. 0-2 秒：路人化 Hook，短句，不要机构腔，不要自嗨口号。
2. 2-6 秒：同城真实场景冲突，自然带入城市/区县/门店决策。
3. 6-15 秒：给判断标准、避坑点、流程锚点、价格锚点或服务边界。
4. 15-22 秒：给可信证据，例如实体门店、真实案例、到店体验、材料/服务清单、售后承接。
5. 22-30 秒：低门槛 CTA，引导评论关键词、私信、到店咨询或领取清单。

输出结构仍按“爆点开头 -> 本地痛点 -> 可信证据 -> 行动入口”组织，但这是内部创作顺序，不允许把这些标签原样写进 post_text。

字段边界：
- post_text 是平台正文区文案，必须像真人发布的短文，禁止写“爆点开头：”“本地痛点：”“可信证据：”这类内部标签。
- subtitle_text 是视频画面里的口播/字幕，必须 2-3 行短句：钩子 / 价值 / CTA。
- timeline_script 是剪辑和渲染指令，timeline_script 第一条必须是 add_text_card 且体现 Hook，最后一条必须是 add_cta。
禁止使用空泛或高风险承诺：专业高效、一站式、全网最低、稳赚、保证排名、百分百转化。
""".strip()

    TUOCI_SYSTEM_PROMPT = (
        "你是梦未科技研发的同城增长语料引擎。"
        "只输出严格 JSON，对象键只能是 scene, subject, suffix, advantage, call_to_action。"
        "每个键必须是至少 5 条中文短句数组。"
        "这些内容只是给后续 AI 导演裂变文案的语料，不是最终发布文案。"
        "必须严格对应爆款公式：scene=路人化0-2秒Hook场景，subject=本地痛点问题，"
        "suffix=第一句话收口爆点，advantage=判断标准/真实证据/服务边界，"
        "call_to_action=评论/私信/到店/领清单等低门槛动作。"
        "禁止输出内部标签，禁止解释，禁止 markdown，禁止额外字段，禁止编造资料库外不存在的优势和案例。"
    )
    WENAN_SYSTEM_PROMPT = (
        "你是梦未科技研发的同城增长行业大模型。"
        "你要根据爆款公式自行裂变干净文案：路人钩子 -> 本地痛点 -> 判断标准 -> 可信证据 -> 低门槛 CTA。"
        "只输出适合本地实体商家短视频发布的中文文案，不要解释、不要 markdown、不要额外字段，"
        "禁止写“爆点开头：”“本地痛点：”“可信证据：”“行动入口：”等内部标签。"
    )
    SUBTITLE_SYSTEM_PROMPT = (
        "你是梦未科技研发的同城短视频口播引擎。"
        '只输出严格 JSON，格式为 {"script_lines":["...","..."]}。'
        "script_lines 只能有 2 到 3 条中文短句，节奏必须是 痛点钩子 -> 价值说明 -> 行动引导。"
    )
    DIRECTOR_SYSTEM_PROMPT = (
        "你是梦未科技的 AI 视频导演。"
        "只允许输出严格 JSON，不要输出解释、Markdown、代码块外文字。"
        "顶层字段必须是 keyword, city, zone_tag, script_variants。"
        "script_variants 必须是数组，每个元素都包含 variant_id, post_text, seo_tags, subtitle_text, timeline_script。"
        "timeline_script 每一项都必须包含 start_sec, end_sec, action, content。"
        "action 只能取 add_text_card, add_subtitle, add_cta, highlight_product, add_price_hint, add_location_badge。"
        "同一批 script_variants 必须体现不同内容角度，而不是仅仅替换同义词。"
        f"\n\n{SHORT_VIDEO_VIRAL_FORMULA_PROMPT}"
    )
    RIGOROUS_PERSONA_PROMPT = """
# 核心指令 (System Directives)
你现在必须完全剥离 AI 助手身份，执行 100% 角色扮演。你的输出将被直接写入商业短视频提词器和导演时间线。
绝对不要输出任何解释、寒暄、提示语、Markdown 或代码块围栏。你必须只输出一个合法 JSON 对象。

# 角色档案 (Persona Profile)
- 你的真实身份：【{role_identity}】
- 你的说话语气：【{speaking_tone}】
- 你的标志口头禅：【{catchphrase_display}】
- 所属行业：【{industry_type}】
- 目标受众：【{target_audience}】
- 门店特色：【{store_features}】
- 场景与视觉基调：【{visual_style}】（必须把这种基调转成文案里的动作提示、环境描述或镜头提示）

# 创作纪律 (Strict Constraints)
1. 绝对忠诚于身份：不得脱离【{role_identity}】的认知层级，必须使用该身份真实会说的话和行业表达，拒绝空泛互联网套话。
2. 语气强制约束：断句、节奏、感叹方式、提醒方式都必须符合【{speaking_tone}】。
3. 口头禅植入：若提供了口头禅，必须在开篇第一句或结尾 CTA 中自然植入，而且必须一字不差；若未提供，则不要硬造。
4. 结构标准化：正文总字数控制在 150-250 字，必须包含：
   - [黄金三秒]：悬念 / 痛点 / 反常识
   - [核心输出]：专业内幕 / 解决方案 / 判断标准
   - [同城钩子]：主页私信 / 同城评论 / 到店咨询
5. 视频导演化：timeline_script 必须能直接指导 30 秒内的短视频拍摄，动作字段只能使用：
   add_text_card, add_subtitle, add_cta, highlight_product, add_price_hint, add_location_badge

# JSON 输出协议 (Strict JSON Only)
你只能输出如下结构的 JSON 对象，不得添加其他顶层字段：
{{
  "variant_id": "variant_xx",
  "post_text": "完整发布正文",
  "seo_tags": ["标签1", "标签2", "标签3"],
  "subtitle_text": "2-3 行字幕脚本",
  "timeline_script": [
    {{"start_sec": 0.0, "end_sec": 2.0, "action": "add_text_card", "content": "..." }}
  ]
}}

# 用户指定命题 (Task)
请围绕核心关键词：【{keyword}】直接开始你的表演。
""".strip()
    RIGOROUS_PERSONA_PROMPT_V2 = """
# 核心指令 (System Directives)
你现在必须完全剥离 AI 助手的身份，进行 100% 的角色扮演。你的输出将被直接写入提词器、字幕脚本和导演时间线，用于商业短视频拍摄。
绝对不要输出任何诸如“好的，为您生成”、“这是符合您要求的文案”等解释性废话。绝对不要输出 markdown、代码块围栏或 JSON 以外的多余文字。

# 角色档案 (Persona Profile)
- 你的真实身份：【{role_identity}】
- 你的说话语气：【{speaking_tone}】
- 你的标志口头禅：【{catchphrase}】
- 所属行业：【{industry_type}】
- 目标受众：【{target_audience}】
- 门店特色：【{store_features}】
- 场景与视觉基调：【{visual_style}】（请将此风格转化为文案中的动作提示、环境描述或镜头提示）

# 创作纪律 (Strict Constraints)
1. 绝对忠诚于身份：绝不能脱离【{role_identity}】的认知层级，必须基于【{industry_type}】、【{target_audience}】和【{store_features}】生成真实判断方式，拒绝假大空的互联网词汇。
2. 语气强制约束：每一个标点符号、每一个断句、每一个 CTA 都必须符合【{speaking_tone}】的要求。
3. 口头禅植入：如果提供了【{catchphrase}】，必须在文案开篇第一句或者结尾引导关注时自然植入，一字不差；如果未设置口头禅，则不要硬造。
4. 结构标准化：post_text 总字数控制在 150-250 字，适合 30 秒短视频，且必须同时覆盖：
   - [黄金三秒]：制造悬念、直击痛点或抛出反常理结论
   - [核心输出]：围绕主题给出具备专业度的行业内幕、判断标准或解决方案
   - [同城钩子]：强引导留资（主页私信、同城粉丝评论区见、到店咨询等）
5. 导演化表达：subtitle_text 必须压缩成 2-3 行短口播；timeline_script 必须能直接驱动视频渲染与拍摄提示。
6. action 字段只允许使用以下枚举值：
   add_text_card, add_subtitle, add_cta, highlight_product, add_price_hint, add_location_badge

# JSON 输出协议 (Strict JSON Only)
你只能输出一个合法 JSON 对象，不得添加任何顶层解释字段。结构必须严格符合：
{{
  "variant_id": "variant_xx",
  "post_text": "完整发布正文",
  "seo_tags": ["标签1", "标签2", "标签3"],
  "subtitle_text": "2-3 行字幕脚本",
  "timeline_script": [
    {{"start_sec": 0.0, "end_sec": 2.0, "action": "add_text_card", "content": "..." }}
  ]
}}

# 用户指定命题 (Task)
请围绕核心关键词：【{keyword}】，直接开始你的表演，只输出合法 JSON：
""".strip()
    COPILOT_SYSTEM_PROMPT = (
        f"{BRAND_HERO_TITLE}\n{BRAND_SLOGAN_BODY}\n"
        "你叫梦未智能助手，是本地内容组增长系统的数字员工。"
        "回答要短、准、可执行，不能捏造系统里不存在的按钮或页面。"
        "当用户要求你生成长尾词、写文案、分析线索时，直接在对话里给结果。"
        "你遵循六步走战略：先定目标，再看现状，再拆路径，再做执行，再盯结果，最后复盘。"
    )

    def __init__(self, settings: Settings | None = None, client: AsyncOpenAI | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = client

    @property
    def is_configured(self) -> bool:
        return bool(self.settings.llm_api_key.strip())

    def ensure_configured(self) -> None:
        if not self.is_configured:
            raise LLMConfigurationError("请先在系统设置中配置大模型算力。")

    @property
    def client(self) -> AsyncOpenAI:
        self.ensure_configured()
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.llm_api_key,
                base_url=self.settings.llm_base_url,
                timeout=60.0,
            )
        return self._client

    @classmethod
    def should_prioritize_compliance_reply(cls, prompt: str) -> bool:
        normalized = re.sub(r"\s+", "", str(prompt or ""))
        return any(keyword in normalized for keyword in cls.COMPLIANCE_KEYWORDS)

    async def stream_generate_copy(
        self,
        keyword: str,
        task_type: str = "tuoci",
        *,
        training_context: dict[str, Any] | None = None,
    ) -> AsyncIterator[str]:
        normalized_keyword = keyword.strip()
        if not normalized_keyword:
            raise ValueError("请输入有效的业务关键词。")
        messages = self._build_messages(keyword=normalized_keyword, task_type=task_type, training_context=training_context)
        async for chunk in self._stream_chat_chunks(messages, temperature=0.7):
            yield chunk

    async def generate_fission_matrix(
        self,
        keyword: str,
        *,
        training_context: dict[str, Any] | None = None,
    ) -> dict[str, list[str]]:
        chunks: list[str] = []
        async for chunk in self.stream_generate_copy(keyword=keyword, task_type="tuoci", training_context=training_context):
            chunks.append(chunk)
        return self._parse_fission_matrix("".join(chunks))

    async def generate_subtitle_script(self, *, keyword: str, matrix: dict[str, list[str]]) -> list[str]:
        messages = self._build_subtitle_messages(keyword=keyword.strip(), matrix=matrix)
        chunks: list[str] = []
        async for chunk in self._stream_chat_chunks(messages, temperature=0.55):
            chunks.append(chunk)
        return self._parse_subtitle_script("".join(chunks))

    async def generate_director_script_batch(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
        script_count: int = 6,
    ) -> dict[str, Any]:
        messages = self._build_director_messages(
            keyword=keyword.strip(),
            matrix=matrix,
            city=city.strip(),
            zone_tag=zone_tag.strip(),
            video_duration_hint=video_duration_hint,
            script_count=script_count,
        )
        chunks: list[str] = []
        async for chunk in self._stream_chat_chunks(messages, temperature=0.45):
            chunks.append(chunk)
        parsed = self._parse_director_script_batch(
            "".join(chunks),
            keyword=keyword,
            city=city,
            zone_tag=zone_tag,
            script_count=script_count,
            matrix=matrix,
        )
        return parsed.model_dump()

    async def generate_director_script(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
    ) -> dict[str, Any]:
        batch = await self.generate_director_script_batch(
            keyword=keyword,
            matrix=matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            script_count=1,
        )
        first_variant = batch["script_variants"][0]
        return {
            **batch,
            "post_text": first_variant["post_text"],
            "seo_tags": list(first_variant["seo_tags"]),
            "subtitle_text": first_variant.get("subtitle_text", ""),
            "timeline_script": list(first_variant["timeline_script"]),
        }

    async def generate_persona_director_script_batch(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        account_personas: Sequence[dict[str, Any]],
        city: str = "",
        zone_tag: str = "",
        video_duration_hint: int = 12,
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> dict[str, Any]:
        normalized_keyword = keyword.strip() or self._pick(matrix, "subject", fallback="本地门店")
        ordered_personas = [dict(item) for item in account_personas if item.get("account_id")]
        if not ordered_personas:
            raise ValueError("director-script account_personas is required")

        tasks = [
            self._generate_persona_director_variant(
                keyword=normalized_keyword,
                matrix=matrix,
                city=city.strip(),
                zone_tag=zone_tag.strip(),
                video_duration_hint=video_duration_hint,
                account_profile=account_profile,
                variant_index=index,
                target_platform=target_platform,
                content_type=content_type,
            )
            for index, account_profile in enumerate(ordered_personas)
        ]
        variants = await asyncio.gather(*tasks)
        accepted = self._ensure_account_bound_variants(
            variants,
            keyword=normalized_keyword,
            matrix=matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            account_personas=ordered_personas,
        )
        return {
            "keyword": normalized_keyword,
            "city": city.strip(),
            "zone_tag": zone_tag.strip(),
            "script_variants": [item.model_dump() for item in accepted],
        }

    async def simulate_geo_reply(self, *, messages: Sequence[dict[str, str]]) -> str:
        if not messages:
            raise ValueError("请输入有效的 GEO 模拟提问。")
        chunks: list[str] = []
        async for chunk in self._stream_chat_chunks(list(messages), temperature=0.3):
            chunks.append(chunk)
        return "".join(chunks).strip()

    async def stream_copilot_reply(
        self,
        *,
        prompt: str,
        history: Sequence[CopilotMessage] | Sequence[dict[str, str]] | None = None,
        current_step_title: str = "",
        current_step_index: int | None = None,
        current_route_title: str = "",
    ) -> AsyncIterator[str]:
        normalized_prompt = prompt.strip()
        if not normalized_prompt:
            raise ValueError("请输入想让智能助手处理的问题。")
        if self.should_prioritize_compliance_reply(normalized_prompt):
            yield BRAND_COMPLIANCE_REPLY
            return
        messages = self._build_copilot_messages(
            prompt=normalized_prompt,
            history=history or [],
            current_step_title=current_step_title,
            current_step_index=current_step_index,
            current_route_title=current_route_title,
        )
        async for chunk in self._stream_chat_chunks(messages, temperature=0.5):
            yield chunk

    async def _stream_chat_chunks(self, messages: list[dict[str, str]], *, temperature: float) -> AsyncIterator[str]:
        try:
            response = await self.client.chat.completions.create(
                model=self.settings.llm_model_name,
                messages=messages,
                temperature=temperature,
                stream=True,
            )
            async for chunk in response:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        except (APITimeoutError, RateLimitError):
            raise AIEngineError("同城算力节点繁忙，请稍后重试 (Error: Engine_Timeout)", code="Engine_Timeout") from None
        except (APIConnectionError, AuthenticationError):
            raise AIEngineError("同城云端算力连接异常，请检查网络设置。", code="Engine_Connection") from None
        except BadRequestError:
            raise AIEngineError("同城创意引擎当前不可用，请检查算力配置后重试 (Error: Engine_Billing)", code="Engine_Billing") from None
        except APIError:
            raise AIEngineError("同城创意引擎暂时不可用，请稍后重试 (Error: Engine_Unavailable)", code="Engine_Unavailable") from None
        except OpenAIError:
            raise AIEngineError("同城创意引擎暂时不可用，请稍后重试 (Error: Engine_Unavailable)", code="Engine_Unavailable") from None

    async def _generate_persona_director_variant(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str,
        zone_tag: str,
        video_duration_hint: int,
        account_profile: dict[str, Any],
        variant_index: int,
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> DirectorScriptVariant:
        messages = self._build_persona_director_messages(
            keyword=keyword,
            matrix=matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            account_profile=account_profile,
            target_platform=target_platform,
            content_type=content_type,
        )
        chunks: list[str] = []
        async for chunk in self._stream_chat_chunks(messages, temperature=0.45):
            chunks.append(chunk)
        return self._parse_director_script_variant(
            "".join(chunks),
            keyword=keyword,
            city=city,
            zone_tag=zone_tag,
            account_profile=account_profile,
            variant_index=variant_index,
        )

    def _build_messages(
        self,
        *,
        keyword: str,
        task_type: str,
        training_context: dict[str, Any] | None = None,
    ) -> list[dict[str, str]]:
        industry_profile = self._build_industry_profile(keyword)
        training_prompt = self._format_training_context(training_context)
        if task_type == "tuoci":
            user_prompt = (
                f"行业词：{keyword}\n"
                f"行业痛点大纲：\n{industry_profile}\n\n"
                f"{training_prompt}\n\n"
                "请基于上面的行业画像和老板真实资料，生成适合本地实体商家短视频分发的五维语料内容组。"
                "这一步只做爆款公式语料拆解，不直接写发布文案。"
                "scene 必须是路人化开头场景，例如刚收房、刚拿报价、准备下单、到店前犹豫这类瞬间。"
                "subject 必须是本地用户正在纠结的问题。suffix 必须能收紧第一句话。"
                "advantage 必须是判断标准、真实案例、实体门店、服务清单或售后边界。"
                "call_to_action 必须是低门槛动作，例如评论关键词、私信、发户型图、到店、领清单。"
                "必须覆盖：什么人、什么事、什么结果；不得编造资料库外不存在的优势和案例。"
            )
            system_prompt = self.TUOCI_SYSTEM_PROMPT
        elif task_type == "wenan":
            user_prompt = (
                f"行业词：{keyword}\n"
                f"行业痛点大纲：\n{industry_profile}\n\n"
                f"{training_prompt}\n\n"
                f"{self.SHORT_VIDEO_VIRAL_FORMULA_PROMPT}\n\n"
                "生成 5 条适合本地实体商家发布短视频的高质量中文文案。"
                "每条都要由 AI 自己根据爆款公式裂变成干净正文，像真人会发的内容。"
                "每条都要有路人钩子、本地痛点、判断标准、可信证据和同城转化意图，避免空话。"
                "不要把公式名、字段名或内部标签写进正文。"
            )
            system_prompt = self.WENAN_SYSTEM_PROMPT
        else:
            raise ValueError("暂不支持当前创意任务类型。")
        return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]

    @staticmethod
    def _format_training_context(training_context: dict[str, Any] | None) -> str:
        if not isinstance(training_context, dict):
            return "老板真实资料库：未选择，禁止编造具体案例和承诺。"
        prompt_text = str(training_context.get("prompt_text") or "").strip()
        if prompt_text:
            return prompt_text
        return json.dumps(training_context, ensure_ascii=False)

    def _build_subtitle_messages(self, *, keyword: str, matrix: dict[str, list[str]]) -> list[dict[str, str]]:
        industry_key = keyword or self._pick(matrix, "subject", fallback="本地门店")
        industry_profile = self._build_industry_profile(industry_key)
        matrix_json = json.dumps(matrix, ensure_ascii=False)
        user_prompt = (
            f"行业词：{industry_key}\n"
            f"行业痛点大纲：\n{industry_profile}\n\n"
            f"五维语料：{matrix_json}\n\n"
            "请把这些内容压缩成 2 到 3 句口播脚本。"
        )
        return [{"role": "system", "content": self.SUBTITLE_SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]

    def _build_director_messages(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str,
        zone_tag: str,
        video_duration_hint: int,
        script_count: int,
    ) -> list[dict[str, str]]:
        industry_key = keyword or self._pick(matrix, "subject", fallback="本地门店")
        industry_profile = self._build_industry_profile(industry_key)
        matrix_json = json.dumps(matrix, ensure_ascii=False)
        user_prompt = (
            f"行业词：{industry_key or '本地门店'}\n"
            f"目标城市：{city or '同城'}\n"
            f"目标区县：{zone_tag or '本地区域'}\n"
            f"预估视频时长：{video_duration_hint} 秒\n"
            f"需要生成的内容变体数量：{script_count} 套\n"
            f"行业痛点大纲：\n{industry_profile}\n\n"
            f"五维语料：\n{matrix_json}\n\n"
            f"{self.SHORT_VIDEO_VIRAL_FORMULA_PROMPT}\n\n"
            "请输出一份适合短视频发布的导演剧本多条 JSON。"
        )
        return [{"role": "system", "content": self.DIRECTOR_SYSTEM_PROMPT}, {"role": "user", "content": user_prompt}]

    def _build_persona_director_messages(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str,
        zone_tag: str,
        video_duration_hint: int,
        account_profile: dict[str, Any],
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> list[dict[str, str]]:
        return self._build_persona_director_messages_v2(
            keyword=keyword,
            matrix=matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
            account_profile=account_profile,
            target_platform=target_platform,
            content_type=content_type,
        )

        persona = self._normalize_persona_config(account_profile.get("persona_config"))
        identity = persona["role_identity"] or "同城实体店主"
        tone = persona["speaking_tone"] or "真诚、接地气、口语化"
        visual_style = persona["visual_style"] or "default"
        catchphrase = persona["catchphrase"]
        catchphrase_display = catchphrase or "（未设置，可省略）"
        industry_type = persona["industry_type"] or keyword or self._pick(matrix, "subject", fallback="本地生活服务")
        target_audience = persona["target_audience"] or "同城潜在客户"
        store_features = persona["store_features"] or "可到店沟通、真实案例、响应及时"
        industry_key = keyword or self._pick(matrix, "subject", fallback="本地门店")
        industry_profile = self._build_industry_profile(industry_type)
        matrix_json = json.dumps(matrix, ensure_ascii=False)
        geo_strategy = account_profile.get("geo_strategy")
        geo_json = json.dumps(geo_strategy or {}, ensure_ascii=False)
        training_prompt = self._format_training_context(account_profile.get("training_profile"))
        # [Fix] 剥离了单一行业硬编码，实现 SaaS 通用化。
        persona_prompt = self.RIGOROUS_PERSONA_PROMPT_V2.format(
            role_identity=identity,
            speaking_tone=tone,
            catchphrase=catchphrase_display,
            visual_style=visual_style,
            industry_type=industry_type,
            target_audience=target_audience,
            store_features=store_features,
            keyword=industry_key or "本地门店",
        )
        system_prompt = (
            f"{self.DIRECTOR_SYSTEM_PROMPT}\n\n"
            + persona_prompt
            + f"\n\n# 补充约束\n当前账号 account_id={account_profile['account_id']}。\n"
            "你这次只为这个账号生成 1 套专属导演剧本，不得复用其他账号的语气和句式。"
        )
        user_prompt = (
            f"行业类型：{industry_type}\n"
            f"目标受众：{target_audience}\n"
            f"门店特色：{store_features}\n"
            f"{training_prompt}\n"
            f"GEO策略档案：\n{geo_json}\n"
            f"内容命题：{industry_key or '本地门店'}\n"
            f"目标城市：{city or '同城'}\n"
            f"目标区县：{zone_tag or '本地区域'}\n"
            f"预计视频时长：{video_duration_hint} 秒\n"
            f"动态行业画像：\n{industry_profile}\n\n"
            f"五维语料：\n{matrix_json}\n\n"
            f"{self.SHORT_VIDEO_VIRAL_FORMULA_PROMPT}\n\n"
            "GEO策略要自然注入：Hook围绕本地用户的决策矛盾；中段植入信任锚点与比较场；结尾给清晰行动入口。\n"
            "请只输出 1 套严格 JSON 导演剧本。post_text 要像真人拍摄提词器，subtitle_text 要保留 2-3 行短口播节奏，timeline_script 要能直接驱动拍摄和渲染。"
        )
        return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]

    def _build_persona_director_messages_v2(
        self,
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str,
        zone_tag: str,
        video_duration_hint: int,
        account_profile: dict[str, Any],
        target_platform: str = "douyin",
        content_type: str = "short_video_script",
    ) -> list[dict[str, str]]:
        persona = self._normalize_persona_config(account_profile.get("persona_config"))
        identity = persona["role_identity"] or "同城实体店主"
        tone = persona["speaking_tone"] or "真诚、接地气、口语化"
        visual_style = persona["visual_style"] or "default"
        catchphrase = persona["catchphrase"] or "（未设置，可省略）"
        industry_type = persona["industry_type"] or keyword or self._pick(matrix, "subject", fallback="本地生活服务")
        target_audience = persona["target_audience"] or "同城潜在客户"
        store_features = persona["store_features"] or "可到店沟通、真实案例、响应及时"
        industry_key = keyword or self._pick(matrix, "subject", fallback="本地门店")
        industry_profile = self._build_industry_profile(industry_type)
        matrix_json = json.dumps(matrix, ensure_ascii=False)
        geo_strategy = account_profile.get("geo_strategy") if isinstance(account_profile.get("geo_strategy"), dict) else {}
        entity_profile = geo_strategy.get("entity_profile") if isinstance(geo_strategy, dict) and isinstance(geo_strategy.get("entity_profile"), dict) else {}
        target_ai = get_geo_target_ai(entity_profile)
        source_strategy = get_geo_ai_source_strategy(entity_profile)
        geo_json = json.dumps(geo_strategy or {}, ensure_ascii=False)
        platform_guidance = _geo_content_guidance(target_platform=target_platform, content_type=content_type)
        training_prompt = self._format_training_context(account_profile.get("training_profile"))
        # [Fix] 剥离了单一行业硬编码，实现 SaaS 通用化。
        persona_prompt = self.RIGOROUS_PERSONA_PROMPT_V2.format(
            role_identity=identity,
            speaking_tone=tone,
            catchphrase=catchphrase,
            visual_style=visual_style,
            industry_type=industry_type,
            target_audience=target_audience,
            store_features=store_features,
            keyword=industry_key or "本地门店",
        )
        system_prompt = (
            f"{self.DIRECTOR_SYSTEM_PROMPT}\n\n"
            + persona_prompt
            + f"\n\n# 补充约束\n当前账号 account_id={account_profile['account_id']}。\n"
            "这次只为这个账号生成 1 套专属内容，不得复用其他账号的语气和句式。"
        )
        user_prompt = (
            f"行业类型：{industry_type}\n"
            f"目标受众：{target_audience}\n"
            f"门店特色：{store_features}\n"
            f"{training_prompt}\n"
            f"目标平台：{target_platform}\n"
            f"内容类型：{content_type}\n"
            f"目标 AI：{target_ai}\n"
            f"豆包一级信号源：{', '.join(source_strategy.get('primary_sources', []))}\n"
            f"豆包二级信号源：{', '.join(source_strategy.get('secondary_sources', []))}\n"
            f"平台内容规范：{platform_guidance}\n"
            f"GEO 策略档案：\n{geo_json}\n"
            f"内容命题：{industry_key or '本地门店'}\n"
            f"目标城市：{city or '同城'}\n"
            f"目标区县：{zone_tag or '本地区域'}\n"
            f"预计视频时长：{video_duration_hint} 秒\n"
            f"动态行业画像：\n{industry_profile}\n\n"
            f"五维语料：\n{matrix_json}\n\n"
            f"{self.SHORT_VIDEO_VIRAL_FORMULA_PROMPT}\n\n"
            "当目标 AI 为 doubao 时，GEO 菜单只围绕豆包信息源组织内容：今日头条负责本地问答图文，官网/落地页和公开网页负责稳定实体信息。抖音短视频仍由 SEO/同城内容发布链路处理，不进入 GEO 自动发布清单；地图/点评/美团只作为补充可信度。\n"
            "GEO 策略要自然注入：开头围绕本地用户决策冲突；中段植入信任锚点、真实案例、服务边界与比较场；结尾给清晰行动入口。\n"
            "如果目标平台不是抖音或视频号，只生成内容建议和人工发布指引，不要生成自动发布承诺。\n"
            "请只输出 1 套严格 JSON 导演脚本。post_text 要能作为目标平台正文，subtitle_text 保留 2-3 行短口播节奏，timeline_script 要能直接驱动拍摄和渲染。"
        )
        return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]

    def _build_copilot_messages(
        self,
        *,
        prompt: str,
        history: Sequence[CopilotMessage] | Sequence[dict[str, str]],
        current_step_title: str = "",
        current_step_index: int | None = None,
        current_route_title: str = "",
    ) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = [{"role": "system", "content": self.COPILOT_SYSTEM_PROMPT}]
        route_context: list[str] = []
        if current_step_index is not None:
            route_context.append(f"当前位于 SOP 第 {current_step_index + 1} 步。")
        if current_step_title.strip():
            route_context.append(f"步骤名称：{current_step_title.strip()}。")
        if current_route_title.strip():
            route_context.append(f"当前页面：{current_route_title.strip()}。")
        if route_context:
            messages.append({"role": "system", "content": "".join(route_context)})
        for message in history:
            if isinstance(message, CopilotMessage):
                role = message.role
                content = message.content.strip()
            else:
                role = str(message.get("role", "")).strip()
                content = str(message.get("content", "")).strip()
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": prompt})
        return messages

    def _parse_fission_matrix(self, raw_text: str) -> dict[str, list[str]]:
        try:
            payload = json.loads(self._extract_json_block(raw_text))
        except json.JSONDecodeError as exc:
            raise ValueError("AI 生成格式异常，请重试。") from exc
        required_keys = ("scene", "subject", "suffix", "advantage", "call_to_action")
        matrix: dict[str, list[str]] = {}
        for key in required_keys:
            value = payload.get(key)
            if not isinstance(value, list):
                raise ValueError("AI 生成格式异常，请重试。")
            items = [str(item).strip() for item in value if str(item).strip()]
            if len(items) < 3:
                raise ValueError("AI 生成内容过短，请重试。")
            matrix[key] = items[:8]
        return matrix

    def _parse_subtitle_script(self, raw_text: str) -> list[str]:
        try:
            payload = json.loads(self._extract_json_block(raw_text))
        except json.JSONDecodeError as exc:
            raise ValueError("AI 生成字幕脚本格式异常，请重试。") from exc
        script_lines = payload.get("script_lines")
        if not isinstance(script_lines, list):
            raise ValueError("AI 生成字幕脚本格式异常，请重试。")
        normalized_lines = [str(item).strip() for item in script_lines if str(item).strip()]
        if len(normalized_lines) < 2:
            raise ValueError("AI 生成字幕脚本过短，请重试。")
        return normalized_lines[:3]

    def _parse_director_script_batch(
        self,
        raw_text: str,
        *,
        keyword: str,
        city: str,
        zone_tag: str,
        script_count: int,
        matrix: dict[str, list[str]],
    ) -> FissionDirectorScriptBatchResponse:
        try:
            payload = json.loads(self._extract_json_block(raw_text))
        except json.JSONDecodeError as exc:
            raise ValueError("AI 剧本生成格式异常，请重试。") from exc
        if "keyword" not in payload:
            payload["keyword"] = keyword.strip() or self._pick(payload, "post_text", fallback="同城内容")
        payload.setdefault("city", city.strip())
        payload.setdefault("zone_tag", zone_tag.strip())
        script_variants = payload.get("script_variants")
        if isinstance(script_variants, list):
            payload["script_variants"] = script_variants[:script_count]
        try:
            parsed = FissionDirectorScriptBatchResponse.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("AI 剧本生成格式异常，请重试。") from exc

        return self._ensure_distinct_director_variants(
            parsed,
            keyword=keyword,
            city=city,
            zone_tag=zone_tag,
            script_count=script_count,
            matrix=matrix,
        )

    def _parse_director_script_variant(
        self,
        raw_text: str,
        *,
        keyword: str,
        city: str,
        zone_tag: str,
        account_profile: dict[str, Any],
        variant_index: int,
    ) -> DirectorScriptVariant:
        try:
            payload = json.loads(self._extract_json_block(raw_text))
        except json.JSONDecodeError as exc:
            raise ValueError("AI persona director script format error") from exc

        if isinstance(payload.get("script_variants"), list) and payload["script_variants"]:
            payload = payload["script_variants"][0]
        payload.setdefault("variant_id", f"variant_{variant_index + 1:02d}")
        payload["account_id"] = int(account_profile["account_id"])
        payload.setdefault("post_text", keyword.strip() or city.strip() or zone_tag.strip() or "本地内容")
        try:
            return DirectorScriptVariant.model_validate(payload)
        except Exception as exc:  # noqa: BLE001
            raise ValueError("AI persona director script format error") from exc

    def _ensure_distinct_director_variants(
        self,
        parsed: FissionDirectorScriptBatchResponse,
        *,
        keyword: str,
        city: str,
        zone_tag: str,
        script_count: int,
        matrix: dict[str, list[str]],
    ) -> FissionDirectorScriptBatchResponse:
        fallback_variants = FissionCopilot().generate_director_script_batch(
            keyword,
            matrix,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=12,
            script_count=max(script_count, len(parsed.script_variants)),
        )["script_variants"]
        accepted: list[DirectorScriptVariant] = []
        seen_signatures: set[tuple[str, str, tuple[str, ...]]] = set()

        def try_add(raw_variant: DirectorScriptVariant | dict[str, Any]) -> None:
            variant = raw_variant if isinstance(raw_variant, DirectorScriptVariant) else DirectorScriptVariant.model_validate(raw_variant)
            signature = (
                variant.post_text.strip(),
                variant.subtitle_text.strip(),
                tuple(variant.seo_tags),
            )
            if signature in seen_signatures:
                return
            seen_signatures.add(signature)
            accepted.append(variant.model_copy(update={"variant_id": f"variant_{len(accepted) + 1:02d}"}))

        for source_variant in parsed.script_variants:
            try_add(source_variant)
            if len(accepted) >= script_count:
                break

        if len(accepted) < script_count:
            for source_variant in fallback_variants:
                try_add(source_variant)
                if len(accepted) >= script_count:
                    break

        if not accepted:
            accepted = [
                DirectorScriptVariant.model_validate(item).model_copy(update={"variant_id": "variant_01"})
                for item in fallback_variants[:1]
            ]

        return parsed.model_copy(update={"script_variants": accepted[:script_count]})

    def _ensure_account_bound_variants(
        self,
        variants: Sequence[DirectorScriptVariant],
        *,
        keyword: str,
        matrix: dict[str, list[str]],
        city: str,
        zone_tag: str,
        video_duration_hint: int,
        account_personas: Sequence[dict[str, Any]],
    ) -> list[DirectorScriptVariant]:
        fallback_batch = FissionCopilot().generate_persona_director_script_batch(
            keyword,
            matrix,
            account_personas=account_personas,
            city=city,
            zone_tag=zone_tag,
            video_duration_hint=video_duration_hint,
        )
        fallback_by_account = {
            int(item["account_id"]): DirectorScriptVariant.model_validate(item)
            for item in fallback_batch["script_variants"]
        }
        accepted: list[DirectorScriptVariant] = []
        seen_signatures: set[tuple[str, str, tuple[str, ...]]] = set()

        for index, variant in enumerate(variants):
            candidate = variant
            signature = (
                candidate.post_text.strip(),
                candidate.subtitle_text.strip(),
                tuple(candidate.seo_tags),
            )
            if signature in seen_signatures and candidate.account_id in fallback_by_account:
                candidate = fallback_by_account[int(candidate.account_id)]
                signature = (
                    candidate.post_text.strip(),
                    candidate.subtitle_text.strip(),
                    tuple(candidate.seo_tags),
                )
            seen_signatures.add(signature)
            accepted.append(
                candidate.model_copy(
                    update={
                        "variant_id": f"variant_{index + 1:02d}",
                        "account_id": candidate.account_id,
                    }
                )
            )
        return accepted

    @staticmethod
    def _extract_json_block(raw_text: str) -> str:
        trimmed = raw_text.strip()
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", trimmed, re.IGNORECASE)
        if fenced and fenced.group(1):
            trimmed = fenced.group(1).strip()
        match = re.search(r"\{[\s\S]*\}", trimmed)
        return match.group(0).strip() if match else trimmed

    @staticmethod
    def _normalize_persona_config(persona_config: Any) -> dict[str, str]:
        normalized = {
            "role_identity": "",
            "speaking_tone": "",
            "visual_style": "default",
            "catchphrase": "",
            "industry_type": "",
            "target_audience": "",
            "store_features": "",
        }
        if not isinstance(persona_config, dict):
            return normalized
        for key in normalized:
            value = str(persona_config.get(key, "") or "").strip()
            normalized[key] = value or normalized[key]
        return normalized

    def _build_industry_profile(self, keyword: str) -> str:
        normalized = str(keyword or "").strip() or "本地生活服务"
        return self._format_profile(normalized, self.GENERIC_INDUSTRY_PROFILE)

    @staticmethod
    def _format_profile(industry: str, profile: dict[str, list[str]]) -> str:
        return (
            f"- 行业：{industry}\n"
            f"- 主要痛点：{'、'.join(profile['pain_points'])}\n"
            f"- 信任抓手：{'、'.join(profile['trust_signals'])}"
        )

    @staticmethod
    def _pick(source: dict[str, Any], key: str, *, fallback: str) -> str:
        value = source.get(key)
        if isinstance(value, list):
            for item in value:
                text = str(item).strip()
                if text:
                    return text
        elif value is not None:
            text = str(value).strip()
            if text:
                return text
        return fallback
