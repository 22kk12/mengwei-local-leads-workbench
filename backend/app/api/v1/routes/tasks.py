from __future__ import annotations

import logging
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.api.v1.routes.video import compute_file_md5
from app.models import LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION, LocalTask, SocialAccount
from app.platform_capabilities import normalize_platform, platform_supports
from app.schemas.task_batch import (
    BatchTaskCreateRequest,
    BatchTaskCreateResponse,
    BatchTaskItem,
    BatchTaskPreviewResponse,
    BatchTaskVideoVariant,
)
from app.services.content_quality_gate import evaluate_geo_content_quality, evaluate_seo_content_quality
from app.services.geo_role import build_geo_role_context, get_geo_role_profile
from app.services.manual_action_hub import manual_action_hub
from app.services.seo_training import build_training_context, get_training_profile
from app.utils.poi_deploy_pool import filter_deployable_pois


router = APIRouter(prefix="/tasks", tags=["tasks"])
logger = logging.getLogger(__name__)
DEFAULT_ZONE_SEQUENCE = ("云龙区", "泉山区", "鼓楼区", "铜山区", "新城区")
DEFAULT_COPIES_PER_ACCOUNT = 2
POI_COOLDOWN_DAYS = 7
MAX_DEPLOYABLE_POIS_PER_ZONE = 150


