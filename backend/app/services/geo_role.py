from __future__ import annotations

from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import GeoRoleProfile
from app.schemas.geo import GeoSourceBasicInfo


def deactivate_other_geo_role_profiles(db: Session, *, license_id: int | None, keep_id: int | None = None) -> None:
    statement = update(GeoRoleProfile).where(GeoRoleProfile.license_id == license_id)
    if keep_id is not None:
        statement = statement.where(GeoRoleProfile.id != keep_id)
    db.execute(statement.values(is_active=False))


def get_geo_role_profile(
    db: Session,
    *,
    license_id: int | None,
    profile_id: int | None = None,
) -> GeoRoleProfile | None:
    statement = select(GeoRoleProfile).where(GeoRoleProfile.license_id == license_id)
    if profile_id is not None:
        statement = statement.where(GeoRoleProfile.id == profile_id)
    else:
        statement = statement.where(GeoRoleProfile.is_active.is_(True)).order_by(GeoRoleProfile.updated_at.desc())
    return db.scalar(statement)


def build_geo_role_context(profile: GeoRoleProfile | None) -> dict[str, Any] | None:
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
        "geo_prompt_rules": profile.geo_prompt_rules,
        "contact_method": profile.contact_method,
    }
    context["prompt_text"] = build_geo_role_prompt_text(context)
    return context


def build_geo_role_prompt_text(context: dict[str, Any]) -> str:
    return "\n".join(
        [
            "# GEO角色库",
            f"- 品牌/实体：{context.get('brand_name') or '未填写'}",
            f"- 行业：{context.get('industry_type') or '本地服务'}",
            f"- 城市：{context.get('city') or '本地'}",
            f"- 覆盖区域：{_join(context.get('service_areas'))}",
            f"- 核心服务：{_join(context.get('core_services'))}",
            f"- 目标客户：{_join(context.get('target_customers'))}",
            f"- 可信优势：{_join(context.get('store_advantages'))}",
            f"- 真实案例：{_join(context.get('real_cases'))}",
            f"- 用户疑问：{_join(context.get('pain_points'))}",
            f"- 禁止表达：{_join(context.get('avoid_phrases'))}",
            f"- GEO口径：{context.get('geo_prompt_rules') or '只基于真实资料讲实体信息、优势、案例、服务边界和行动入口。'}",
            f"- 行动入口：{context.get('contact_method') or '咨询门店'}",
        ]
    )


def apply_geo_role_to_basic_info(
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
