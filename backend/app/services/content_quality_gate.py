from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


GENERIC_MARKETING_PHRASES = (
    "专业高效",
    "优质服务",
    "一站式",
    "行业领先",
    "品质保证",
    "欢迎咨询",
    "全网最低",
    "低价引流",
    "效果最好",
    "闭眼入",
)
FORBIDDEN_PROMISES = (
    "保证排名",
    "保证收录",
    "包收录",
    "包上榜",
    "百分百收录",
    "100%收录",
    "100％收录",
    "全网最低",
    "绝对最低",
)
SEO_STRUCTURE_TERMS = {
    "person": ("业主", "客户", "老板", "家里", "新房", "老房", "宝妈", "夫妻", "店主", "商家"),
    "event": ("遇到", "担心", "最怕", "想判断", "想了解", "准备", "正在", "拿到", "对比", "纠结", "不知道"),
    "result": ("结果", "最后", "省", "少走", "避开", "落地", "看清", "确认", "复盘", "解决"),
}
ACTION_TERMS = (
    "私信",
    "评论",
    "留言",
    "发户型图",
    "预约",
    "到店",
    "咨询",
    "联系",
    "看案例",
    "看工地",
)
VIRAL_HOOK_TERMS = (
    "刚",
    "先别",
    "别急",
    "下单前",
    "报价单",
    "到店前",
    "装修前",
    "准备",
    "正在",
    "拿到",
    "刷到",
    "看到",
    "遇到",
)
LOCAL_PAIN_TERMS = (
    "怕",
    "担心",
    "最怕",
    "预算超支",
    "增项",
    "踩坑",
    "纠结",
    "不知道",
    "不懂",
    "被坑",
    "翻车",
)
JUDGING_STANDARD_TERMS = (
    "判断",
    "标准",
    "先看",
    "看清",
    "问清",
    "边界",
    "流程",
    "报价",
    "材料",
    "工地",
    "售后",
    "增项",
    "范围",
    "清单",
)
CREDIBLE_EVIDENCE_TERMS = (
    "真实案例",
    "案例",
    "工地",
    "可参观",
    "报价透明",
    "透明",
    "清单",
    "材料",
    "边界",
    "售后",
    "120平",
    "实际",
    "到店",
)


@dataclass(slots=True)
class ContentQualityResult:
    mode: str
    ready: bool
    score: int
    error_codes: list[str] = field(default_factory=list)
    warning_codes: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    required_hits: dict[str, bool] = field(default_factory=dict)
    matched_terms: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "ready": self.ready,
            "score": max(0, min(100, self.score)),
            "error_codes": self.error_codes,
            "warning_codes": self.warning_codes,
            "messages": self.messages,
            "required_hits": self.required_hits,
            "matched_terms": self.matched_terms,
        }


def evaluate_seo_content_quality(text: str, context: dict[str, Any] | None) -> ContentQualityResult:
    cleaned = _clean_text(text)
    result = _base_result("seo", cleaned, context)
    if "missing_text" in result.error_codes:
        return _finalize(result)

    target_hits = _match_any(cleaned, _context_list(context, "target_customers"))
    pain_hits = _match_any(cleaned, _context_list(context, "pain_points"))
    case_hits = _match_any(cleaned, _context_list(context, "real_cases"))
    service_hits = _match_any(cleaned, _context_list(context, "core_services"))
    action_hits = _match_any(cleaned, [*_context_list(context, "contact_method"), *ACTION_TERMS])
    structure_hits = {
        key: bool(_match_any(cleaned, terms))
        for key, terms in SEO_STRUCTURE_TERMS.items()
    }
    formula_hits = _match_viral_formula(cleaned, context, action_hits)

    result.required_hits.update(
        {
            "target_or_pain": bool(target_hits or pain_hits),
            "core_service": bool(service_hits) or not _context_list(context, "core_services"),
            "case_or_result": bool(case_hits or structure_hits["result"]),
            "action": bool(action_hits),
            "person_event_result": all(structure_hits.values()),
            "viral_hook": bool(formula_hits["viral_hook"]),
            "local_pain": bool(formula_hits["local_pain"]),
            "judging_standard": bool(formula_hits["judging_standard"]),
            "credible_evidence": bool(formula_hits["credible_evidence"]),
            "low_barrier_cta": bool(formula_hits["low_barrier_cta"]),
        }
    )
    result.matched_terms.update(
        {
            "target_customers": target_hits,
            "pain_points": pain_hits,
            "core_services": service_hits,
            "real_cases": case_hits,
            "actions": action_hits,
            "viral_hook": formula_hits["viral_hook"],
            "local_pain": formula_hits["local_pain"],
            "judging_standard": formula_hits["judging_standard"],
            "credible_evidence": formula_hits["credible_evidence"],
            "low_barrier_cta": formula_hits["low_barrier_cta"],
        }
    )

    if not result.required_hits["target_or_pain"]:
        _error(result, "missing_target_or_pain", "SEO文案必须写清楚面向什么人或解决什么痛点。", 18)
    if not result.required_hits["core_service"]:
        _error(result, "missing_core_service", "SEO文案没有命中训练库里的核心服务。", 14)
    if not result.required_hits["case_or_result"]:
        _error(result, "missing_case_or_result", "SEO文案必须给出真实案例、结果或明确判断标准。", 16)
    if not result.required_hits["action"]:
        _warn(result, "missing_action", "建议补一个自然行动入口，例如评论、私信、发资料。", 6)
    if not result.required_hits["person_event_result"]:
        _warn(result, "weak_person_event_result_structure", "建议按“什么人-什么事-什么结果”重写，减少散乱表达。", 8)
    if not result.required_hits["viral_hook"]:
        _error(result, "missing_viral_hook", "SEO文案缺少短视频爆款公式里的路人化开头钩子，前2秒要让用户知道和自己有关。", 12)
    if not result.required_hits["local_pain"]:
        _error(result, "missing_local_pain", "SEO文案缺少本地痛点，必须写清楚本地客户怕什么、卡在哪里。", 10)
    if not result.required_hits["judging_standard"]:
        _error(result, "missing_judging_standard", "SEO文案缺少爆款公式里的判断标准，必须给用户一个能照着判断的标准、清单或边界。", 12)
    if not result.required_hits["credible_evidence"]:
        _error(result, "missing_credible_evidence", "SEO文案缺少爆款公式里的可信证据，必须落到真实案例、工地、报价、材料或服务边界。", 12)
    if not result.required_hits["low_barrier_cta"]:
        _error(result, "missing_low_barrier_cta", "SEO文案缺少爆款公式里的低门槛CTA，必须自然引导评论、私信、发资料、到店或看案例。", 8)

    return _finalize(result)


