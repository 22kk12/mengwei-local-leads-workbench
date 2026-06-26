from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import FileResponse

from app.core.config import get_settings
from app.schemas.video import (
    VideoObfuscateItem,
    VideoObfuscateRequest,
    VideoObfuscateResponse,
    VideoSmartCutRequest,
    VideoSmartCutResponse,
)
from app.services import (
    HyperFramesRenderer,
    HyperFramesRendererError,
    VideoObfuscationError,
    VideoObfuscator,
    VoiceRenderService,
)
from app.services.smart_video_editor import SmartVideoEditor


router = APIRouter(prefix="/video", tags=["video"])
settings = get_settings()
video_obfuscator = VideoObfuscator(ffmpeg_binary=settings.ffmpeg_binary)
smart_video_editor = SmartVideoEditor(video_obfuscator)
hyperframes_renderer = HyperFramesRenderer(
    node_binary=settings.node_binary,
    worker_dir=settings.hyperframes_worker_dir,
    logs_dir=settings.logs_dir,
)
voice_render_service = VoiceRenderService(
    output_dir=settings.voice_output_dir,
    sidecar_binary=settings.voice_clone_sidecar_binary,
    timeout_seconds=settings.voice_clone_sidecar_timeout_seconds,
)


@router.post("/obfuscate", response_model=VideoObfuscateResponse)
async def obfuscate_video(payload: VideoObfuscateRequest) -> VideoObfuscateResponse:
    """Create one or many low-visibility fingerprinted video variants."""

    if payload.render_plans:
        return await _obfuscate_by_render_plans(payload)

    input_files = _resolve_input_files(payload.video_paths)
    total_variants = max(payload.total_variants, len(input_files))

    try:
        if len(input_files) == 1 and total_variants == 1:
            output_file = (
                Path(payload.output_path).expanduser().resolve()
                if payload.output_path
                else _build_default_output_path(input_files[0])
            )
            voice_result = await _render_voice_track_for_payload(
                payload,
                subtitle_text=payload.voice_text or payload.subtitle_text,
                reference_audio_path=payload.voice_reference_audio_path,
            )
            output_path = await video_obfuscator.process_video(
                str(input_files[0]),
                str(output_file),
                **_video_processing_kwargs(
                    payload,
                    subtitle_text=payload.subtitle_text,
                    timeline_script=payload.timeline_script,
                    voice_audio_path=voice_result.audio_path,
                ),
            )
            item = (await _build_result_item(str(input_files[0]), output_path)).model_copy(
                update=_voice_result_update(voice_result)
            )
            return VideoObfuscateResponse(
                input_path=item.input_path,
                output_path=item.output_path,
                obfuscated_video_md5=item.obfuscated_video_md5,
                items=[item],
                output_paths=[item.output_path],
                count=1,
            )

        voice_result = await _render_voice_track_for_payload(
            payload,
            subtitle_text=payload.voice_text or payload.subtitle_text,
            reference_audio_path=payload.voice_reference_audio_path,
        )
        output_paths = await video_obfuscator.process_batch(
            [str(item) for item in input_files],
            total_variants=total_variants,
            output_dir=settings.video_output_dir,
            **_video_processing_kwargs(
                payload,
                subtitle_text=payload.subtitle_text,
                timeline_script=payload.timeline_script,
                voice_audio_path=voice_result.audio_path,
            ),
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except VideoObfuscationError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    batch_items = await _build_batch_items(input_files=input_files, output_paths=output_paths)
    items = [item.model_copy(update=_voice_result_update(voice_result)) for item in batch_items]
    first_item = items[0]
    return VideoObfuscateResponse(
        input_path=first_item.input_path,
        output_path=first_item.output_path,
        obfuscated_video_md5=first_item.obfuscated_video_md5,
        items=items,
        output_paths=[item.output_path for item in items],
        count=len(items),
    )


@router.post("/smart-cut/preview", response_model=VideoSmartCutResponse)
async def preview_smart_cut(payload: VideoSmartCutRequest) -> VideoSmartCutResponse:
    """Return a local rough-cut preview plan before rendering."""

    try:
        return await asyncio.to_thread(
            smart_video_editor.preview_cut_plan,
            payload.input_path,
            silence_threshold_db=payload.silence_threshold_db,
            min_silence_seconds=payload.min_silence_seconds,
            pad_seconds=payload.pad_seconds,
            target_aspect=payload.target_aspect,
            subtitle_style=payload.subtitle_style,
            voice_mode=payload.voice_mode,
            music_paths=payload.music_paths,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except VideoObfuscationError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


async def _obfuscate_by_render_plans(payload: VideoObfuscateRequest) -> VideoObfuscateResponse:
    items: list[VideoObfuscateItem] = []
    use_hyperframes = payload.renderer_mode == "hyperframes" and hyperframes_renderer.is_ready()
    if payload.renderer_mode == "hyperframes" and not use_hyperframes:
        logger_message = (
            "HyperFrames 模式已选择，但本地 worker 未准备完成，当前自动回退到 FFmpeg 标准渲染。"
        )
        video_obfuscator.logger.warning(logger_message)
    for index, plan in enumerate(payload.render_plans, start=1):
        input_file = Path(plan.input_path).expanduser().resolve()
        if not input_file.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"输入视频不存在：{input_file}",
            )
        output_file = _build_render_plan_output_path(input_file, index=index)
        voice_result = await _render_voice_track_for_payload(
            payload,
            subtitle_text=plan.voice_text or payload.voice_text or plan.subtitle_text or payload.subtitle_text,
            reference_audio_path=plan.voice_reference_audio_path or payload.voice_reference_audio_path,
        )
        try:
            if use_hyperframes:
                result = await hyperframes_renderer.render_video(
                    input_path=str(input_file),
                    output_path=str(output_file),
                    render_plan=plan,
                    normalize_portrait=payload.normalize_portrait,
                    trim_head_max_seconds=payload.trim_head_max_seconds,
                    trim_tail_max_seconds=payload.trim_tail_max_seconds,
                    burn_subtitles=payload.burn_subtitles,
                )
                output_path = result.output_path
            else:
                processing_kwargs = _video_processing_kwargs(
                    payload,
                    subtitle_text=plan.subtitle_text or payload.subtitle_text,
                    intro_text=plan.intro_text or payload.intro_text,
                    timeline_script=plan.timeline_script or payload.timeline_script,
                )
                if voice_result.audio_path:
                    processing_kwargs["narration_audio_path"] = voice_result.audio_path
                smart_cut_segments = plan.smart_cut_segments or payload.smart_cut_segments
                if smart_cut_segments:
                    processing_kwargs["smart_cut_segments"] = smart_cut_segments
                output_path = await video_obfuscator.process_video(
                    str(input_file),
                    str(output_file),
                    **processing_kwargs,
                )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except HyperFramesRendererError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
        except VideoObfuscationError as exc:
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
        item = await _build_result_item(str(input_file), output_path)
        items.append(
            item.model_copy(update={"script_variant_id": plan.script_variant_id, **_voice_result_update(voice_result)})
        )

    first_item = items[0]
    return VideoObfuscateResponse(
        input_path=first_item.input_path,
        output_path=first_item.output_path,
        obfuscated_video_md5=first_item.obfuscated_video_md5,
        items=items,
        output_paths=[item.output_path for item in items],
        count=len(items),
    )


@router.post("/upload-local")
async def upload_local_video(
    request: Request,
    x_file_name: str | None = Header(default=None),
) -> dict[str, str]:
    """Store a locally selected video in the backend temp directory."""

    raw_name = unquote(x_file_name or "").strip()
    original_name = Path(raw_name).name or "video.mp4"
    if not original_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请选择要上传的原视频。")

    content = await request.body()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="上传的视频内容为空。")

    upload_dir = Path(settings.video_output_dir).expanduser().resolve().parent / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    target_file = upload_dir / _build_upload_filename(original_name)
    await asyncio.to_thread(target_file.write_bytes, content)

    return {
        "original_filename": original_name,
        "stored_path": str(target_file),
    }