@router.post("/preview_batch", response_model=BatchTaskPreviewResponse)
def preview_task_batch(
    payload: BatchTaskCreateRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> BatchTaskPreviewResponse:
    """Explain the account/copy/video/POI allocation without creating tasks."""

    normalized_items = _normalize_task_items(payload)
    content_quality_issues = _validate_batch_content_quality(
        db,
        payload=payload,
        items=normalized_items,
        current_license_id=current_license.id if current_license else None,
        raise_on_error=False,
    )
    requested_platforms = _normalize_requested_platforms(payload)
    effective_account_ids = {
        account_id
        for account_id in [payload.account_id, *(item.account_id for item in normalized_items)]
        if account_id is not None
    }
    account_by_id = _load_publish_accounts(
        db,
        current_license_id=current_license.id if current_license else None,
        account_ids=effective_account_ids,
    )
    today_poi_pool = _build_today_poi_pool(
        db,
        current_license_id=current_license.id if current_license else None,
        city=(payload.city or "").strip() or None,
        zone_tag=(payload.zone_tag or "").strip() or None,
    )

    planned_rows: list[dict[str, str]] = []
    missing: list[str] = []
    warnings: list[str] = []
    for item in normalized_items:
        account_id = item.account_id if item.account_id is not None else payload.account_id
        bound_account = account_by_id.get(account_id) if account_id is not None else None
        item_platforms = _resolve_item_target_platforms(
            item=item,
            requested_platforms=requested_platforms,
            bound_account=bound_account,
        )
        for target_platform in item_platforms:
            planned_rows.append(
                {
                    "account": str(account_id or "未绑定账号"),
                    "copy": _resolve_copy_id(item, len(planned_rows) + 1),
                    "video": str(item.obfuscated_video_md5 or Path(item.obfuscated_video_path).name),
                    "platform": str(target_platform or "未指定平台"),
                }
            )

    planned_count = len(planned_rows)
    account_count = len({row["account"] for row in planned_rows if row["account"] != "未绑定账号"})
    copy_count = len({row["copy"] for row in planned_rows})
    video_count = len({row["video"] for row in planned_rows})
    available_poi_count = len(today_poi_pool)

    if not planned_count:
        missing.append("没有可生成的发布任务")
    if any(row["account"] == "未绑定账号" for row in planned_rows):
        missing.append("存在未绑定账号的任务")
    if available_poi_count < planned_count and not (payload.target_poi_name or payload.target_poi_id):
        missing.append(f"今日 POI 池不足：需要 {planned_count} 个，当前可用 {available_poi_count} 个")
    missing.extend(content_quality_issues)
    if copy_count < planned_count:
        warnings.append(f"文案会被复用：{copy_count} 篇文案分配给 {planned_count} 条任务")
    if video_count < planned_count:
        warnings.append(f"视频会被复用：{video_count} 条视频分配给 {planned_count} 条任务")

    poi_names = [str(item.get("name") or item.get("poi_id") or "-") for item in today_poi_pool[:planned_count]]
    return BatchTaskPreviewResponse(
        ready=not missing,
        planned_count=planned_count,
        account_count=account_count,
        copy_count=copy_count,
        video_count=video_count,
        available_poi_count=available_poi_count,
        missing=missing,
        warnings=warnings,
        account_task_counts=_count_by_key(row["account"] for row in planned_rows),
        copy_usage_counts=_count_by_key(row["copy"] for row in planned_rows),
        video_usage_counts=_count_by_key(row["video"] for row in planned_rows),
        poi_usage_counts=_count_by_key(poi_names),
    )


@router.post("/create_batch", response_model=BatchTaskCreateResponse, status_code=status.HTTP_201_CREATED)
def create_task_batch(
    payload: BatchTaskCreateRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> BatchTaskCreateResponse:
    """Create pending publishing tasks from generated copy and one or many obfuscated videos."""

    normalized_items = _normalize_task_items(payload)
    if not normalized_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one rendered task item is required",
        )
    _validate_batch_content_quality(
        db,
        payload=payload,
        items=normalized_items,
        current_license_id=current_license.id if current_license else None,
        raise_on_error=True,
    )

    requested_platforms = _normalize_requested_platforms(payload)
    effective_account_ids = {
        account_id
        for account_id in [payload.account_id, *(item.account_id for item in normalized_items)]
        if account_id is not None
    }
    account_by_id = _load_publish_accounts(
        db,
        current_license_id=current_license.id if current_license else None,
        account_ids=effective_account_ids,
    )

    today_poi_pool = _build_today_poi_pool(
        db,
        current_license_id=current_license.id if current_license else None,
        city=(payload.city or "").strip() or None,
        zone_tag=(payload.zone_tag or "").strip() or None,
    )
    used_poi_keys_in_round: set[str] = set()
    tasks: list[LocalTask] = []
    for item in normalized_items:
        account_id = item.account_id if item.account_id is not None else payload.account_id
        bound_account = account_by_id.get(account_id) if account_id is not None else None
        persona_snapshot = _resolve_persona_snapshot(item, bound_account)
        account_display_name = item.account_display_name or _account_display_name(bound_account)
        poi_payload = _assign_task_poi(
            item=item,
            payload=payload,
            today_poi_pool=today_poi_pool,
            used_poi_keys_in_round=used_poi_keys_in_round,
        )
        scheduled_at = _parse_optional_datetime(item.scheduled_at or payload.scheduled_at)
        item_platforms = _resolve_item_target_platforms(
            item=item,
            requested_platforms=requested_platforms,
            bound_account=bound_account,
        )
        for target_platform in item_platforms:
            tasks.append(
                LocalTask(
                    license_id=current_license.id if current_license else None,
                    account_id=account_id,
                    target_platform=target_platform,
                    original_video_path=item.original_video_path,
                    obfuscated_video_path=item.obfuscated_video_path,
                    obfuscated_video_md5=item.obfuscated_video_md5,
                    fission_text=item.fission_text,
                    local_tags=_normalize_local_tags(item.local_tags),
                    script_variant_id=item.script_variant_id,
                    subtitle_text=item.subtitle_text,
                    account_display_name=account_display_name,
                    persona_snapshot=persona_snapshot,
                    copy_id=_resolve_copy_id(item, len(tasks) + 1),
                    copy_performance={},
                    edit_settings=dict(item.edit_settings or payload.edit_settings or {}),
                    timeline_script_payload=item.timeline_script_payload,
                    target_city=poi_payload["city"] or (item.city or payload.city or "").strip() or None,
                    target_zone_tag=poi_payload["zone_tag"] or (item.zone_tag or payload.zone_tag or "").strip() or None,
                    target_poi_id=poi_payload["poi_id"],
                    target_poi_name=poi_payload["name"],
                    target_poi_payload=poi_payload["payload"],
                    poi_locked=bool(poi_payload["name"]),
                    poi_used_at=utc_now() if poi_payload["name"] else None,
                    status="scheduled" if scheduled_at else "pending",
                    scheduled_at=scheduled_at,
                )
            )

    db.add_all(tasks)
    db.commit()
    for task in tasks:
        db.refresh(task)
        logger.info(
            "[task-log] task_created task_id=%s platform=%s account_id=%s city=%s zone=%s",
            task.id,
            task.target_platform or "-",
            task.account_id or "-",
            task.target_city or "-",
            task.target_zone_tag or "-",
        )

    return BatchTaskCreateResponse(
        task_ids=[task.id for task in tasks],
        created_count=len(tasks),
        obfuscated_video_md5=normalized_items[0].obfuscated_video_md5 if len(normalized_items) == 1 else None,
        account_task_counts=_count_by_key(str(task.account_id or "未绑定账号") for task in tasks),
        poi_usage_counts=_count_by_key(task.target_poi_name or "未分配POI" for task in tasks),
        copy_usage_counts=_count_by_key(task.copy_id or task.script_variant_id or task.fission_text[:24] for task in tasks),
    )


@router.post("/{task_id}/resume")
async def resume_waiting_manual_task(
    task_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    statement = select(LocalTask).where(LocalTask.id == task_id)
    if current_license:
        statement = statement.where(LocalTask.license_id == current_license.id)
    task = db.scalar(statement)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Task {task_id} not found")
    if task.status != LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Task {task_id} is not waiting for manual action",
        )
    if not manual_action_hub.has_task(task_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Task {task_id} has no live manual-action session in current process",
        )

    resumed = await manual_action_hub.resume(task_id)
    if not resumed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Task {task_id} manual-action session is no longer resumable",
        )
    logger.info("[task-log] manual_resume task_id=%s", task_id)
    return {"task_id": task_id, "status": "resumed"}