def evaluate_geo_content_quality(text: str, context: dict[str, Any] | None) -> ContentQualityResult:
    cleaned = _clean_text(text)
    result = _base_result("geo", cleaned, context)
    if "missing_text" in result.error_codes:
        return _finalize(result)

    brand_hits = _match_any(cleaned, _context_list(context, "brand_name"))
    city_hits = _match_any(cleaned, [*_context_list(context, "city"), *_context_list(context, "service_areas")])
    service_hits = _match_any(cleaned, _context_list(context, "core_services"))
    advantage_hits = _match_any(cleaned, _context_list(context, "store_advantages"))
    case_hits = _match_any(cleaned, _context_list(context, "real_cases"))
    boundary_hits = _match_any(cleaned, ("服务", "范围", "区域", "适合", "不适合", "流程", "材料", "报价", "工地"))
    action_hits = _match_any(cleaned, [*_context_list(context, "contact_method"), *ACTION_TERMS])

    result.required_hits.update(
        {
            "brand": bool(brand_hits) or not _context_list(context, "brand_name"),
            "city_or_area": bool(city_hits) or not (_context_list(context, "city") or _context_list(context, "service_areas")),
            "core_service": bool(service_hits) or not _context_list(context, "core_services"),
            "advantage": bool(advantage_hits),
            "case_or_boundary": bool(case_hits or boundary_hits),
            "action": bool(action_hits),
        }
    )
    result.matched_terms.update(
        {
            "brand": brand_hits,
            "city_or_area": city_hits,
            "core_services": service_hits,
            "store_advantages": advantage_hits,
            "real_cases": case_hits,
            "actions": action_hits,
        }
    )

    if not result.required_hits["brand"]:
        _error(result, "missing_brand", "GEO内容必须能识别真实门店或品牌。", 15)
    if not result.required_hits["city_or_area"]:
        _error(result, "missing_city_or_area", "GEO内容必须写清楚城市或服务区域。", 14)
    if not result.required_hits["core_service"]:
        _error(result, "missing_core_service", "GEO内容没有命中真实核心服务。", 14)
    if not result.required_hits["advantage"]:
        _error(result, "missing_store_advantage", "GEO内容必须引用真实门店优势，不能泛泛而谈。", 18)
    if not result.required_hits["case_or_boundary"]:
        _error(result, "missing_case_or_boundary", "GEO内容必须包含真实案例或服务边界。", 14)
    if not result.required_hits["action"]:
        _warn(result, "missing_action", "建议补充到店、咨询或资料提交入口。", 5)

    return _finalize(result)