@router.post("/music/upload-local")
async def upload_local_music(
    request: Request,
    x_file_name: str | None = Header(default=None),
) -> dict[str, str]:
    """Store a locally selected music file in the backend media library."""

    raw_name = unquote(x_file_name or "").strip()
    original_name = Path(raw_name).name or "music.mp3"
    if not original_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请选择要导入的本地音乐。")

    suffix = Path(original_name).suffix.lower()
    if suffix not in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="音乐格式暂只支持 mp3、wav、m4a、aac、flac、ogg。")

    content = await request.body()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="导入的音乐内容为空。")

    music_dir = Path(settings.video_output_dir).expanduser().resolve().parent / "music_library"
    music_dir.mkdir(parents=True, exist_ok=True)
    target_file = music_dir / _build_upload_filename(original_name)
    await asyncio.to_thread(target_file.write_bytes, content)

    return {
        "original_filename": original_name,
        "stored_path": str(target_file),
    }


@router.get("/files/{filename}")
async def serve_video_file(filename: str) -> FileResponse:
    """Serve generated local videos through a stable API URL for desktop preview."""

    safe_name = Path(filename).name
    if safe_name != filename or not safe_name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid video file name")

    for directory in _public_video_dirs():
        candidate = (directory / safe_name).resolve()
        if candidate.exists() and candidate.is_file():
            return FileResponse(candidate, media_type="video/mp4", filename=safe_name)

    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Video file not found")


