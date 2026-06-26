from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.schemas.video import VideoSmartCutResponse, VideoSmartCutSegment
from app.services.video_engine import VideoObfuscationError, VideoObfuscator


@dataclass(slots=True)
class SilenceWindow:
    start_sec: float
    end_sec: float


class SmartVideoEditor:
    """Build local rough-cut previews from FFmpeg silence analysis."""

    _SILENCE_START_RE = re.compile(r"silence_start:\s*(?P<start>\d+(?:\.\d+)?)")
    _SILENCE_END_RE = re.compile(r"silence_end:\s*(?P<end>\d+(?:\.\d+)?)")

    def __init__(self, obfuscator: VideoObfuscator) -> None:
        self.obfuscator = obfuscator

    def preview_cut_plan(
        self,
        input_path: str,
        *,
        silence_threshold_db: int = -35,
        min_silence_seconds: float = 0.45,
        pad_seconds: float = 0.12,
        target_aspect: str = "portrait_fit",
        subtitle_style: str = "clean",
        voice_mode: str = "original",
        music_paths: list[str] | None = None,
    ) -> VideoSmartCutResponse:
        input_file = Path(input_path).expanduser().resolve()
        if not input_file.exists():
            raise FileNotFoundError(f"输入视频不存在：{input_file}")

        meta = self.obfuscator._probe_video_meta(input_file)
        warnings: list[str] = []
        if not meta.duration_seconds:
            warnings.append("无法读取视频时长，已返回保守整段保留方案。")

        silence_windows = self._detect_silence_windows(
            input_file,
            silence_threshold_db=silence_threshold_db,
            min_silence_seconds=min_silence_seconds,
            warnings=warnings,
        )
        segments = self._build_keep_segments(
            duration_seconds=meta.duration_seconds,
            silence_windows=silence_windows,
            pad_seconds=pad_seconds,
        )
        estimated_output = round(sum(segment.end_sec - segment.start_sec for segment in segments if segment.keep), 2) if segments else None

        if voice_mode == "voice_clone_sidecar":
            warnings.append("音色克隆当前只走 sidecar/provider 预览，不内置到正式客户端主包。")
        if not meta.has_audio:
            warnings.append("源视频未检测到音频，静音粗剪无法判断口播段落。")

        return VideoSmartCutResponse(
            input_path=str(input_file),
            duration_seconds=meta.duration_seconds,
            source_width=meta.width,
            source_height=meta.height,
            estimated_output_seconds=estimated_output,
            segments=segments,
            aspect_recommendation=target_aspect if target_aspect in {"keep_original", "portrait_fit", "portrait_crop"} else "portrait_fit",
            subtitle_recommendation=subtitle_style if subtitle_style in {"clean", "bold", "trust"} else "clean",
            voice_mode=voice_mode if voice_mode in {"original", "tts_preview", "voice_clone_sidecar"} else "original",
            music_candidates=[str(Path(path).expanduser()) for path in music_paths or [] if str(path or "").strip()],
            warnings=warnings,
        )

    def _detect_silence_windows(
        self,
        input_file: Path,
        *,
        silence_threshold_db: int,
        min_silence_seconds: float,
        warnings: list[str],
    ) -> list[SilenceWindow]:
        command = [
            self.obfuscator.ffmpeg_binary,
            "-hide_banner",
            "-i",
            str(input_file),
            "-af",
            f"silencedetect=noise={silence_threshold_db}dB:d={min_silence_seconds:.2f}",
            "-f",
            "null",
            "-",
        ]
        try:
            completed = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            raise VideoObfuscationError(self.obfuscator._build_missing_ffmpeg_message()) from exc

        stderr = completed.stderr or ""
        if completed.returncode != 0 and "silence_" not in stderr:
            warnings.append("FFmpeg 静音检测失败，已退回整段保留。")
            return []

        windows: list[SilenceWindow] = []
        current_start: float | None = None
        for line in stderr.splitlines():
            start_match = self._SILENCE_START_RE.search(line)
            if start_match:
                current_start = float(start_match.group("start"))
                continue
            end_match = self._SILENCE_END_RE.search(line)
            if end_match and current_start is not None:
                end_sec = float(end_match.group("end"))
                if end_sec > current_start:
                    windows.append(SilenceWindow(start_sec=current_start, end_sec=end_sec))
                current_start = None
        return windows

    def _build_keep_segments(
        self,
        *,
        duration_seconds: float | None,
        silence_windows: list[SilenceWindow],
        pad_seconds: float,
    ) -> list[VideoSmartCutSegment]:
        if not duration_seconds or duration_seconds <= 0:
            return [VideoSmartCutSegment(start_sec=0.0, end_sec=0.0, keep=True, reason="fallback_unknown_duration")]
        if not silence_windows:
            return [VideoSmartCutSegment(start_sec=0.0, end_sec=round(duration_seconds, 2), keep=True, reason="full_video")]

        segments: list[VideoSmartCutSegment] = []
        cursor = 0.0
        for silence in silence_windows:
            keep_start = cursor
            keep_end = max(cursor, silence.start_sec + pad_seconds)
            if keep_end - keep_start >= 0.35:
                segments.append(
                    VideoSmartCutSegment(
                        start_sec=round(keep_start, 2),
                        end_sec=round(min(keep_end, duration_seconds), 2),
                        keep=True,
                        reason="speech_between_silence",
                    )
                )
            cursor = max(cursor, silence.end_sec - pad_seconds)

        if duration_seconds - cursor >= 0.35:
            segments.append(
                VideoSmartCutSegment(
                    start_sec=round(max(cursor, 0.0), 2),
                    end_sec=round(duration_seconds, 2),
                    keep=True,
                    reason="tail_speech",
                )
            )
        return segments or [VideoSmartCutSegment(start_sec=0.0, end_sec=round(duration_seconds, 2), keep=True, reason="fallback_full_video")]
