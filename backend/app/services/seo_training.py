from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import SeoTrainingProfile
from app.schemas.geo import GeoSourceBasicInfo


DEFAULT_PROFILE_CITY = "本地城市"
DEFAULT_PROFILE_INDUSTRY = "本地装修"


def deactivate_other_training_profiles(db: Session, *, license_id: int | None, keep_id: int | None = None) -> None:
    statement = update(SeoTrainingProfile).where(SeoTrainingProfile.license_id == license_id)
    if keep_id is not None:
        statement = statement.where(SeoTrainingProfile.id != keep_id)
    db.execute(statement.values(is_active=False))


def get_training_profile(
    db: Session,
    *,
    license_id: int | None,
    profile_id: int | None = None,
) -> SeoTrainingProfile | None:
    statement = select(SeoTrainingProfile).where(SeoTrainingProfile.license_id == license_id)
    if profile_id is not None:
        statement = statement.where(SeoTrainingProfile.id == profile_id)
    else:
        statement = statement.where(SeoTrainingProfile.is_active.is_(True)).order_by(SeoTrainingProfile.updated_at.desc())
    return db.scalar(statement)


def build_training_context(profile: SeoTrainingProfile | None) -> dict[str, Any] | None:
    if profile is None:
        return None

    context = {
        "id": profile.id,
        "name": profile.name,
        "industry_type": profile.industry_type,
        "brand_name": profile.brand_name,
        "city": profile.city,
        "service_areas": list(profile.service_areas or []),
        "core_services": list(profile.core_services or []),
        "target_customers": list(profile.target_customers or []),
        "store_advantages": list(profile.store_advantages or []),
        "real_cases": list(profile.real_cases or []),
        "pain_points": list(profile.pain_points or []),
        "avoid_phrases": list(profile.avoid_phrases or []),
        "seo_prompt_rules": profile.seo_prompt_rules,
        "geo_prompt_rules": profile.geo_prompt_rules,
        "contact_method": profile.contact_method,
    }
    context["prompt_text"] = build_training_prompt_text(context)
    return context


def build_training_prompt_text(context: dict[str, Any]) -> str:
    lines = [
        "# 老板真实资料库",
        f"- 门店/品牌：{context.get('brand_name') or '未填写'}",
        f"- 行业：{context.get('industry_type') or DEFAULT_PROFILE_INDUSTRY}",
        f"- 城市：{context.get('city') or DEFAULT_PROFILE_CITY}",
        f"- 服务区域：{_join(context.get('service_areas'))}",
        f"- 核心服务：{_join(context.get('core_services'))}",
        f"- 目标客户：{_join(context.get('target_customers'))}",
        f"- 真实优势：{_join(context.get('store_advantages'))}",
        f"- 真实案例：{_join(context.get('real_cases'))}",
        f"- 客户痛点：{_join(context.get('pain_points'))}",
        f"- 禁止话术：{_join(context.get('avoid_phrases'))}",
        f"- SEO 口径：{context.get('seo_prompt_rules') or '接地气，营销味不要重，按痛点讲清判断标准。'}",
        f"- GEO 口径：{context.get('geo_prompt_rules') or '只基于真实资料讲门店优势、案例、服务边界和行动入口。'}",
        f"- 行动入口：{context.get('contact_method') or '私信咨询'}",
    ]
    return "\n".join(lines)