def _normalize_task_items(payload: BatchTaskCreateRequest) -> list[BatchTaskItem]:
    if payload.task_items:
        normalized_items = _clean_task_items(payload.task_items, fallback_city=payload.city, fallback_zone_tag=payload.zone_tag)
        if normalized_items:
            return normalized_items

    cleaned_texts = _clean_fission_texts(payload.fission_texts)
    if not cleaned_texts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one non-empty fission text is required",
        )
    if not (payload.city or "").strip() or not (payload.zone_tag or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="city and zone_tag are required",
        )

    normalized_variants = _normalize_video_variants(payload.video_variants)
    if not normalized_variants:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one obfuscated video variant is required",
        )

    randomized_variants = list(normalized_variants)
    random.shuffle(randomized_variants)
    randomized_texts = list(cleaned_texts)
    random.shuffle(randomized_texts)
    explicit_account_ids = [account_id for account_id in payload.target_account_ids if account_id is not None]
    if explicit_account_ids:
        task_count = len(explicit_account_ids) * min(DEFAULT_COPIES_PER_ACCOUNT, len(randomized_texts))
    else:
        task_count = max(len(randomized_texts), len(randomized_variants))

    expanded_variants = randomized_variants * ((task_count + len(randomized_variants) - 1) // len(randomized_variants))
    normalized_items: list[BatchTaskItem] = []
    for index, variant in enumerate(expanded_variants[:task_count]):
        text_index = index % len(randomized_texts)
        account_id = explicit_account_ids[(index // DEFAULT_COPIES_PER_ACCOUNT) % len(explicit_account_ids)] if explicit_account_ids else None
        normalized_items.append(
            BatchTaskItem(
                account_id=account_id,
                original_video_path=variant.original_video_path,
                obfuscated_video_path=variant.obfuscated_video_path,
                obfuscated_video_md5=variant.obfuscated_video_md5,
                fission_text=randomized_texts[text_index],
                local_tags=payload.local_tags,
                copy_id=f"copy_{text_index + 1:03d}",
                edit_settings=dict(payload.edit_settings or {}),
                scheduled_at=payload.scheduled_at,
                city=payload.city,
                zone_tag=payload.zone_tag,
            )
        )
    return normalized_items


def _clean_task_items(
    items: list[BatchTaskItem],
    *,
    fallback_city: str | None,
    fallback_zone_tag: str | None,
) -> list[BatchTaskItem]:
    normalized: list[BatchTaskItem] = []
    seen_items: set[tuple[str, int | None, str, str]] = set()
    for raw_item in items:
        obfuscated_video_path = Path(raw_item.obfuscated_video_path).expanduser().resolve()
        if not obfuscated_video_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Obfuscated video not found: {obfuscated_video_path}",
            )
        normalized_path = str(obfuscated_video_path)
        text = raw_item.fission_text.strip()
        if not text:
            continue
        target_platform = str(raw_item.target_platform or "").strip()
        dedupe_key = (normalized_path, raw_item.account_id, target_platform, text)
        if dedupe_key in seen_items:
            continue
        seen_items.add(dedupe_key)
        city = (raw_item.city or fallback_city or "").strip()
        zone_tag = (raw_item.zone_tag or fallback_zone_tag or "").strip()
        if not city or not zone_tag:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="city and zone_tag are required for every task item",
            )
        normalized.append(
            BatchTaskItem(
                account_id=raw_item.account_id,
                target_platform=raw_item.target_platform,
                original_video_path=str(Path(raw_item.original_video_path).expanduser().resolve()),
                obfuscated_video_path=normalized_path,
                obfuscated_video_md5=raw_item.obfuscated_video_md5 or compute_file_md5(obfuscated_video_path),
                fission_text=text,
                local_tags=raw_item.local_tags,
                script_variant_id=(raw_item.script_variant_id or "").strip() or None,
                subtitle_text=(raw_item.subtitle_text or "").strip() or None,
                account_display_name=(raw_item.account_display_name or "").strip() or None,
                persona_snapshot=dict(raw_item.persona_snapshot or {}),
                copy_id=(raw_item.copy_id or "").strip() or None,
                edit_settings=dict(raw_item.edit_settings or {}),
                scheduled_at=raw_item.scheduled_at,
                target_poi_id=(raw_item.target_poi_id or "").strip() or None,
                target_poi_name=(raw_item.target_poi_name or "").strip() or None,
                target_poi_payload=dict(raw_item.target_poi_payload or {}),
                timeline_script_payload=list(raw_item.timeline_script_payload or []),
                city=city,
                zone_tag=zone_tag,
            )
        )
    return normalized


def _normalize_video_variants(video_variants: list[BatchTaskVideoVariant]) -> list[BatchTaskVideoVariant]:
    normalized: list[BatchTaskVideoVariant] = []
    seen_paths: set[str] = set()

    for variant in video_variants:
        obfuscated_video_path = Path(variant.obfuscated_video_path).expanduser().resolve()
        if not obfuscated_video_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Obfuscated video not found: {obfuscated_video_path}",
            )
        normalized_path = str(obfuscated_video_path)
        if normalized_path in seen_paths:
            continue
        seen_paths.add(normalized_path)
        normalized.append(
            BatchTaskVideoVariant(
                original_video_path=str(Path(variant.original_video_path).expanduser().resolve()),
                obfuscated_video_path=normalized_path,
                obfuscated_video_md5=variant.obfuscated_video_md5 or compute_file_md5(obfuscated_video_path),
            )
        )

    return normalized


