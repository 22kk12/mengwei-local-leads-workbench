import hashlib
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import delete, select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import LocalPOIAsset, LocalTask, SocialAccount
from app.schemas.local_task import (
    LocalTaskCopyCleanupResponse,
    LocalTaskCreate,
    LocalTaskPreflightResponse,
    LocalTaskPublishCheckResponse,
    LocalTaskRepairPublishInputsResponse,
    LocalTaskRead,
    LocalTaskRetryAfterPreflightResponse,
    LocalTaskUpdate,
)
from app.services.account_status_checker import refresh_account_auth_status
from app.services.crud import delete_record, get_record_or_404, list_records, persist_record, update_record
from app.services.copy_quality import evaluate_copy_quality, normalize_copy_text
from app.services.publish_check import build_publish_check


router = APIRouter(prefix="/local-tasks", tags=["local-tasks"])
REPAIR_VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}


@router.get("", response_model=list[LocalTaskRead])
def list_local_tasks(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    account_id: int | None = None,
    status_filter: str | None = None,
):
    return list_records(
        db,
        LocalTask,
        filters={
            "license_id": current_license.id if current_license else None,
            "account_id": account_id,
            "status": status_filter,
        },
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=LocalTaskRead, status_code=status.HTTP_201_CREATED)
def create_local_task(payload: LocalTaskCreate, db: DBSession, current_license: OptionalCurrentLicense):
    return persist_record(
        db,
        LocalTask(
            license_id=current_license.id if current_license else None,
            **payload.model_dump(),
        ),
    )


@router.delete("/bulk-delete")
def remove_local_tasks(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    account_id: int | None = None,
    status_filter: str | None = None,
):
    statement = delete(LocalTask)
    if current_license is not None:
        statement = statement.where(LocalTask.license_id == current_license.id)
    if account_id is not None:
        statement = statement.where(LocalTask.account_id == account_id)
    if status_filter:
        statement = statement.where(LocalTask.status == status_filter)

    result = db.execute(statement)
    db.commit()
    return {"deleted_count": result.rowcount or 0}


