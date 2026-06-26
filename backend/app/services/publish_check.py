from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.models import LocalTask
from app.schemas.local_task import LocalTaskPublishCheckItem, LocalTaskPublishCheckResponse
from app.services.copy_quality import evaluate_copy_quality


settings = get_settings()


def build_publish_check(task: LocalTask) -> LocalTaskPublishCheckResponse:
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
    elif task.account is not None and task.account.effective_auth_status != "connected":
        add(
            "account_not_connected",
            "error",
            f"账号当前状态为 {task.account.effective_auth_status}，请先体检或重新授权。",
        )
    else:
        add("account_ready", "ok", "已绑定发布账号。")

    copy_quality = evaluate_copy_quality(task.fission_text)
    if "missing_copy" in copy_quality.error_codes:
        add("missing_copy", "error", "发布文案为空，请先编辑文案。")
    elif "copy_too_short" in copy_quality.error_codes:
        add("copy_too_short", "error", "发布文案过短，请补充本地装修问题、预算或案例信息。")
    else:
        add("copy_ready", "ok", "发布文案已填写。")
        for code, message in zip(copy_quality.warning_codes, copy_quality.messages, strict=False):
            add(code, "warning", message)

    video_path = task_video_path(task)
    preview_url = build_task_preview_url(video_path)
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


def task_video_path(task: LocalTask) -> Path | None:
    raw_path = str(task.obfuscated_video_path or "").strip()
    if not raw_path:
        return None
    return Path(raw_path).expanduser().resolve()


def build_task_preview_url(video_path: Path | None) -> str | None:
    if video_path is None or not video_path.exists() or not is_public_preview_video(video_path):
        return None
    return f"/api/v1/video/files/{video_path.name}"


def is_public_preview_video(video_path: Path) -> bool:
    try:
        resolved = video_path.resolve()
    except OSError:
        return False
    for directory in public_video_dirs():
        try:
            resolved.relative_to(directory)
            return True
        except ValueError:
            continue
    return False


def public_video_dirs() -> list[Path]:
    output_dir = Path(settings.video_output_dir).expanduser().resolve()
    return [output_dir, output_dir.parent / "uploads"]