def _base_result(mode: str, cleaned: str, context: dict[str, Any] | None) -> ContentQualityResult:
    result = ContentQualityResult(mode=mode, ready=True, score=100)
    if not cleaned:
        _error(result, "missing_text", "待检查内容为空。", 100)
        return result
    if len(cleaned) < 24:
        _error(result, "content_too_short", "内容太短，无法支撑真实获客表达。", 24)
    if len(cleaned) > 1200:
        _warn(result, "content_too_long", "内容偏长，建议压缩到客户一眼能看懂。", 8)

    generic_hits = _match_any(cleaned, GENERIC_MARKETING_PHRASES)
    promise_hits = _match_any(cleaned, [*FORBIDDEN_PROMISES, *_context_list(context, "avoid_phrases")])
    if generic_hits:
        result.matched_terms["generic_marketing"] = generic_hits
        _warn(result, "generic_marketing_copy", "内容包含空泛营销词，建议替换成真实案例或具体优势。", min(18, 6 * len(generic_hits)))
    if promise_hits:
        result.matched_terms["forbidden_promises"] = promise_hits
        _error(result, "forbidden_promise", "内容包含违规或不可证明承诺，必须删除。", min(40, 12 * len(promise_hits)))
    if re.search(r"([!！?？。])\1{2,}", cleaned):
        _warn(result, "repeated_punctuation", "内容存在连续重复标点，容易显得杂乱。", 5)
    return result


def _finalize(result: ContentQualityResult) -> ContentQualityResult:
    result.ready = not result.error_codes and result.score >= 70
    if result.ready:
        result.messages.insert(0, "内容质检通过，可以进入下一步。")
    else:
        result.messages.insert(0, "内容质检未通过，请先按提示修改后再发布。")
    result.score = max(0, min(100, result.score))
    return result


def _error(result: ContentQualityResult, code: str, message: str, penalty: int) -> None:
    if code not in result.error_codes:
        result.error_codes.append(code)
        result.messages.append(message)
        result.score -= penalty


def _warn(result: ContentQualityResult, code: str, message: str, penalty: int) -> None:
    if code not in result.warning_codes:
        result.warning_codes.append(code)
        result.messages.append(message)
        result.score -= penalty


def _context_list(context: dict[str, Any] | None, key: str) -> list[str]:
    if not context:
        return []
    value = context.get(key)
    if isinstance(value, list):
        return [_normalize_term(item) for item in value if _normalize_term(item)]
    normalized = _normalize_term(value)
    return [normalized] if normalized else []


def _match_any(text: str, terms: Any) -> list[str]:
    normalized_text = _clean_text(text).lower()
    matches: list[str] = []
    seen: set[str] = set()
    for raw in terms or []:
        term = _normalize_term(raw)
        if not term:
            continue
        fragments = _term_fragments(term)
        matched = any(fragment.lower() in normalized_text for fragment in fragments)
        if matched and term.lower() not in seen:
            seen.add(term.lower())
            matches.append(term)
    return matches


def _match_viral_formula(
    text: str,
    context: dict[str, Any] | None,
    action_hits: list[str],
) -> dict[str, list[str]]:
    city_hits = _match_any(text, [*_context_list(context, "city"), *_context_list(context, "service_areas")])
    pain_hits = _match_any(text, [*_context_list(context, "pain_points"), *LOCAL_PAIN_TERMS])
    standard_hits = _match_any(text, [*_context_list(context, "store_advantages"), *JUDGING_STANDARD_TERMS])
    evidence_hits = _match_any(text, [*_context_list(context, "real_cases"), *_context_list(context, "store_advantages"), *CREDIBLE_EVIDENCE_TERMS])

    lead_text = _first_clause(text)
    hook_hits = _match_any(lead_text, VIRAL_HOOK_TERMS)
    if not hook_hits:
        lead_audience_hits = _match_any(
            lead_text,
            [
                *_context_list(context, "target_customers"),
                *_context_list(context, "city"),
                *_context_list(context, "service_areas"),
            ],
        )
        lead_pain_hits = _match_any(lead_text, [*_context_list(context, "pain_points"), *LOCAL_PAIN_TERMS])
        if lead_audience_hits and lead_pain_hits:
            hook_hits = [*lead_audience_hits, *lead_pain_hits]

    return {
        "viral_hook": hook_hits,
        "local_pain": [*city_hits, *pain_hits] if city_hits and pain_hits else [],
        "judging_standard": standard_hits,
        "credible_evidence": evidence_hits,
        "low_barrier_cta": action_hits,
    }


def _first_clause(text: str) -> str:
    cleaned = _clean_text(text)
    parts = re.split(r"[。！？!?；;\n]", cleaned, maxsplit=1)
    return parts[0][:60] if parts else cleaned[:60]


def _term_fragments(term: str) -> list[str]:
    fragments = [term]
    for separator in ("，", ",", "、", "；", ";", "：", ":", "。", " "):
        if separator in term:
            fragments.extend(part.strip() for part in term.split(separator))
    return [item for item in fragments if len(item) >= 2]


def _clean_text(text: str | None) -> str:
    cleaned = str(text or "").replace("\u3000", " ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _normalize_term(value: Any) -> str:
    return _clean_text(str(value or ""))[:120]