def _resolve_input_files(video_paths: list[str]) -> list[Path]:
    input_files: list[Path] = []
    seen_paths: set[str] = set()
    for raw_path in video_paths:
        input_file = Path(raw_path).expanduser().resolve()
        normalized = str(input_file)
        if normalized in seen_paths:
            continue
        if not input_file.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"输入视频不存在：{input_file}",
            )
        seen_paths.add(normalized)
        input_files.append(input_file)
    if not input_files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请至少提供一个待处理视频。")
    return input_files


async def _build_batch_items(*, input_files: list[Path], output_paths: list[str]) -> list[VideoObfuscateItem]:
    items: list[VideoObfuscateItem] = []
    source_count = len(input_files)
    for index, output_path in enumerate(output_paths):
        input_file = input_files[index % source_count]
        items.append(await _build_result_item(str(input_file), output_path))
    return items


async def _build_result_item(input_path: str, output_path: str) -> VideoObfuscateItem:
    output_file = Path(output_path).expanduser().resolve()
    obfuscated_md5 = await asyncio.to_thread(compute_file_md5, output_file)
    file_stat = output_file.stat()
    return VideoObfuscateItem(
        input_path=str(Path(input_path).expanduser().resolve()),
        output_path=str(output_file),
        obfuscated_video_md5=obfuscated_md5,
        file_name=output_file.name,
        file_size=file_stat.st_size,
        preview_url=_build_preview_url(output_file),
    )


def _build_default_output_path(input_file: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    output_dir = Path(settings.video_output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"{input_file.stem}_obfuscated_{timestamp}{input_file.suffix}"


def _build_render_plan_output_path(input_file: Path, *, index: int) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    output_dir = Path(settings.video_output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir / f"{input_file.stem}_{timestamp}_plan_{index:04d}{input_file.suffix}"


def _build_upload_filename(original_name: str) -> str:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    name = Path(original_name).name
    stem = Path(name).stem or "video"
    suffix = Path(name).suffix or ".mp4"
    return f"{stem}_{timestamp}{suffix}"


def _public_video_dirs() -> list[Path]:
    output_dir = Path(settings.video_output_dir).expanduser().resolve()
    upload_dir = output_dir.parent / "uploads"
    return [output_dir, upload_dir]


def _build_preview_url(output_file: Path) -> str | None:
    output_file = output_file.resolve()
    for directory in _public_video_dirs():
        if (directory / output_file.name).resolve() == output_file:
            return f"/api/v1/video/files/{output_file.name}"
    return None


def _video_processing_kwargs(
    payload: VideoObfuscateRequest,
    *,
    subtitle_text: str | None = None,
    intro_text: str | None = None,
    timeline_script: object | None = None,
    voice_audio_path: str | None = None,
) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "burn_subtitles": payload.burn_subtitles,
        "subtitle_text": subtitle_text,
        "auto_edit_enabled": payload.auto_edit_enabled,
        "normalize_portrait": payload.normalize_portrait,
        "edit_style": payload.edit_style,
        "trim_head_max_seconds": payload.trim_head_max_seconds,
        "trim_tail_max_seconds": payload.trim_tail_max_seconds,
        "intro_text": intro_text if intro_text is not None else payload.intro_text,
        "timeline_script": timeline_script,
    }
    if payload.target_duration_seconds is not None:
        kwargs["target_duration_seconds"] = payload.target_duration_seconds
    if payload.mirror_enabled:
        kwargs["mirror_enabled"] = True
    if payload.random_scale_enabled:
        kwargs["random_scale_enabled"] = True
    if payload.subtitle_style != "clean":
        kwargs["subtitle_style"] = payload.subtitle_style
    if payload.music_paths:
        kwargs["music_paths"] = payload.music_paths
        kwargs["music_selection_mode"] = payload.music_selection_mode
    if payload.music_paths and payload.music_volume != 0.18:
        kwargs["music_volume"] = payload.music_volume
    if payload.music_paths and payload.original_audio_volume != 1.0:
        kwargs["original_audio_volume"] = payload.original_audio_volume
    if voice_audio_path:
        kwargs["narration_audio_path"] = voice_audio_path
        kwargs["narration_volume"] = 1.0
    if payload.smart_cut_segments:
        kwargs["smart_cut_segments"] = payload.smart_cut_segments
    return kwargs


async def _render_voice_track_for_payload(
    payload: VideoObfuscateRequest,
    *,
    subtitle_text: str | None,
    reference_audio_path: str | None,
):
    return await asyncio.to_thread(
        voice_render_service.render_voice_track,
        mode=payload.voice_mode,
        text=subtitle_text,
        reference_audio_path=reference_audio_path,
        provider=payload.voice_clone_provider,
    )


def _voice_result_update(voice_result) -> dict[str, object]:
    return {
        "voice_mode": voice_result.mode,
        "voice_audio_path": voice_result.audio_path,
        "voice_applied": voice_result.applied,
        "warnings": voice_result.warning_list(),
    }


def compute_file_md5(file_path: Path) -> str:
    digest = hashlib.md5()
    with file_path.open("rb") as file_stream:
        for chunk in iter(lambda: file_stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
