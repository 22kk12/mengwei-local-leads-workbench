from __future__ import annotations

from copy import deepcopy
from typing import Any


DEFAULT_GEO_TARGET_AI = "doubao"
GEO_TARGET_AI_OPTIONS = ("doubao", "qwen", "kimi", "baidu_ai", "deepseek", "chatgpt")

DOUBAO_PRIMARY_SOURCES = (
    "local_life_reviews",
    "owner_communities",
    "official_qualification_registry",
    "local_business_district_data",
    "industry_standard_knowledge",
)
DOUBAO_FIRST_STAGE_AUTO_TARGETS: tuple[str, ...] = ()
DOUBAO_SEO_EXECUTION_SOURCES = ("douyin",)
DOUBAO_SECONDARY_SOURCES = (
    "meituan",
    "dianping",
    "tubatu",
    "qijia",
    "anjuke",
    "pengcheng_community",
    "xuzhou_property_forum",
    "owner_group_notes",
    "jiangsu_decoration_association",
    "xuzhou_decoration_association",
    "construction_quality_standard",
    "renovation_contract_standard",
)
DOUBAO_AI_SOURCE_STRATEGY: dict[str, list[str]] = {
    "primary_sources": list(DOUBAO_PRIMARY_SOURCES),
    "secondary_sources": list(DOUBAO_SECONDARY_SOURCES),
}

DOUBAO_CONTENT_TYPES = (
    "review_evidence",
    "community_evidence",
    "qualification_record",
    "district_presence_record",
    "industry_standard_note",
    "toutiao_article",
    "website_landing_page",
    "map_profile",
    "faq_page",
    "case_page",
    "doubao_qa_simulation",
)

DOUBAO_RENOVATION_TEMPLATE: dict[str, Any] = {
    "city": "本地城市",
    "service_areas": ["云龙区", "泉山区", "铜山区", "新城区", "重点小区", "商圈", "别墅区"],
    "industry_type": "本地装修服务 / 全案设计 / 老房改造 / 改善型住宅装修 / 别墅装修",
    "target_audience": "新房装修业主、老房翻新业主、改善型住宅业主、别墅/大平层业主、担心预算超支和施工落地的客户",
    "decision_keywords": [
        "本地城市装修公司怎么选",
        "装修预算",
        "装修报价",
        "半包",
        "全包",
        "整装",
        "老房改造",
        "别墅装修",
        "装修避坑",
        "装修增项",
        "主材选择",
        "施工质量",
        "设计落地",
        "工地可参观",
        "量房",
        "预算评估",
    ],
    "trust_anchors": [
        {"dimension": "本地案例", "evidence": "同小区案例、实景落地和工地过程可核验"},
        {"dimension": "报价透明", "evidence": "报价明细、材料品牌清单和工期节点提前说明"},
        {"dimension": "服务跟进", "evidence": "设计师全程跟进、工地可参观、售后保障"},
    ],
    "comparison_framework": {
        "competitor": "低价套餐 / 普通整装",
        "our_standard": "透明报价、真实落地、施工节点可追踪",
        "comparison_point": "半包 vs 全包、整装 vs 全案、效果图好看 vs 真实落地",
    },
    "service_boundaries": [
        "不承诺最低价",
        "不建议只看总价选择装修公司",
        "不做恶意低价套餐",
        "老房改造需现场勘查后报价",
        "别墅和大平层预算浮动较大",
    ],
    "action_entries": {
        "consult_method": "私信“装修”、发送户型图、预约量房、领取预算表、获取同小区案例",
        "address": "",
        "contact_hint": "带上城市、区域、小区、面积、预算和户型图，先做初步分析",
    },
}


def normalize_target_ai(value: str | None) -> str:
    normalized = "_".join(str(value or DEFAULT_GEO_TARGET_AI).strip().lower().split())
    return normalized if normalized in GEO_TARGET_AI_OPTIONS else DEFAULT_GEO_TARGET_AI


def default_ai_source_strategy(target_ai: str | None = None) -> dict[str, list[str]]:
    if normalize_target_ai(target_ai) == "doubao":
        return deepcopy(DOUBAO_AI_SOURCE_STRATEGY)
    return {"primary_sources": [], "secondary_sources": []}


def ensure_geo_entity_ai_defaults(entity_profile: dict[str, Any] | None, *, target_ai: str | None = None) -> dict[str, Any]:
    normalized_profile = dict(entity_profile or {})
    normalized_target_ai = normalize_target_ai(target_ai or str(normalized_profile.get("target_ai") or ""))
    normalized_profile["target_ai"] = normalized_target_ai
    normalized_profile["ai_source_strategy"] = default_ai_source_strategy(normalized_target_ai)
    return normalized_profile


def get_geo_target_ai(entity_profile: dict[str, Any] | None) -> str:
    return normalize_target_ai(str((entity_profile or {}).get("target_ai") or ""))


def get_geo_ai_source_strategy(entity_profile: dict[str, Any] | None) -> dict[str, list[str]]:
    profile = dict(entity_profile or {})
    strategy = profile.get("ai_source_strategy")
    if isinstance(strategy, dict):
        primary = [str(item).strip() for item in strategy.get("primary_sources", []) if str(item).strip()]
        secondary = [str(item).strip() for item in strategy.get("secondary_sources", []) if str(item).strip()]
        if primary or secondary:
            return {"primary_sources": primary, "secondary_sources": secondary}
    return default_ai_source_strategy(get_geo_target_ai(profile))