def _clean_fission_texts(texts: list[str]) -> list[str]:
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw_text in texts:
        text = raw_text.strip()
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)
    return cleaned


def _normalize_local_tags(raw_tags: str | None) -> str | None:
    if raw_tags is None:
        return None
    tags = " ".join(item.strip() for item in raw_tags.replace("\r", "\n").split("\n") if item.strip())
    return tags or None


def _normalize_requested_platforms(payload: BatchTaskCreateRequest) -> list[str]:
    raw_platforms = [payload.target_platform, *payload.target_platforms]
    normalized: list[str] = []
    seen: set[str] = set()
    for raw_platform in raw_platforms:
        platform = str(raw_platform or "").strip()
        if not platform:
            continue
        normalized_platform = normalize_platform(platform)
        if not platform_supports(normalized_platform, "commercial_publish"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Target platform does not support commercial publishing: {platform}",
            )
        if normalized_platform in seen:
            continue
        seen.add(normalized_platform)
        normalized.append(normalized_platform)
    return normalized


def _validate_batch_content_quality(
    db: DBSession,
    *,
    payload: BatchTaskCreateRequest,
    items: list[BatchTaskItem],
    current_license_id: int | None,
    raise_on_error: bool,
) -> list[str]:
    mode = _resolve_content_quality_mode(db, payload=payload, current_license_id=current_license_id)
    if mode == "off":
        return []

    context = _load_content_quality_context(db, mode=mode, payload=payload, current_license_id=current_license_id)
    if context is None:
        message = "内容质量检查缺少角色训练库，请先保存 SEO 角色训练库或 GEO 角色库。"
        if raise_on_error:
            raise HTTPException(status_code=422, detail={"code": "missing_content_quality_profile", "messages": [message]})
        return [message]

    issues: list[str] = []
    for index, item in enumerate(items, start=1):
        result = (
            evaluate_geo_content_quality(item.fission_text, context)
            if mode == "geo"
            else evaluate_seo_content_quality(item.fission_text, context)
        )
        if result.ready:
            continue
        issue = f"文案{index}质检未通过：{'；'.join(result.messages[:4])}"
        issues.append(issue)

    if issues and raise_on_error:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "content_quality_failed",
                "mode": mode,
                "messages": issues,
            },
        )
    return issues