@router.delete("/cleanup-readiness-warnings")
def cleanup_unready_pending_tasks(
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    records = _list_unready_pending_tasks(db, current_license.id if current_license else None)
    deleted_ids = [record.id for record in records]
    for record in records:
        db.delete(record)
    db.commit()
    return {"deleted_count": len(deleted_ids), "task_ids": deleted_ids}


@router.post("/{task_id}/preflight", response_model=LocalTaskPreflightResponse)
async def preflight_local_task(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    return await _preflight_task_account(db, task)


@router.post("/{task_id}/retry-after-preflight", response_model=LocalTaskRetryAfterPreflightResponse)
async def retry_local_task_after_preflight(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    preflight = await _preflight_task_account(db, task)
    if not preflight.ready:
        db.refresh(task)
        return LocalTaskRetryAfterPreflightResponse(**preflight.model_dump(), task=task)

    task.status = "pending"
    task.failure_reason = None
    task.scheduled_at = None
    task.published_at = None
    task.retry_count = 0
    db.commit()
    db.refresh(task)
    return LocalTaskRetryAfterPreflightResponse(
        task_id=task.id,
        ready=True,
        account_id=task.account_id,
        account_status=preflight.account_status,
        probe_status=preflight.probe_status,
        message="账号状态正常，任务已重新放回待发布队列。",
        task=task,
    )


@router.get("/{task_id}/publish-check", response_model=LocalTaskPublishCheckResponse)
def check_local_task_before_publish(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    return build_publish_check(task)


@router.post("/{task_id}/repair-publish-inputs", response_model=LocalTaskRepairPublishInputsResponse)
def repair_local_task_publish_inputs(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    repaired_fields: list[str] = []

    if task.account_id is None:
        account = _find_repair_account(db, task, current_license.id if current_license else None)
        if account is not None:
            task.account_id = account.id
            task.account = account
            task.account_display_name = account.display_name or account.login_name or account.account_uid
            if not task.target_platform:
                task.target_platform = account.platform
            if not task.target_city:
                task.target_city = account.target_city
            if not task.target_zone_tag:
                task.target_zone_tag = account.area_keyword
            repaired_fields.append("account_id")

    if not str(task.target_poi_name or task.target_poi_id or "").strip():
        poi = _find_repair_poi(db, task, current_license.id if current_license else None)
        if poi is not None:
            task.target_poi_id = poi.poi_id or poi.name
            task.target_poi_name = poi.name
            payload = dict(task.target_poi_payload or {})
            payload.update(
                {
                    "poi_asset_id": poi.id,
                    "poi_id": poi.poi_id,
                    "name": poi.name,
                    "address": poi.address or "",
                    "location": poi.location or "",
                    "city": poi.city,
                    "zone_tag": poi.zone_tag,
                    "repair_source": "local_poi_asset",
                }
            )
            task.target_poi_payload = payload
            repaired_fields.append("target_poi")

    if _needs_repair_video(task):
        video_file = _find_repair_video(db, task, current_license.id if current_license else None)
        if video_file is not None:
            task.obfuscated_video_path = str(video_file)
            task.obfuscated_video_md5 = _compute_file_md5(video_file)
            repaired_fields.append("obfuscated_video_path")

    if task.status == "failed":
        task.status = "pending"
        task.failure_reason = None
        repaired_fields.append("status")

    db.commit()
    db.refresh(task)
    publish_check = build_publish_check(task)
    remaining_error_codes = [item.code for item in publish_check.errors]
    message = (
        "已自动补齐可补项，任务可以进入发布队列。"
        if publish_check.ready
        else f"已自动补齐可补项，仍需处理：{', '.join(remaining_error_codes) or '未知问题'}"
    )
    return LocalTaskRepairPublishInputsResponse(
        task_id=task.id,
        ready=publish_check.ready,
        repaired_fields=repaired_fields,
        remaining_error_codes=remaining_error_codes,
        message=message,
        publish_check=publish_check,
        task=task,
    )


@router.post("/{task_id}/cleanup-copy", response_model=LocalTaskCopyCleanupResponse)
def cleanup_local_task_copy(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    original_text = str(task.fission_text or "")
    cleaned_text = normalize_copy_text(original_text)
    changed = cleaned_text != original_text
    if changed:
        task.fission_text = cleaned_text
        db.commit()
        db.refresh(task)

    quality = evaluate_copy_quality(task.fission_text)
    publish_check = build_publish_check(task)
    message = (
        "文案已整理，请确认内容是否符合真实案例。"
        if changed
        else "文案格式无需整理，请确认内容是否真实清楚。"
    )
    return LocalTaskCopyCleanupResponse(
        task_id=task.id,
        changed=changed,
        original_text=original_text,
        cleaned_text=cleaned_text,
        warning_codes=quality.warning_codes,
        message=message,
        publish_check=publish_check,
        task=task,
    )


@router.get("/{task_id}", response_model=LocalTaskRead)
def get_local_task(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    return get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )


@router.patch("/{task_id}", response_model=LocalTaskRead)
def patch_local_task(task_id: int, payload: LocalTaskUpdate, db: DBSession, current_license: OptionalCurrentLicense):
    task = get_record_or_404(
        db,
        LocalTask,
        task_id,
        license_id=current_license.id if current_license else None,
    )
    return update_record(db, task, payload.model_dump(exclude_unset=True))


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_local_task(task_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    delete_record(
        db,
        get_record_or_404(
            db,
            LocalTask,
            task_id,
            license_id=current_license.id if current_license else None,
        ),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _list_unready_pending_tasks(db: DBSession, license_id: int | None) -> list[LocalTask]:
    query = db.query(LocalTask).filter(LocalTask.status.in_(("pending", "scheduled")))
    if license_id is not None:
        query = query.filter(LocalTask.license_id == license_id)
    records = query.order_by(LocalTask.id.asc()).all()
    return [record for record in records if _is_unready_legacy_task(record)]


def _is_unready_legacy_task(task: LocalTask) -> bool:
    # Conservative cleanup: only remove tasks that look like legacy generated rows
    # without the binding snapshots needed by the current SEO matrix workflow.
    return (
        task.account_id is None
        and not task.account_display_name
        and not task.persona_snapshot
        and not task.target_poi_name
        and not task.target_poi_id
    )


def _find_repair_account(db: DBSession, task: LocalTask, license_id: int | None) -> SocialAccount | None:
    statement = select(SocialAccount).where(SocialAccount.auth_status == "connected").order_by(SocialAccount.id.asc())
    if license_id is not None:
        statement = statement.where(SocialAccount.license_id == license_id)
    if task.target_platform:
        statement = statement.where(SocialAccount.platform == task.target_platform)
    accounts = list(db.scalars(statement))
    if not accounts:
        return None

    def score(account: SocialAccount) -> int:
        value = 0
        if task.target_city and account.target_city == task.target_city:
            value += 2
        if task.target_zone_tag and account.area_keyword == task.target_zone_tag:
            value += 3
        return value

    return sorted(accounts, key=lambda account: (-score(account), account.id))[0]


def _find_repair_poi(db: DBSession, task: LocalTask, license_id: int | None) -> LocalPOIAsset | None:
    statement = select(LocalPOIAsset).order_by(LocalPOIAsset.name.asc(), LocalPOIAsset.id.asc())
    if license_id is not None:
        statement = statement.where(LocalPOIAsset.license_id == license_id)
    if task.target_city:
        statement = statement.where(LocalPOIAsset.city == task.target_city)
    if task.target_zone_tag:
        statement = statement.where(LocalPOIAsset.zone_tag == task.target_zone_tag)
    return db.scalar(statement)


def _needs_repair_video(task: LocalTask) -> bool:
    raw_path = str(task.obfuscated_video_path or "").strip()
    if not raw_path:
        return True
    try:
        return not Path(raw_path).expanduser().resolve().exists()
    except OSError:
        return True


def _find_repair_video(db: DBSession, task: LocalTask, license_id: int | None) -> Path | None:
    used_paths = _used_video_paths(db, license_id=license_id, exclude_task_id=task.id)
    candidates = [
        video_file
        for directory in _generated_video_dirs()
        for video_file in directory.glob("*")
        if video_file.is_file()
        and video_file.suffix.lower() in REPAIR_VIDEO_SUFFIXES
        and str(video_file.resolve()) not in used_paths
    ]
    if not candidates:
        return None

    original_stem = Path(str(task.original_video_path or "")).stem.lower()

    def sort_key(video_file: Path) -> tuple[int, float, str]:
        stem = video_file.stem.lower()
        stem_match = 1 if original_stem and original_stem in stem else 0
        return (stem_match, video_file.stat().st_mtime, video_file.name)

    return sorted(candidates, key=sort_key, reverse=True)[0].resolve()


def _generated_video_dirs() -> list[Path]:
    from app.core.config import get_settings

    output_dir = Path(get_settings().video_output_dir).expanduser().resolve()
    if not output_dir.exists():
        return []
    return [output_dir]


def _used_video_paths(db: DBSession, *, license_id: int | None, exclude_task_id: int) -> set[str]:
    statement = select(LocalTask.original_video_path, LocalTask.obfuscated_video_path).where(LocalTask.id != exclude_task_id)
    if license_id is not None:
        statement = statement.where(LocalTask.license_id == license_id)

    used_paths: set[str] = set()
    for original_video_path, obfuscated_video_path in db.execute(statement):
        for raw_path in (original_video_path, obfuscated_video_path):
            normalized = _normalize_existing_path(raw_path)
            if normalized:
                used_paths.add(normalized)
    return used_paths


def _normalize_existing_path(raw_path: str | None) -> str | None:
    raw_value = str(raw_path or "").strip()
    if not raw_value:
        return None
    try:
        resolved = Path(raw_value).expanduser().resolve()
    except OSError:
        return None
    return str(resolved) if resolved.exists() else None


def _compute_file_md5(file_path: Path) -> str:
    digest = hashlib.md5()
    with file_path.open("rb") as file_stream:
        for chunk in iter(lambda: file_stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def _preflight_task_account(db: DBSession, task: LocalTask) -> LocalTaskPreflightResponse:
    if task.account is None:
        task.failure_reason = "任务未绑定发布账号，请先选择账号后再发布。"
        db.commit()
        return LocalTaskPreflightResponse(
            task_id=task.id,
            ready=False,
            account_id=None,
            account_status=None,
            probe_status=None,
            message=task.failure_reason,
        )

    try:
        result = await refresh_account_auth_status(task.account, db)
    except RuntimeError as exc:
        task.failure_reason = f"账号状态检查失败：{exc}"
        db.commit()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=task.failure_reason) from exc

    effective_status = task.account.effective_auth_status
    ready = effective_status == "connected"
    if not ready:
        task.failure_reason = (
            f"{result.message} 账号当前有效状态为 {effective_status}，"
            "请先在账号管理中重新体检或授权，再重试任务。"
        )
        db.commit()

    return LocalTaskPreflightResponse(
        task_id=task.id,
        ready=ready,
        account_id=task.account_id,
        account_status=effective_status,
        probe_status=result.probe_status,
        message=result.message if ready else str(task.failure_reason),
    )


def _build_publish_check(task: LocalTask) -> LocalTaskPublishCheckResponse:
    checks: list[LocalTaskPublishCheckItem] = []
    errors: list[LocalTaskPublishCheckItem] = []
    warnings: list[LocalTaskPublishCheckItem] = []

    def add(code: str, level: str, message: str) -> None:
        item = LocalTaskPublishCheckItem(code=code, level=level, message=message)
        checks.append(item)
        if level == "error":
            errors.append(item)
        elif level == "warning":
            warnings.append(item)

    if task.account_id is None:
        add("missing_account", "error", "未绑定发布账号。")
    elif task.account is not None and task.account.auth_status != "connected":
        add("account_not_connected", "error", f"账号当前状态为 {task.account.auth_status}，请先体检或重新授权。")
    else:
        add("account_ready", "ok", "已绑定发布账号。")

    if not str(task.fission_text or "").strip():
        add("missing_copy", "error", "发布文案为空，请先编辑文案。")
    else:
        add("copy_ready", "ok", "发布文案已填写。")

    video_path = _task_video_path(task)
    preview_url = _build_task_preview_url(video_path)
    if video_path is None:
        add("missing_video", "error", "未绑定剪辑后视频。")
    elif not video_path.exists():
        add("missing_video", "error", f"视频文件不存在：{video_path}")
    elif preview_url is None:
        add("video_preview_unavailable", "warning", "视频存在，但不在可预览目录中。")
    else:
        add("video_ready", "ok", "剪辑后视频可预览。")

    if not str(task.target_poi_name or task.target_poi_id or "").strip():
        add("missing_poi", "error", "未绑定 POI 地标，可能导致地址挂载失败。")
    else:
        add("poi_ready", "ok", "POI 地标已绑定。")

    return LocalTaskPublishCheckResponse(
        task_id=task.id,
        ready=not errors,
        errors=errors,
        warnings=warnings,
        checks=checks,
        preview_url=preview_url,
        task=task,
    )


def _task_video_path(task: LocalTask) -> Path | None:
    raw_path = str(task.obfuscated_video_path or task.original_video_path or "").strip()
    if not raw_path:
        return None
    return Path(raw_path).expanduser().resolve()


def _build_task_preview_url(video_path: Path | None) -> str | None:
    if video_path is None or not video_path.exists() or not _is_public_preview_video(video_path):
        return None
    return f"/api/v1/video/files/{video_path.name}"


def _is_public_preview_video(video_path: Path) -> bool:
    try:
        resolved = video_path.resolve()
    except OSError:
        return False
    for directory in _public_video_dirs():
        try:
            resolved.relative_to(directory)
            return True
        except ValueError:
            continue
    return False


def _public_video_dirs() -> list[Path]:
    output_dir = Path(settings.video_output_dir).expanduser().resolve()
    return [output_dir, output_dir.parent / "uploads"]