def build_training_matrix(keyword: str, context: dict[str, Any] | None) -> dict[str, list[str]]:
    if not context:
        return {}

    city = _text(context.get("city")) or DEFAULT_PROFILE_CITY
    brand = _text(context.get("brand_name")) or "本地门店"
    industry = _text(context.get("industry_type")) or keyword.strip() or DEFAULT_PROFILE_INDUSTRY
    areas = _list(context.get("service_areas")) or ["本地"]
    services = _list(context.get("core_services")) or [keyword.strip() or industry]
    customers = _list(context.get("target_customers")) or ["同城业主"]
    advantages = _list(context.get("store_advantages")) or ["真实案例", "服务透明"]
    pain_points = _list(context.get("pain_points")) or ["怕踩坑", "怕预算不透明"]
    cases = _list(context.get("real_cases")) or [f"{city}{services[0]}真实案例"]
    contact = _text(context.get("contact_method")) or "私信咨询"

    first_area = areas[0]
    first_service = services[0]
    first_customer = customers[0]
    first_pain = pain_points[0]
    first_advantage = advantages[0]
    first_case = cases[0]

    return {
        "scene": _dedupe(
            [
                f"{first_customer}{first_pain}时",
                f"{city}{first_area}准备做{first_service}前",
                f"拿到报价单但看不懂增项时",
                f"想看同小区真实案例时",
                f"担心施工落不了地时",
            ]
        ),
        "subject": _dedupe(
            [
                f"{city}{first_service}怎么避坑",
                f"{first_customer}怎么判断装修公司",
                f"{city}{industry}报价差在哪",
                f"{brand}真实工地怎么看",
                f"{first_case}复盘",
            ]
        ),
        "suffix": _dedupe(
            [
                "先看这三个边界",
                "别只看总价",
                "先问清材料和工地",
                "看完再决定",
                "预算有限也能先排序",
            ]
        ),
        "advantage": _dedupe(
            [
                *advantages[:5],
                f"真实案例：{first_case}",
                f"服务区域覆盖{first_area}",
                f"{contact}后先做预算判断",
            ]
        )[:5],
        "call_to_action": _dedupe(
            [
                f"{contact}，先发户型图和预算",
                "评论区留小区名，我发同类案例参考",
                "想看工地，先约时间再到现场",
                "把报价单发来，先帮你看增项风险",
                "预算有限，先排装修优先级",
            ]
        ),
    }


def merge_matrix_with_training(matrix: dict[str, list[str]], context: dict[str, Any] | None) -> dict[str, list[str]]:
    training_matrix = build_training_matrix("", context)
    if not training_matrix:
        return matrix
    merged: dict[str, list[str]] = {}
    for key in ("scene", "subject", "suffix", "advantage", "call_to_action"):
        merged[key] = _dedupe([*(matrix.get(key) or []), *(training_matrix.get(key) or [])])[:8]
    return merged


def apply_training_to_geo_basic_info(
    basic_info: GeoSourceBasicInfo,
    context: dict[str, Any] | None,
) -> GeoSourceBasicInfo:
    if not context:
        return basic_info

    data = basic_info.model_dump()
    defaults = GeoSourceBasicInfo().model_dump()
    replacements = {
        "brand_name": _text(context.get("brand_name")),
        "industry_type": _text(context.get("industry_type")),
        "city": _text(context.get("city")),
        "target_audience": "、".join(_list(context.get("target_customers"))),
        "advantages": "、".join(_list(context.get("store_advantages"))),
        "contact_method": _text(context.get("contact_method")),
    }
    for key, value in replacements.items():
        if value and (not _text(data.get(key)) or data.get(key) == defaults.get(key)):
            data[key] = value

    service_areas = _list(context.get("service_areas"))
    core_services = _list(context.get("core_services"))
    if service_areas and (not data.get("service_areas") or data.get("service_areas") == defaults.get("service_areas")):
        data["service_areas"] = service_areas
    if core_services and (not data.get("core_services") or data.get("core_services") == defaults.get("core_services")):
        data["core_services"] = core_services

    return GeoSourceBasicInfo.model_validate(data)


def _join(value: Any) -> str:
    items = _list(value)
    return "、".join(items) if items else "未填写"


def _list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in (_text(item) for item in value) if item]


def _text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def _dedupe(items: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in items:
        item = _text(raw)
        if not item or item in seen:
            continue
        seen.add(item)
        result.append(item)
    return result