def _resolve_content_quality_mode(
    db: DBSession,
    *,
    payload: BatchTaskCreateRequest,
    current_license_id: int | None,
) -> str:
    if payload.content_quality_mode in {"off", "seo", "geo"}:
        return payload.content_quality_mode
    if get_training_profile(db, license_id=current_license_id, profile_id=payload.seo_training_profile_id) is not None:
        return "seo"
    if get_geo_role_profile(db, license_id=current_license_id, profile_id=payload.geo_role_profile_id) is not None:
        return "geo"
    return "off"


def _load_content_quality_context(
    db: DBSession,
    *,
    mode: str,
    payload: BatchTaskCreateRequest,
    current_license_id: int | None,
) -> dict[str, Any] | None:
    if mode == "geo":
        profile = get_geo_role_profile(db, license_id=current_license_id, profile_id=payload.geo_role_profile_id)
        return build_geo_role_context(profile)
    profile = get_training_profile(db, license_id=current_license_id, profile_id=payload.seo_training_profile_id)
    return build_training_context(profile)


def _load_publish_accounts(
    db: DBSession,
    *,
    current_license_id: int | None,
    account_ids: set[int],
) -> dict[int, SocialAccount]:
    if not account_ids:
        return {}

    statement = select(SocialAccount).where(SocialAccount.id.in_(sorted(account_ids)))
    if current_license_id is not None:
        statement = statement.where(SocialAccount.license_id == current_license_id)
    accounts = list(db.scalars(statement))
    account_by_id = {account.id: account for account in accounts}
    missing_ids = sorted(account_ids - set(account_by_id))
    if missing_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SocialAccount not found: {missing_ids}",
        )

    unsupported_ids = [
        account.id
        for account in account_by_id.values()
        if not platform_supports(account.platform, "commercial_publish")
    ]
    if unsupported_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Account platform does not support commercial publishing: {unsupported_ids}",
        )

    return account_by_id


