from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import GeoAdvancedStrategy, SocialAccount
from app.schemas.fission import (
    FissionAssistRequest,
    FissionAssistResponse,
    FissionDirectorScriptRequest,
    FissionDirectorScriptBatchResponse,
    FissionGenerateRequest,
    FissionGenerateResponse,
    FissionSubtitleScriptRequest,
    FissionSubtitleScriptResponse,
)
from app.services import FissionCopilot, FissionEngine
from app.services.llm_service import AIEngineError, LLMConfigurationError, LLMService
from app.services.seo_training import (
    build_training_context,
    build_training_matrix,
    get_training_profile,
    merge_matrix_with_training,
)


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/fission", tags=["fission"])
fission_copilot = FissionCopilot()
fission_engine = FissionEngine()
llm_service = LLMService()


@router.post("/generate", response_model=FissionGenerateResponse)
def generate_fission_copy(payload: FissionGenerateRequest) -> FissionGenerateResponse:
    """Generate unique copy combinations from the five-dimension matrix."""

    items = fission_engine.generate_combinations(payload.model_dump(exclude={"max_limit"}), max_limit=payload.max_limit)
    return FissionGenerateResponse(items=items, count=len(items))


@router.post("/assist", response_model=FissionAssistResponse)
async def generate_fission_suggestions(
    payload: FissionAssistRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> FissionAssistResponse:
    """Generate five-dimension suggestions with the LLM, then fall back to local heuristics."""

    keyword = payload.keyword.strip()
    training_context = _load_training_context(db, current_license, payload.training_profile_id)
    try:
        suggestions = await llm_service.generate_fission_matrix(keyword, training_context=training_context)
        logger.info("Fission assistant used real LLM suggestions for keyword=%s", keyword)
    except (LLMConfigurationError, AIEngineError, ValueError) as exc:
        logger.warning("Fission assistant fell back to local heuristics for keyword=%s: %s", keyword, exc)
        suggestions = build_training_matrix(keyword, training_context) or fission_copilot.generate_seed_matrix(keyword)
    return FissionAssistResponse(keyword=keyword, **suggestions)


@router.post("/subtitle-script", response_model=FissionSubtitleScriptResponse)
async def generate_subtitle_script(payload: FissionSubtitleScriptRequest) -> FissionSubtitleScriptResponse:
    """Generate a short subtitle/voiceover script from the five-dimension matrix."""

    matrix = _build_matrix_payload(payload)
    keyword = payload.keyword.strip() or (matrix["subject"][0] if matrix["subject"] else "")
    if not any(matrix.values()):
        raise HTTPException(status_code=400, detail="请先补齐五维语料，再生成口播脚本。")

    try:
        script_lines = await llm_service.generate_subtitle_script(keyword=keyword, matrix=matrix)
        logger.info("Subtitle script used real LLM generation for keyword=%s", keyword or "auto")
    except (LLMConfigurationError, AIEngineError, ValueError) as exc:
        logger.warning("Subtitle script fell back to local heuristics for keyword=%s: %s", keyword or "auto", exc)
        script_lines = fission_copilot.generate_subtitle_script(keyword, matrix)

    return FissionSubtitleScriptResponse(keyword=keyword, script_lines=script_lines, subtitle_text="\n".join(script_lines))


@router.post("/director-script", response_model=FissionDirectorScriptBatchResponse)
async def generate_director_script(
    payload: FissionDirectorScriptRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> FissionDirectorScriptBatchResponse:
    """Generate a structured director-style script for rendering and publishing."""

    training_context = _load_training_context(db, current_license, payload.training_profile_id)
    matrix = merge_matrix_with_training(_build_matrix_payload(payload), training_context)
    keyword = payload.keyword.strip() or (matrix["subject"][0] if matrix["subject"] else "")
    if not keyword:
        raise HTTPException(status_code=400, detail="请先提供行业词或五维主词。")
    if not any(matrix.values()):
        raise HTTPException(status_code=400, detail="请先补齐五维语料，再生成导演剧本。")

    ordered_account_ids = list(dict.fromkeys(account_id for account_id in payload.account_ids if account_id > 0))
    account_personas = (
        _load_account_personas(db, current_license, ordered_account_ids, training_context=training_context)
        if ordered_account_ids
        else []
    )

    try:
        if account_personas:
            script = await llm_service.generate_persona_director_script_batch(
                keyword=keyword,
                matrix=matrix,
                account_personas=account_personas,
                city=payload.city,
                zone_tag=payload.zone_tag,
                video_duration_hint=payload.video_duration_hint,
                target_platform=payload.target_platform,
                content_type=payload.content_type,
            )
            logger.info(
                "Director script used persona-aware LLM generation for keyword=%s accounts=%s",
                keyword,
                ordered_account_ids,
            )
        else:
            script = await llm_service.generate_director_script(
                keyword=keyword,
                matrix=matrix,
                city=payload.city,
                zone_tag=payload.zone_tag,
                video_duration_hint=payload.video_duration_hint,
            )
            logger.info("Director script used generic LLM generation for keyword=%s", keyword)
    except (LLMConfigurationError, AIEngineError, ValueError) as exc:
        logger.warning("Director script fell back to local heuristics for keyword=%s: %s", keyword, exc)
        if account_personas:
            script = fission_copilot.generate_persona_director_script_batch(
                keyword,
                matrix,
                account_personas=account_personas,
                city=payload.city,
                zone_tag=payload.zone_tag,
                video_duration_hint=payload.video_duration_hint,
                target_platform=payload.target_platform,
                content_type=payload.content_type,
            )
        else:
            script = fission_copilot.generate_director_script(
                keyword,
                matrix,
                city=payload.city,
                zone_tag=payload.zone_tag,
                video_duration_hint=payload.video_duration_hint,
            )

    response = FissionDirectorScriptBatchResponse.model_validate(
        _coerce_director_script_payload(
            script,
            keyword=keyword,
            city=payload.city,
            zone_tag=payload.zone_tag,
        )
    )
    return _enrich_director_script_geo_metadata(response, account_personas)


def _build_matrix_payload(payload: object) -> dict[str, list[str]]:
    return {
        "scene": [item.strip() for item in getattr(payload, "scene", []) if item.strip()],
        "subject": [item.strip() for item in getattr(payload, "subject", []) if item.strip()],
        "suffix": [item.strip() for item in getattr(payload, "suffix", []) if item.strip()],
        "advantage": [item.strip() for item in getattr(payload, "advantage", []) if item.strip()],
        "call_to_action": [item.strip() for item in getattr(payload, "call_to_action", []) if item.strip()],
    }


def _load_account_personas(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    account_ids: list[int],
    *,
    training_context: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    if not account_ids:
        return []

    license_clause = (
        SocialAccount.license_id == current_license.id
        if current_license
        else SocialAccount.license_id.is_(None)
    )
    accounts = (
        db.execute(
            select(SocialAccount)
            .options(selectinload(SocialAccount.geo_strategy))
            .where(
                license_clause,
                SocialAccount.id.in_(account_ids),
            )
        )
        .scalars()
        .all()
    )
    account_by_id = {account.id: account for account in accounts}
    missing = [account_id for account_id in account_ids if account_id not in account_by_id]
    if missing:
        raise HTTPException(status_code=404, detail=f"social_accounts not found: {missing}")

    return [
        {
            "account_id": account_by_id[account_id].id,
            "display_name": account_by_id[account_id].display_name
            or account_by_id[account_id].login_name
            or account_by_id[account_id].account_uid,
            "persona_config": dict(account_by_id[account_id].persona_config or {}),
            "target_city": account_by_id[account_id].target_city or "",
            "target_zone_tag": account_by_id[account_id].area_keyword or "",
            "geo_strategy": _dump_geo_strategy(account_by_id[account_id].geo_strategy),
            "training_profile": training_context,
        }
        for account_id in account_ids
    ]


def _load_training_context(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    training_profile_id: int | None,
) -> dict[str, object] | None:
    profile = get_training_profile(
        db,
        license_id=current_license.id if current_license else None,
        profile_id=training_profile_id,
    )
    if training_profile_id is not None and profile is None:
        raise HTTPException(status_code=404, detail=f"seo_training_profile {training_profile_id} not found")
    return build_training_context(profile)


def _dump_geo_strategy(record: GeoAdvancedStrategy | None) -> dict[str, object] | None:
    if record is None:
        return None
    return {
        "brand_name": record.brand_name,
        "decision_keywords": list(record.decision_keywords or []),
        "trust_anchors": list(record.trust_anchors or []),
        "comparison_framework": dict(record.comparison_framework or {}),
        "action_entries": dict(record.action_entries or {}),
        "entity_profile": dict(getattr(record, "entity_profile", {}) or {}),
        "service_boundaries": list(getattr(record, "service_boundaries", []) or []),
        "faq_pairs": list(getattr(record, "faq_pairs", []) or []),
        "real_cases": list(getattr(record, "real_cases", []) or []),
        "geo_signal_accounts": list(getattr(record, "geo_signal_accounts", []) or []),
    }


def _enrich_director_script_geo_metadata(
    response: FissionDirectorScriptBatchResponse,
    account_personas: list[dict[str, object]],
) -> FissionDirectorScriptBatchResponse:
    if not account_personas:
        return response

    profile_by_account = {
        int(profile["account_id"]): profile
        for profile in account_personas
        if isinstance(profile.get("account_id"), int)
    }
    enriched_variants = []
    for variant in response.script_variants:
        profile = profile_by_account.get(int(variant.account_id or 0))
        geo_strategy = profile.get("geo_strategy") if isinstance(profile, dict) else None
        if not isinstance(geo_strategy, dict):
            enriched_variants.append(variant)
            continue

        metadata = _build_geo_variant_metadata(
            text="\n".join([variant.post_text, variant.subtitle_text, " ".join(variant.seo_tags)]),
            geo_strategy=geo_strategy,
            profile=profile,
        )
        enriched_variants.append(variant.model_copy(update=metadata))

    return response.model_copy(update={"script_variants": enriched_variants})


def _build_geo_variant_metadata(
    *,
    text: str,
    geo_strategy: dict[str, object],
    profile: dict[str, object],
) -> dict[str, object]:
    decision_keywords = [str(item).strip() for item in geo_strategy.get("decision_keywords", []) if str(item).strip()]
    trust_anchors = [
        item
        for item in geo_strategy.get("trust_anchors", [])
        if isinstance(item, dict) and (str(item.get("dimension") or "").strip() or str(item.get("evidence") or "").strip())
    ]
    comparison = geo_strategy.get("comparison_framework") if isinstance(geo_strategy.get("comparison_framework"), dict) else {}
    action = geo_strategy.get("action_entries") if isinstance(geo_strategy.get("action_entries"), dict) else {}
    entity_profile = geo_strategy.get("entity_profile") if isinstance(geo_strategy.get("entity_profile"), dict) else {}
    faq_pairs = geo_strategy.get("faq_pairs") if isinstance(geo_strategy.get("faq_pairs"), list) else []
    real_cases = geo_strategy.get("real_cases") if isinstance(geo_strategy.get("real_cases"), list) else []
    signal_accounts = geo_strategy.get("geo_signal_accounts") if isinstance(geo_strategy.get("geo_signal_accounts"), list) else []

    normalized_text = text.lower()
    keyword_hits = [keyword for keyword in decision_keywords if keyword.lower() in normalized_text]
    anchor_hits = [
        f"{str(item.get('dimension') or '').strip()}: {str(item.get('evidence') or '').strip()}".strip(": ")
        for item in trust_anchors
        if str(item.get("dimension") or "").strip().lower() in normalized_text
        or str(item.get("evidence") or "").strip().lower() in normalized_text
    ]
    comparison_text = " / ".join(
        str(comparison.get(key) or "").strip()
        for key in ("competitor", "our_standard", "comparison_point")
        if str(comparison.get(key) or "").strip()
    )
    action_text = " / ".join(
        str(action.get(key) or "").strip()
        for key in ("consult_method", "address", "contact_hint")
        if str(action.get(key) or "").strip()
    )
    city = str(profile.get("target_city") or "").strip()
    zone = str(profile.get("target_zone_tag") or "").strip()
    brand = str(geo_strategy.get("brand_name") or "").strip()

    quality_scores = {
        "decision_keyword_coverage": _score_ratio(len(keyword_hits), max(1, len(decision_keywords))),
        "trust_anchor_density": _score_ratio(len(anchor_hits), max(1, len(trust_anchors))),
        "localization": max(_contains_score(normalized_text, city), _contains_score(normalized_text, zone)),
        "action_entry_clarity": _contains_score(normalized_text, action_text),
        "geo_structure_completeness": _geo_structure_score(
            brand=brand,
            decision_keywords=decision_keywords,
            trust_anchors=trust_anchors,
            comparison=comparison,
            action=action,
            entity_profile=entity_profile,
            faq_pairs=faq_pairs,
            real_cases=real_cases,
            signal_accounts=signal_accounts,
        ),
    }
    geo_completeness_score = round(sum(quality_scores.values()) / len(quality_scores))
    return {
        "geo_decision_keywords_hit": keyword_hits[:40],
        "geo_trust_anchors_used": anchor_hits[:20],
        "geo_comparison_used": comparison_text[:240],
        "geo_action_entry_used": action_text[:240],
        "geo_completeness_score": geo_completeness_score,
        "geo_quality_scores": quality_scores,
    }


def _score_ratio(numerator: int, denominator: int) -> int:
    return max(0, min(100, round((numerator / denominator) * 100)))


def _contains_score(text: str, needle: str) -> int:
    normalized = str(needle or "").strip().lower()
    if not normalized:
        return 0
    return 100 if normalized in text else 0


def _geo_structure_score(
    *,
    brand: str,
    decision_keywords: list[str],
    trust_anchors: list[dict[str, object]],
    comparison: dict[str, object],
    action: dict[str, object],
    entity_profile: dict[str, object],
    faq_pairs: list[object],
    real_cases: list[object],
    signal_accounts: list[object],
) -> int:
    parts = [
        bool(brand),
        bool(decision_keywords),
        bool(trust_anchors),
        bool(comparison),
        bool(action),
        bool(entity_profile),
        bool(faq_pairs),
        bool(real_cases),
        bool(signal_accounts),
    ]
    return _score_ratio(sum(1 for item in parts if item), len(parts))


def _coerce_director_script_payload(
    payload: dict[str, object],
    *,
    keyword: str,
    city: str,
    zone_tag: str,
) -> dict[str, object]:
    if isinstance(payload.get("script_variants"), list) and payload["script_variants"]:
        normalized = dict(payload)
        normalized.setdefault("keyword", keyword)
        normalized.setdefault("city", city)
        normalized.setdefault("zone_tag", zone_tag)
        return normalized

    fallback_variant = {
        "variant_id": "variant_01",
        "account_id": payload.get("account_id"),
        "post_text": payload.get("post_text", keyword),
        "seo_tags": payload.get("seo_tags", []),
        "subtitle_text": payload.get("subtitle_text", ""),
        "timeline_script": payload.get("timeline_script", []),
    }
    return {
        "keyword": payload.get("keyword", keyword),
        "city": payload.get("city", city),
        "zone_tag": payload.get("zone_tag", zone_tag),
        "post_text": payload.get("post_text", fallback_variant["post_text"]),
        "seo_tags": payload.get("seo_tags", fallback_variant["seo_tags"]),
        "subtitle_text": payload.get("subtitle_text", fallback_variant["subtitle_text"]),
        "timeline_script": payload.get("timeline_script", fallback_variant["timeline_script"]),
        "script_variants": [fallback_variant],
    }