def _resolve_item_target_platforms(
    *,
    item: BatchTaskItem,
    requested_platforms: list[str],
    bound_account: SocialAccount | None,
) -> list[str | None]:
    item_platform = str(item.target_platform or "").strip()
    normalized_item_platform = normalize_platform(item_platform) if item_platform else None
    if normalized_item_platform and not platform_supports(normalized_item_platform, "commercial_publish"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Target platform does not support commercial publishing: {item.target_platform}",
        )

    if bound_account is not None:
        bound_platform = normalize_platform(bound_account.platform)
        if normalized_item_platform and normalized_item_platform != bound_platform:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Task account/platform mismatch: account {bound_account.id} -> {bound_platform}, item -> {normalized_item_platform}",
            )
        if requested_platforms and any(platform != bound_platform for platform in requested_platforms):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Task account/platform mismatch: account {bound_account.id} only supports bound platform {bound_platform}",
            )
        return [bound_platform]

    if normalized_item_platform:
        return [normalized_item_platform]
    if requested_platforms:
        return requested_platforms
    return [None]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_optional_datetime(raw_value: str | None) -> datetime | None:
    value = str(raw_value or "").strip()
    if not value:
        return None
    try:
        normalized = value.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"发布日期格式不正确：{raw_value}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _account_display_name(account: SocialAccount | None) -> str | None:
    if account is None:
        return None
    return account.display_name or account.login_name or account.account_uid


def _resolve_persona_snapshot(item: BatchTaskItem, account: SocialAccount | None) -> dict[str, Any]:
    if item.persona_snapshot:
        return dict(item.persona_snapshot)
    if account is None:
        return {}
    return dict(account.persona_config or {})


def _resolve_copy_id(item: BatchTaskItem, fallback_index: int) -> str:
    return (item.copy_id or item.script_variant_id or f"copy_{fallback_index:03d}").strip()


def _build_today_poi_pool(
    db: DBSession,
    *,
    current_license_id: int | None,
    city: str | None,
    zone_tag: str | None,
) -> list[dict[str, Any]]:
    from app.models import LocalPOIAsset

    if not city:
        return []
    zone_sequence = _build_zone_sequence(db, current_license_id=current_license_id, city=city, zone_tag=zone_tag)
    cooling_names = _load_recently_used_poi_names(
        db,
        current_license_id=current_license_id,
        cooldown_days=POI_COOLDOWN_DAYS,
    )
    pool: list[dict[str, Any]] = []
    for zone in zone_sequence:
        statement = (
            select(LocalPOIAsset)
            .where(LocalPOIAsset.city == city, LocalPOIAsset.zone_tag == zone)
            .order_by(LocalPOIAsset.name.asc(), LocalPOIAsset.id.asc())
        )
        if current_license_id is not None:
            statement = statement.where(LocalPOIAsset.license_id == current_license_id)
        zone_records = [
            {
                "poi_id": asset.poi_id or str(asset.id),
                "name": asset.name,
                "address": asset.address or "",
                "location": asset.location or "",
                "city": asset.city,
                "zone_tag": asset.zone_tag,
            }
            for asset in db.scalars(statement)
            if asset.name
        ]
        for candidate in filter_deployable_pois(zone_records)[:MAX_DEPLOYABLE_POIS_PER_ZONE]:
            if str(candidate.get("name") or "") in cooling_names:
                continue
            pool.append(candidate)
    return pool


def _build_zone_sequence(
    db: DBSession,
    *,
    current_license_id: int | None,
    city: str | None,
    zone_tag: str | None,
) -> list[str]:
    ordered = _load_city_zone_tags(db, current_license_id=current_license_id, city=city)
    if not ordered:
        ordered = list(DEFAULT_ZONE_SEQUENCE)
    for default_zone in DEFAULT_ZONE_SEQUENCE:
        if default_zone not in ordered:
            ordered.append(default_zone)
    if zone_tag and zone_tag not in ordered:
        ordered.insert(0, zone_tag)
    if zone_tag and zone_tag in ordered:
        index = ordered.index(zone_tag)
        return ordered[index:] + ordered[:index]
    return ordered


def _load_city_zone_tags(db: DBSession, *, current_license_id: int | None, city: str | None) -> list[str]:
    from app.models import LocalPOIAsset

    if not city:
        return []
    statement = (
        select(LocalPOIAsset.zone_tag)
        .where(LocalPOIAsset.city == city)
        .group_by(LocalPOIAsset.zone_tag)
        .order_by(LocalPOIAsset.zone_tag.asc())
    )
    if current_license_id is not None:
        statement = statement.where(LocalPOIAsset.license_id == current_license_id)
    return [str(zone).strip() for zone in db.scalars(statement) if str(zone or "").strip()]


def _load_recently_used_poi_names(
    db: DBSession,
    *,
    current_license_id: int | None,
    cooldown_days: int,
) -> set[str]:
    start = utc_now() - timedelta(days=max(0, cooldown_days))
    statement = select(LocalTask.target_poi_name).where(
        LocalTask.target_poi_name.is_not(None),
        LocalTask.poi_used_at.is_not(None),
        LocalTask.poi_used_at >= start,
    )
    if current_license_id is not None:
        statement = statement.where(LocalTask.license_id == current_license_id)
    return {str(name).strip() for name in db.scalars(statement) if str(name or "").strip()}


def _assign_task_poi(
    *,
    item: BatchTaskItem,
    payload: BatchTaskCreateRequest,
    today_poi_pool: list[dict[str, Any]],
    used_poi_keys_in_round: set[str],
) -> dict[str, Any]:
    explicit_name = (item.target_poi_name or payload.target_poi_name or "").strip()
    explicit_poi_id = (item.target_poi_id or payload.target_poi_id or "").strip()
    explicit_payload = dict(payload.target_poi_payload or {})
    explicit_payload.update(dict(item.target_poi_payload or {}))
    if explicit_name or explicit_poi_id:
        return {
            "poi_id": explicit_poi_id or explicit_name,
            "name": explicit_name or explicit_poi_id,
            "city": item.city or payload.city,
            "zone_tag": item.zone_tag or payload.zone_tag,
            "payload": {
                **explicit_payload,
                "poi_locked": True,
                "poi_source": "explicit",
            },
        }

    for candidate in today_poi_pool:
        key = str(candidate.get("name") or candidate.get("poi_id") or "").strip()
        if not key or key in used_poi_keys_in_round:
            continue
        used_poi_keys_in_round.add(key)
        return {
            "poi_id": str(candidate.get("poi_id") or key),
            "name": key,
            "city": str(candidate.get("city") or item.city or payload.city or ""),
            "zone_tag": str(candidate.get("zone_tag") or item.zone_tag or payload.zone_tag or ""),
            "payload": {
                **explicit_payload,
                **candidate,
                "poi_locked": True,
                "poi_source": "today_pool",
            },
        }

    return {
        "poi_id": "",
        "name": "",
        "city": item.city or payload.city,
        "zone_tag": item.zone_tag or payload.zone_tag,
        "payload": {
            **explicit_payload,
            "poi_locked": False,
            "poi_source": "empty",
        },
    }


def _count_by_key(values: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for raw_value in values:
        key = str(raw_value or "").strip() or "-"
        counts[key] = counts.get(key, 0) + 1
    return counts
