from __future__ import annotations

import asyncio
import json
import logging
import random
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.schemas.fission import DirectorTimelineItem
from app.schemas.video import VideoSmartCutSegment


VideoEditStyle = str


logger = logging.getLogger(__name__)


class VideoObfuscationError(RuntimeError):
    """Raised when FFmpeg cannot finish the video fingerprint rewrite."""


@dataclass(slots=True)
class VideoProbeMeta:
    duration_seconds: float | None
    width: int | None
    height: int | None
    has_audio: bool = False


@dataclass(slots=True)
class AutoEditPlan:
    trim_start_seconds: float = 0.0
    output_duration_seconds: float | None = None
    normalize_portrait: bool = True
    edit_style: VideoEditStyle = "portrait_fit"
    intro_text: str | None = None
    source_width: int | None = None
    source_height: int | None = None
    mirror_enabled: bool = False
    random_scale_factor: float | None = None
    subtitle_style: str = "clean"


@dataclass(slots=True)
class TimelineSegment:
    start_sec: float
    end_sec: float
    action: str


class VideoObfuscator:
    """Run FFmpeg-based fingerprint rewrite and light local post-production."""

    def __init__(
        self,
        ffmpeg_binary: str = "ffmpeg",
        *,
        logger_: logging.Logger | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.ffmpeg_binary = ffmpeg_binary
        self.logger = logger_ or logger
        self._rng = rng or random.Random()
        self.ffprobe_binary = self._derive_ffprobe_binary(ffmpeg_binary)

    async def process_video(
        self,
        input_path: str,
        output_path: str,
        *,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: VideoEditStyle | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        target_duration_seconds: float | None = None,
        mirror_enabled: bool = False,
        random_scale_enabled: bool = False,
        subtitle_style: str = "clean",
        intro_text: str | None = None,
        timeline_script: list[DirectorTimelineItem | dict[str, object]] | None = None,
        music_paths: list[str] | None = None,
        music_selection_mode: str = "random",
        music_volume: float = 0.18,
        original_audio_volume: float = 1.0,
        narration_audio_path: str | None = None,
        narration_volume: float = 1.0,
        smart_cut_segments: list[VideoSmartCutSegment | dict[str, object]] | None = None,
    ) -> str:
        """Rewrite a video's fingerprint without blocking the FastAPI event loop."""

        input_file = Path(input_path).expanduser().resolve()
        output_file = Path(output_path).expanduser().resolve()

        if not input_file.exists():
            raise FileNotFoundError(f"输入视频不存在：{input_file}")
        if input_file == output_file:
            raise ValueError("输入视频和输出视频路径不能相同。")

        output_file.parent.mkdir(parents=True, exist_ok=True)

        normalized_timeline_script = self._coerce_timeline_script(timeline_script)
        normalized_smart_cut_segments = self._coerce_smart_cut_segments(smart_cut_segments)

        probe_meta: VideoProbeMeta | None = None
        music_file = self._resolve_music_file(music_paths, selection_mode=music_selection_mode)
        narration_file = self._resolve_optional_audio_file(narration_audio_path)
        if auto_edit_enabled or burn_subtitles or normalized_timeline_script or music_file or narration_file:
            probe_meta = await asyncio.to_thread(self._probe_video_meta, input_file)

        auto_edit_plan: AutoEditPlan | None = None
        if auto_edit_enabled:
            auto_edit_plan = self._build_auto_edit_plan(
                probe_meta,
                normalize_portrait=normalize_portrait,
                edit_style=edit_style,
                trim_head_max_seconds=trim_head_max_seconds,
                trim_tail_max_seconds=trim_tail_max_seconds,
                target_duration_seconds=target_duration_seconds,
                mirror_enabled=mirror_enabled,
                random_scale_enabled=random_scale_enabled,
                subtitle_style=subtitle_style,
                intro_text=intro_text,
            )

        duration_seconds = self._resolve_effective_duration_seconds(probe_meta, auto_edit_plan)
        command = self.build_command(
            input_file=input_file,
            output_file=output_file,
            burn_subtitles=burn_subtitles,
            subtitle_text=subtitle_text,
            duration_seconds=duration_seconds,
            auto_edit_plan=auto_edit_plan,
            timeline_script=normalized_timeline_script,
            music_file=music_file,
            music_volume=music_volume,
            original_audio_volume=original_audio_volume,
            narration_file=narration_file,
            narration_volume=narration_volume,
            source_has_audio=bool(probe_meta and probe_meta.has_audio),
            smart_cut_segments=normalized_smart_cut_segments,
        )

        self.logger.info("开始重写视频指纹：%s -> %s", input_file, output_file)
        await asyncio.to_thread(self._run_ffmpeg, command, output_file)
        self.logger.info("视频指纹重写完成：%s", output_file)
        return str(output_file)

    async def process_batch(
        self,
        input_paths: list[str],
        *,
        total_variants: int,
        output_dir: str,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        auto_edit_enabled: bool = False,
        normalize_portrait: bool = True,
        edit_style: VideoEditStyle | None = None,
        trim_head_max_seconds: float = 0.8,
        trim_tail_max_seconds: float = 0.8,
        target_duration_seconds: float | None = None,
        mirror_enabled: bool = False,
        random_scale_enabled: bool = False,
        subtitle_style: str = "clean",
        intro_text: str | None = None,
        timeline_script: list[DirectorTimelineItem | dict[str, object]] | None = None,
        music_paths: list[str] | None = None,
        music_selection_mode: str = "random",
        music_volume: float = 0.18,
        original_audio_volume: float = 1.0,
        narration_audio_path: str | None = None,
        narration_volume: float = 1.0,
        smart_cut_segments: list[VideoSmartCutSegment | dict[str, object]] | None = None,
    ) -> list[str]:
        """Generate many obfuscated variants from multiple source videos."""

        if not input_paths:
            raise ValueError("请至少提供一个待处理视频")

        output_root = Path(output_dir).expanduser().resolve()
        output_root.mkdir(parents=True, exist_ok=True)

        unique_inputs: list[Path] = []
        seen_inputs: set[str] = set()
        for raw_path in input_paths:
            input_file = Path(raw_path).expanduser().resolve()
            normalized = str(input_file)
            if normalized in seen_inputs:
                continue
            if not input_file.exists():
                raise FileNotFoundError(f"输入视频不存在：{input_file}")
            seen_inputs.add(normalized)
            unique_inputs.append(input_file)

        base_count, remainder = divmod(total_variants, len(unique_inputs))
        output_paths: list[str] = []

        for index, input_file in enumerate(unique_inputs):
            variant_count = base_count + (1 if index < remainder else 0)
            for variant_index in range(variant_count):
                output_file = self._build_variant_output_path(
                    input_file=input_file,
                    output_dir=output_root,
                    variant_index=variant_index + 1,
                )
                output_paths.append(
                    await self.process_video(
                        str(input_file),
                        str(output_file),
                        burn_subtitles=burn_subtitles,
                        subtitle_text=subtitle_text,
                        auto_edit_enabled=auto_edit_enabled,
                        normalize_portrait=normalize_portrait,
                        edit_style=edit_style,
                        trim_head_max_seconds=trim_head_max_seconds,
                        trim_tail_max_seconds=trim_tail_max_seconds,
                        target_duration_seconds=target_duration_seconds,
                        mirror_enabled=mirror_enabled,
                        random_scale_enabled=random_scale_enabled,
                        subtitle_style=subtitle_style,
                        intro_text=intro_text,
                        timeline_script=timeline_script,
                        music_paths=music_paths,
                        music_selection_mode=music_selection_mode,
                        music_volume=music_volume,
                        original_audio_volume=original_audio_volume,
                        narration_audio_path=narration_audio_path,
                        narration_volume=narration_volume,
                        smart_cut_segments=smart_cut_segments,
                    )
                )

        return output_paths

    def build_command(
        self,
        *,
        input_file: Path,
        output_file: Path,
        burn_subtitles: bool = False,
        subtitle_text: str | None = None,
        duration_seconds: float | None = None,
        auto_edit_plan: AutoEditPlan | None = None,
        timeline_script: list[DirectorTimelineItem] | None = None,
        music_file: Path | None = None,
        music_volume: float = 0.18,
        original_audio_volume: float = 1.0,
        narration_file: Path | None = None,
        narration_volume: float = 1.0,
        source_has_audio: bool = True,
        smart_cut_segments: list[VideoSmartCutSegment] | None = None,
    ) -> list[str]:
        """Build the FFmpeg command for low-visibility fingerprint mutation."""

        brightness = self._rng.uniform(-0.008, 0.008)
        contrast = self._rng.uniform(0.992, 1.008)
        output_fps = self._pick_output_fps()
        timeline_items = self._coerce_timeline_script(timeline_script)
        smart_cut_items = self._coerce_smart_cut_segments(smart_cut_segments)
        if smart_cut_items and timeline_items:
            timeline_items = self._remap_timeline_for_smart_cut(timeline_items, smart_cut_items)

        filter_parts: list[str] = []
        if auto_edit_plan:
            filter_parts.extend(self._build_auto_edit_filters(auto_edit_plan, include_intro_text=not timeline_items))
        if timeline_items:
            should_normalize_timeline = True if auto_edit_plan is None else auto_edit_plan.normalize_portrait
            filter_parts.extend(
                self._build_timeline_motion_filters(
                    timeline_items,
                    already_normalized=bool(auto_edit_plan and auto_edit_plan.normalize_portrait),
                    normalize_portrait=should_normalize_timeline,
                    edit_style=auto_edit_plan.edit_style if auto_edit_plan else "portrait_fit",
                )
            )
        filter_parts.append(f"eq=brightness={brightness:.4f}:contrast={contrast:.4f}")
        filter_parts.append("noise=alls=3:allf=t+u")
        if timeline_items:
            timeline_filter = self._build_timeline_filters(timeline_items)
            if timeline_filter:
                filter_parts.append(timeline_filter)
        elif burn_subtitles and subtitle_text:
            subtitle_filter = self._build_subtitle_filter(
                subtitle_text,
                duration_seconds=duration_seconds,
                subtitle_style=auto_edit_plan.subtitle_style if auto_edit_plan else "clean",
            )
            if subtitle_filter:
                filter_parts.append(subtitle_filter)
        video_filter = ",".join(filter_parts)

        self.logger.debug(
            "视频指纹参数 brightness=%s contrast=%s trim_start=%s output_duration=%s",
            f"{brightness:.4f}",
            f"{contrast:.4f}",
            f"{auto_edit_plan.trim_start_seconds:.2f}" if auto_edit_plan else "0.00",
            f"{auto_edit_plan.output_duration_seconds:.2f}" if auto_edit_plan and auto_edit_plan.output_duration_seconds else "full",
        )

        command = [self.ffmpeg_binary, "-y"]
        if auto_edit_plan and auto_edit_plan.trim_start_seconds > 0:
            command.extend(["-ss", f"{auto_edit_plan.trim_start_seconds:.2f}"])
        command.extend(["-i", str(input_file)])
        narration_input_index: int | None = None
        if narration_file:
            narration_input_index = 1
            command.extend(["-i", str(narration_file)])
        music_input_index: int | None = None
        if music_file:
            music_input_index = 2 if narration_file else 1
            command.extend(["-stream_loop", "-1", "-i", str(music_file)])
        if auto_edit_plan and auto_edit_plan.output_duration_seconds:
            command.extend(["-t", f"{auto_edit_plan.output_duration_seconds:.2f}"])
        if smart_cut_items or music_file or narration_file:
            command.extend(
                self._build_filter_complex_args(
                    smart_cut_items,
                    video_filter=video_filter,
                    music_file=music_file,
                    music_input_index=music_input_index,
                    music_volume=music_volume,
                    original_audio_volume=original_audio_volume,
                    narration_file=narration_file,
                    narration_input_index=narration_input_index,
                    narration_volume=narration_volume,
                    source_has_audio=source_has_audio,
                )
            )
        command.extend(["-map_metadata", "-1"])
        if not smart_cut_items and not music_file and not narration_file:
            command.extend(["-vf", video_filter])
        command.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-r",
                f"{output_fps:.2f}",
            ]
        )
        if smart_cut_items or music_file or narration_file:
            command.extend(["-c:a", "aac", "-b:a", "192k"])
        elif auto_edit_plan:
            command.extend(["-c:a", "aac", "-b:a", "192k"])
        else:
            command.extend(["-c:a", "copy"])
        command.extend(["-movflags", "+faststart", str(output_file)])
        return command

    def _build_filter_complex_args(
        self,
        smart_cut_segments: list[VideoSmartCutSegment],
        *,
        video_filter: str,
        music_file: Path | None,
        music_input_index: int | None,
        music_volume: float,
        original_audio_volume: float,
        narration_file: Path | None,
        narration_input_index: int | None,
        narration_volume: float,
        source_has_audio: bool,
    ) -> list[str]:
        filter_parts: list[str] = []
        video_label = "vout"
        source_audio_label = "0:a"
        if smart_cut_segments:
            video_select_expr = "+".join(
                self._build_filter_complex_between_expression(segment.start_sec, segment.end_sec)
                for segment in smart_cut_segments
            )
            filter_parts.append(f"[0:v]select='{video_select_expr}',setpts=N/FRAME_RATE/TB[vcut]")
            filter_parts.append(f"[vcut]{video_filter}[vout]")
            if source_has_audio:
                audio_select_expr = "+".join(
                    self._build_filter_complex_between_expression(segment.start_sec, segment.end_sec)
                    for segment in smart_cut_segments
                )
                filter_parts.append(f"[0:a]aselect='{audio_select_expr}',asetpts=N/SR/TB[acut]")
                source_audio_label = "acut"
        else:
            filter_parts.append(f"[0:v]{video_filter}[vout]")

        audio_label = self._append_audio_mix_filters(
            filter_parts,
            source_audio_label=source_audio_label,
            source_has_audio=source_has_audio,
            music_file=music_file,
            music_input_index=music_input_index,
            music_volume=music_volume,
            original_audio_volume=original_audio_volume,
            narration_file=narration_file,
            narration_input_index=narration_input_index,
            narration_volume=narration_volume,
        )

        args = ["-filter_complex", ";".join(filter_parts), "-map", f"[{video_label}]"]
        if audio_label:
            args.extend(["-map", f"[{audio_label}]"])
        return args

    def _build_filter_complex_between_expression(self, start: float, end: float) -> str:
        return f"between(t\\,{start:.2f}\\,{end:.2f})"

    def _build_music_mix_filter(
        self,
        music_volume: float,
        original_audio_volume: float,
        *,
        source_audio_label: str = "0:a",
        source_has_audio: bool,
    ) -> str:
        safe_music_volume = min(max(float(music_volume), 0.0), 1.0)
        safe_original_volume = min(max(float(original_audio_volume), 0.0), 1.0)
        if source_has_audio:
            return (
                f"[{source_audio_label}]volume={safe_original_volume:.2f}[voice];"
                f"[1:a]volume={safe_music_volume:.2f}[music];"
                "[voice][music]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
        return f"[1:a]volume={safe_music_volume:.2f}[aout]"

    def _append_audio_mix_filters(
        self,
        filter_parts: list[str],
        *,
        source_audio_label: str,
        source_has_audio: bool,
        music_file: Path | None,
        music_input_index: int | None,
        music_volume: float,
        original_audio_volume: float,
        narration_file: Path | None,
        narration_input_index: int | None,
        narration_volume: float,
    ) -> str | None:
        audio_labels: list[str] = []
        safe_original_volume = min(max(float(original_audio_volume), 0.0), 1.0)
        safe_music_volume = min(max(float(music_volume), 0.0), 1.0)
        safe_narration_volume = min(max(float(narration_volume), 0.0), 1.0)
        if source_has_audio:
            filter_parts.append(f"[{source_audio_label}]volume={safe_original_volume:.2f}[voice]")
            audio_labels.append("voice")
        if narration_file and narration_input_index is not None:
            filter_parts.append(f"[{narration_input_index}:a]volume={safe_narration_volume:.2f}[narration]")
            audio_labels.append("narration")
        if music_file and music_input_index is not None:
            filter_parts.append(f"[{music_input_index}:a]volume={safe_music_volume:.2f}[music]")
            audio_labels.append("music")
        if not audio_labels:
            return None
        if len(audio_labels) == 1:
            return audio_labels[0]
        inputs = "".join(f"[{label}]" for label in audio_labels)
        filter_parts.append(f"{inputs}amix=inputs={len(audio_labels)}:duration=first:dropout_transition=2[aout]")
        return "aout"

    def _build_auto_edit_plan(
        self,
        probe_meta: VideoProbeMeta | None,
        *,
        normalize_portrait: bool,
        edit_style: VideoEditStyle | None,
        trim_head_max_seconds: float,
        trim_tail_max_seconds: float,
        target_duration_seconds: float | None,
        mirror_enabled: bool,
        random_scale_enabled: bool,
        subtitle_style: str,
        intro_text: str | None,
    ) -> AutoEditPlan:
        duration = probe_meta.duration_seconds if probe_meta else None
        trim_start_seconds = 0.0
        output_duration_seconds: float | None = None

        if duration and duration > 5:
            max_head = min(trim_head_max_seconds, max(duration - 4.0, 0.0))
            if max_head >= 0.08:
                trim_start_seconds = round(self._rng.uniform(0.0, max_head), 2)

            max_tail = min(trim_tail_max_seconds, max(duration - trim_start_seconds - 4.0, 0.0))
            trim_tail_seconds = round(self._rng.uniform(0.0, max_tail), 2) if max_tail >= 0.08 else 0.0
            remaining_duration = max(duration - trim_start_seconds - trim_tail_seconds, 3.0)
            output_duration_seconds = round(remaining_duration, 2)
        elif duration and duration > 0:
            output_duration_seconds = round(duration, 2)
        if target_duration_seconds is not None:
            output_duration_seconds = min(float(target_duration_seconds), output_duration_seconds or float(target_duration_seconds))

        return AutoEditPlan(
            trim_start_seconds=trim_start_seconds,
            output_duration_seconds=output_duration_seconds,
            normalize_portrait=normalize_portrait,
            edit_style=self._resolve_edit_style(edit_style, normalize_portrait=normalize_portrait),
            intro_text=(intro_text or "").strip() or None,
            source_width=probe_meta.width if probe_meta else None,
            source_height=probe_meta.height if probe_meta else None,
            mirror_enabled=mirror_enabled,
            random_scale_factor=round(self._rng.uniform(1.01, 1.05), 3) if random_scale_enabled else None,
            subtitle_style=subtitle_style if subtitle_style in {"clean", "bold", "trust"} else "clean",
        )

    def _resolve_effective_duration_seconds(
        self,
        probe_meta: VideoProbeMeta | None,
        auto_edit_plan: AutoEditPlan | None,
    ) -> float | None:
        if auto_edit_plan and auto_edit_plan.output_duration_seconds:
            return auto_edit_plan.output_duration_seconds
        return probe_meta.duration_seconds if probe_meta else None

    def _pick_output_fps(self) -> float:
        return self._rng.choice((29.98, 30.02))

    def _build_auto_edit_filters(self, plan: AutoEditPlan, *, include_intro_text: bool = True) -> list[str]:
        filters: list[str] = []
        if plan.mirror_enabled:
            filters.append("hflip")
        if plan.normalize_portrait:
            filters.append(self._build_portrait_base_filter(plan.edit_style))
        if plan.random_scale_factor:
            filters.extend(
                [
                    f"scale=iw*{plan.random_scale_factor}:ih*{plan.random_scale_factor}:eval=init",
                    "crop=iw/1.02:ih/1.02:(iw-iw/1.02)/2:(ih-ih/1.02)/2",
                ]
            )
        if include_intro_text and plan.intro_text:
            filters.append(self._build_intro_text_filter(plan.intro_text))
        return filters

    def _build_timeline_motion_filters(
        self,
        timeline_script: list[DirectorTimelineItem],
        *,
        already_normalized: bool,
        normalize_portrait: bool = True,
        edit_style: VideoEditStyle = "portrait_fit",
    ) -> list[str]:
        segments = self._build_timeline_segments(timeline_script)
        if not segments:
            return []

        if not normalize_portrait:
            return []

        base_width = 1080
        base_height = 1920
        filters: list[str] = []
        if not already_normalized:
            filters.append(self._build_portrait_base_filter(edit_style))
        width_expr = self._build_segment_expression(
            segments,
            lambda segment: str(self._segment_scaled_size(base_width, self._segment_zoom_factor(segment.action))),
        )
        height_expr = self._build_segment_expression(
            segments,
            lambda segment: str(self._segment_scaled_size(base_height, self._segment_zoom_factor(segment.action))),
        )
        dynamic_scale_filter = (
            f"scale=w='{width_expr}':h='{height_expr}':"
            "eval=frame:flags=lanczos"
        )
        crop_filter = "crop=1080:1920:(iw-1080)/2:(ih-1920)/2"
        filters.extend([dynamic_scale_filter, crop_filter])
        return filters

    def _build_portrait_base_filter(self, edit_style: VideoEditStyle) -> str:
        if edit_style == "portrait_crop":
            return (
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920:(iw-1080)/2:(ih-1920)/2"
            )
        return (
            "scale=1080:1920:force_original_aspect_ratio=decrease,"
            "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black"
        )

    @staticmethod
    def _resolve_edit_style(edit_style: VideoEditStyle | None, *, normalize_portrait: bool) -> VideoEditStyle:
        if edit_style in {"keep_original", "portrait_fit", "portrait_crop"}:
            return edit_style
        return "portrait_fit" if normalize_portrait else "keep_original"

    def _build_intro_text_filter(self, intro_text: str) -> str:
        font_file = self._resolve_font_file()
        filter_parts: list[str] = []
        if font_file:
            filter_parts.append(f"fontfile='{self._escape_drawtext_path(font_file)}'")
        filter_parts.extend(
            [
                f"text='{self._escape_drawtext_text(intro_text)}'",
                "x=(w-text_w)/2",
                "y=h*0.18",
                "fontsize=52",
                "fontcolor=white",
                "box=1",
                "boxcolor=black@0.35",
                "boxborderw=20",
                "borderw=2",
                "bordercolor=black@0.75",
                "shadowx=2",
                "shadowy=2",
                "shadowcolor=black@0.45",
                f"enable='{self._build_enable_window(0.0, 1.8)}'",
            ]
        )
        return f"drawtext={':'.join(filter_parts)}"

    def _build_timeline_segments(self, timeline_script: list[DirectorTimelineItem]) -> list[TimelineSegment]:
        boundaries = sorted({round(item.start_sec, 2) for item in timeline_script} | {round(item.end_sec, 2) for item in timeline_script})
        if len(boundaries) < 2:
            return []

        segments: list[TimelineSegment] = []
        for start, end in zip(boundaries, boundaries[1:]):
            if end <= start:
                continue
            probe_time = round((start + end) / 2, 3)
            active_items = [item for item in timeline_script if item.start_sec <= probe_time < item.end_sec]
            if not active_items:
                continue
            dominant_item = max(active_items, key=lambda item: self._timeline_action_priority(item.action))
            segments.append(TimelineSegment(start_sec=start, end_sec=end, action=dominant_item.action))
        return segments

    @staticmethod
    def _timeline_action_priority(action: str) -> int:
        priority_map = {
            "highlight_product": 60,
            "add_price_hint": 50,
            "add_location_badge": 40,
            "add_cta": 30,
            "add_text_card": 20,
            "add_subtitle": 10,
        }
        return priority_map.get(action, 0)

    @staticmethod
    def _segment_zoom_factor(action: str) -> float:
        zoom_map = {
            "highlight_product": 1.18,
            "add_price_hint": 1.12,
            "add_location_badge": 1.08,
            "add_cta": 1.10,
            "add_text_card": 1.04,
            "add_subtitle": 1.06,
        }
        return zoom_map.get(action, 1.03)

    @staticmethod
    def _segment_scaled_size(base_size: int, zoom_factor: float) -> int:
        target = max(base_size, int(round(base_size * max(zoom_factor, 1.0))))
        if target % 2:
            target -= 1
        return max(target, base_size)

    def _build_segment_expression(self, segments: list[TimelineSegment], value_builder: Callable[[TimelineSegment], str]) -> str:
        if not segments:
            return "iw"
        expression = value_builder(segments[-1])
        for segment in reversed(segments[:-1]):
            expression = (
                f"if({self._build_between_expression(segment.start_sec, segment.end_sec)},"
                f"{value_builder(segment)},{expression})"
            )
        return expression

    def _build_between_expression(self, start: float, end: float) -> str:
        return f"between(t\\,{start:.2f}\\,{end:.2f})"

    def _coerce_timeline_script(
        self,
        timeline_script: list[DirectorTimelineItem | dict[str, object]] | None,
    ) -> list[DirectorTimelineItem]:
        normalized: list[DirectorTimelineItem] = []
        for raw_item in timeline_script or []:
            if isinstance(raw_item, DirectorTimelineItem):
                normalized.append(raw_item)
                continue
            try:
                normalized.append(DirectorTimelineItem.model_validate(raw_item))
            except ValidationError as exc:
                raise ValueError(f"时间线剧本格式不合法：{exc}") from exc
        return sorted(normalized, key=lambda item: (item.start_sec, item.end_sec))

    def _coerce_smart_cut_segments(
        self,
        smart_cut_segments: list[VideoSmartCutSegment | dict[str, object]] | None,
    ) -> list[VideoSmartCutSegment]:
        normalized: list[VideoSmartCutSegment] = []
        for raw_item in smart_cut_segments or []:
            if isinstance(raw_item, VideoSmartCutSegment):
                item = raw_item
            else:
                try:
                    item = VideoSmartCutSegment.model_validate(raw_item)
                except ValidationError as exc:
                    raise ValueError(f"智能粗剪片段格式不合法：{exc}") from exc
            if not item.keep:
                continue
            if item.end_sec <= item.start_sec:
                raise ValueError("智能粗剪片段结束时间必须大于开始时间")
            normalized.append(item)
        return sorted(normalized, key=lambda item: (item.start_sec, item.end_sec))

    def _remap_timeline_for_smart_cut(
        self,
        timeline_items: list[DirectorTimelineItem],
        smart_cut_segments: list[VideoSmartCutSegment],
    ) -> list[DirectorTimelineItem]:
        remapped: list[DirectorTimelineItem] = []
        output_cursor = 0.0
        for segment in smart_cut_segments:
            segment_duration = segment.end_sec - segment.start_sec
            segment_output_start = output_cursor
            segment_output_end = output_cursor + segment_duration
            for item in timeline_items:
                overlap_start = max(item.start_sec, segment.start_sec)
                overlap_end = min(item.end_sec, segment.end_sec)
                if overlap_end <= overlap_start:
                    continue
                new_start = segment_output_start + (overlap_start - segment.start_sec)
                new_end = min(segment_output_end, segment_output_start + (overlap_end - segment.start_sec))
                if new_end - new_start < 0.1:
                    continue
                remapped.append(
                    item.model_copy(
                        update={
                            "start_sec": round(new_start, 2),
                            "end_sec": round(new_end, 2),
                        }
                    )
                )
            output_cursor += segment_duration
        return sorted(remapped, key=lambda item: (item.start_sec, item.end_sec))

    def _build_timeline_filters(self, timeline_script: list[DirectorTimelineItem]) -> str:
        filters: list[str] = []
        for item in timeline_script:
            filter_parts = self._build_timeline_filter_parts(item)
            if not filter_parts:
                continue
            filters.append(f"drawtext={':'.join(filter_parts)}")
        return ",".join(filters)

    def _build_timeline_filter_parts(self, item: DirectorTimelineItem) -> list[str]:
        font_file = self._resolve_font_file()
        filter_parts: list[str] = []
        if font_file:
            filter_parts.append(f"fontfile='{self._escape_drawtext_path(font_file)}'")

        filter_parts.append(f"text='{self._escape_drawtext_text(item.content)}'")
        filter_parts.append(f"enable='{self._build_enable_window(item.start_sec, item.end_sec)}'")

        if item.action == "add_text_card":
            filter_parts.extend(
                [
                    "x=(w-text_w)/2",
                    "y=h*0.18",
                    "fontsize=52",
                    "fontcolor=white",
                    "box=1",
                    "boxcolor=black@0.35",
                    "boxborderw=20",
                    "borderw=2",
                    "bordercolor=black@0.75",
                    "shadowx=2",
                    "shadowy=2",
                    "shadowcolor=black@0.45",
                ]
            )
            return filter_parts

        if item.action == "add_cta":
            filter_parts.extend(
                [
                    "x=(w-text_w)/2",
                    "y=h*0.74",
                    "fontsize=40",
                    "fontcolor=white",
                    "box=1",
                    "boxcolor=0x2563eb@0.82",
                    "boxborderw=18",
                    "borderw=2",
                    "bordercolor=black@0.65",
                    "shadowx=2",
                    "shadowy=2",
                    "shadowcolor=black@0.45",
                ]
            )
            return filter_parts

        if item.action == "highlight_product":
            filter_parts.extend(
                [
                    "x=(w-text_w)/2",
                    "y=h*0.28",
                    "fontsize=42",
                    "fontcolor=white",
                    "box=1",
                    "boxcolor=0xf59e0b@0.86",
                    "boxborderw=18",
                    "borderw=2",
                    "bordercolor=black@0.68",
                    "shadowx=2",
                    "shadowy=2",
                    "shadowcolor=black@0.45",
                ]
            )
            return filter_parts

        if item.action == "add_price_hint":
            filter_parts.extend(
                [
                    "x=64",
                    "y=h*0.16",
                    "fontsize=36",
                    "fontcolor=white",
                    "box=1",
                    "boxcolor=0xdc2626@0.88",
                    "boxborderw=16",
                    "borderw=2",
                    "bordercolor=black@0.68",
                    "shadowx=2",
                    "shadowy=2",
                    "shadowcolor=black@0.45",
                ]
            )
            return filter_parts

        if item.action == "add_location_badge":
            filter_parts.extend(
                [
                    "x=64",
                    "y=h*0.78",
                    "fontsize=30",
                    "fontcolor=white",
                    "box=1",
                    "boxcolor=0x059669@0.88",
                    "boxborderw=14",
                    "borderw=2",
                    "bordercolor=black@0.68",
                    "shadowx=2",
                    "shadowy=2",
                    "shadowcolor=black@0.45",
                ]
            )
            return filter_parts

        filter_parts.extend(
            [
                "x=(w-text_w)/2",
                "y=h-text_h-96",
                "fontsize=34",
                "fontcolor=white",
                "line_spacing=10",
                "box=1",
                "boxcolor=black@0.42",
                "boxborderw=18",
                "borderw=2",
                "bordercolor=black@0.75",
                "shadowx=2",
                "shadowy=2",
                "shadowcolor=black@0.45",
            ]
        )
        return filter_parts

    def _build_subtitle_filter(
        self,
        subtitle_text: str,
        *,
        duration_seconds: float | None = None,
        subtitle_style: str = "clean",
    ) -> str:
        normalized_text = self._normalize_subtitle_text(subtitle_text)
        lines = [line.strip() for line in normalized_text.splitlines() if line.strip()]
        if not lines:
            return ""

        display_lines = lines[:3]
        font_file = self._resolve_font_file()
        base_parts: list[str] = []
        if font_file:
            base_parts.append(f"fontfile='{self._escape_drawtext_path(font_file)}'")
        style_parts = self._subtitle_style_parts(subtitle_style)
        base_parts.extend(
            [
                "x=(w-text_w)/2",
                style_parts["y"],
                style_parts["fontsize"],
                style_parts["fontcolor"],
                "line_spacing=10",
                "box=1",
                style_parts["boxcolor"],
                style_parts["boxborderw"],
                "borderw=2",
                style_parts["bordercolor"],
                "shadowx=2",
                "shadowy=2",
                "shadowcolor=black@0.45",
            ]
        )
        if duration_seconds and duration_seconds > 1.5 and len(display_lines) > 1:
            return self._build_timed_subtitle_filters(display_lines, base_parts, duration_seconds)

        escaped_text = self._escape_drawtext_text(r"\n".join(display_lines))
        filter_parts = [*base_parts, f"text='{escaped_text}'"]
        return f"drawtext={':'.join(filter_parts)}"

    @staticmethod
    def _normalize_subtitle_text(subtitle_text: str) -> str:
        normalized = str(subtitle_text or "")
        normalized = normalized.replace("\\r\\n", "\n").replace("\\n", "\n")
        normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
        return normalized

    def _build_timed_subtitle_filters(
        self,
        lines: list[str],
        base_parts: list[str],
        duration_seconds: float,
    ) -> str:
        segment_count = len(lines)
        lead_in = min(0.45, max(duration_seconds * 0.06, 0.18))
        tail_out = min(0.45, max(duration_seconds * 0.06, 0.18))
        usable_duration = max(duration_seconds - lead_in - tail_out, segment_count * 1.2)
        segment_duration = usable_duration / segment_count

        filters: list[str] = []
        for index, line in enumerate(lines):
            start = min(duration_seconds - 0.3, lead_in + index * segment_duration)
            end = min(duration_seconds - 0.05, start + segment_duration + 0.2)
            if end <= start:
                continue

            escaped_text = self._escape_drawtext_text(line)
            filter_parts = [
                *base_parts,
                f"text='{escaped_text}'",
                f"enable='{self._build_enable_window(start, end)}'",
            ]
            filters.append(f"drawtext={':'.join(filter_parts)}")

        if not filters:
            escaped_text = self._escape_drawtext_text(r"\n".join(lines))
            fallback_parts = [*base_parts, f"text='{escaped_text}'"]
            return f"drawtext={':'.join(fallback_parts)}"
        return ",".join(filters)

    @staticmethod
    def _subtitle_style_parts(subtitle_style: str) -> dict[str, str]:
        if subtitle_style == "bold":
            return {
                "y": "y=h-text_h-110",
                "fontsize": "fontsize=40",
                "fontcolor": "fontcolor=white",
                "boxcolor": "boxcolor=black@0.58",
                "boxborderw": "boxborderw=22",
                "bordercolor": "bordercolor=0xf59e0b@0.9",
            }
        if subtitle_style == "trust":
            return {
                "y": "y=h-text_h-120",
                "fontsize": "fontsize=34",
                "fontcolor": "fontcolor=0xf8fafc",
                "boxcolor": "boxcolor=0x0f766e@0.78",
                "boxborderw": "boxborderw=18",
                "bordercolor": "bordercolor=black@0.65",
            }
        return {
            "y": "y=h-text_h-96",
            "fontsize": "fontsize=34",
            "fontcolor": "fontcolor=white",
            "boxcolor": "boxcolor=black@0.42",
            "boxborderw": "boxborderw=18",
            "bordercolor": "bordercolor=black@0.75",
        }

    def _build_enable_window(self, start: float, end: float) -> str:
        return f"between(t\\,{start:.2f}\\,{end:.2f})"

    def _probe_video_meta(self, input_file: Path) -> VideoProbeMeta:
        command = [
            self.ffprobe_binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(input_file),
        ]
        try:
            completed = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except (FileNotFoundError, subprocess.SubprocessError):
            self.logger.debug("ffprobe 不可用，自动剪辑将退回最小处理。")
            return VideoProbeMeta(duration_seconds=None, width=None, height=None)

        try:
            payload = json.loads(completed.stdout or "{}")
        except json.JSONDecodeError:
            self.logger.debug("ffprobe 返回无法解析的 JSON 结果。")
            return VideoProbeMeta(duration_seconds=None, width=None, height=None)

        duration_seconds: float | None = None
        raw_duration = payload.get("format", {}).get("duration")
        try:
            if raw_duration is not None:
                parsed_duration = float(raw_duration)
                duration_seconds = parsed_duration if parsed_duration > 0 else None
        except (TypeError, ValueError):
            duration_seconds = None

        width: int | None = None
        height: int | None = None
        for stream in payload.get("streams", []):
            if stream.get("codec_type") != "video":
                continue
            try:
                width = int(stream.get("width")) if stream.get("width") is not None else None
                height = int(stream.get("height")) if stream.get("height") is not None else None
            except (TypeError, ValueError):
                width = None
                height = None
            break

        has_audio = any(stream.get("codec_type") == "audio" for stream in payload.get("streams", []))

        return VideoProbeMeta(duration_seconds=duration_seconds, width=width, height=height, has_audio=has_audio)

    def _resolve_music_file(self, music_paths: list[str] | None, *, selection_mode: str = "random") -> Path | None:
        candidates: list[Path] = []
        for raw_path in music_paths or []:
            if not str(raw_path or "").strip():
                continue
            music_file = Path(str(raw_path)).expanduser().resolve()
            if music_file.exists() and music_file.is_file():
                candidates.append(music_file)
                continue
            raise FileNotFoundError(f"背景音乐文件不存在：{music_file}")
        if not candidates:
            return None
        if selection_mode == "first" or len(candidates) == 1:
            return candidates[0]
        return self._rng.choice(candidates)

    def _resolve_optional_audio_file(self, raw_path: str | None) -> Path | None:
        if not str(raw_path or "").strip():
            return None
        audio_file = Path(str(raw_path)).expanduser().resolve()
        if audio_file.exists() and audio_file.is_file():
            return audio_file
        raise FileNotFoundError(f"口播音频文件不存在：{audio_file}")

    def _run_ffmpeg(self, command: list[str], output_file: Path) -> None:
        try:
            completed = subprocess.run(
                command,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as exc:
            self.logger.exception("FFmpeg 二进制不可用：%s", self.ffmpeg_binary)
            raise VideoObfuscationError(self._build_missing_ffmpeg_message()) from exc
        except subprocess.CalledProcessError as exc:
            self._cleanup_partial_file(output_file)
            stderr = (exc.stderr or "").strip()
            self.logger.error("FFmpeg 处理失败：%s", stderr)
            raise VideoObfuscationError(
                f"视频指纹重写失败，请检查 FFmpeg 环境或素材格式。{stderr if stderr else ''}".strip()
            ) from exc
        except Exception as exc:
            self._cleanup_partial_file(output_file)
            self.logger.exception("视频指纹重写出现未预期异常")
            raise VideoObfuscationError("视频指纹重写失败，请稍后重试。") from exc

        if completed.stderr:
            self.logger.debug("FFmpeg stderr: %s", completed.stderr.strip())

        if not output_file.exists():
            raise VideoObfuscationError(f"FFmpeg 未生成输出文件：{output_file}")

    def _cleanup_partial_file(self, output_file: Path) -> None:
        if output_file.exists():
            output_file.unlink(missing_ok=True)

    def _build_variant_output_path(self, *, input_file: Path, output_dir: Path, variant_index: int) -> Path:
        random_suffix = self._rng.randint(100000, 999999)
        return output_dir / f"{input_file.stem}_batch_{variant_index:04d}_{random_suffix}{input_file.suffix}"

    def _resolve_font_file(self) -> Path | None:
        candidate_paths = [
            Path("C:/Windows/Fonts/msyh.ttc"),
            Path("C:/Windows/Fonts/msyhbd.ttc"),
            Path("C:/Windows/Fonts/simhei.ttf"),
            Path("C:/Windows/Fonts/simsun.ttc"),
        ]
        for path in candidate_paths:
            if path.exists():
                return path
        return None

    def _escape_drawtext_text(self, text: str) -> str:
        escaped = text.replace("\\", r"\\\\")
        escaped = escaped.replace(":", r"\:")
        escaped = escaped.replace("'", r"\'")
        escaped = escaped.replace(",", r"\,")
        escaped = escaped.replace("[", r"\[")
        escaped = escaped.replace("]", r"\]")
        escaped = escaped.replace("%", r"\%")
        return escaped

    def _escape_drawtext_path(self, path: Path) -> str:
        normalized = path.as_posix().replace(":", r"\:")
        return normalized.replace("'", r"\'")

    def _derive_ffprobe_binary(self, ffmpeg_binary: str) -> str:
        configured_path = Path(str(ffmpeg_binary)).expanduser()
        if configured_path.suffix.lower() == ".exe" and configured_path.name.lower() == "ffmpeg.exe":
            sibling = configured_path.with_name("ffprobe.exe")
            if sibling.exists():
                return str(sibling)
        return "ffprobe"

    def _build_missing_ffmpeg_message(self) -> str:
        binary_name = str(self.ffmpeg_binary).strip() or "ffmpeg"
        expected_paths = [
            r"项目根目录\bin\ffmpeg.exe",
            r"项目根目录\tools\ffmpeg\bin\ffmpeg.exe",
            r"backend\bin\ffmpeg.exe",
        ]
        return (
            f"未找到 FFmpeg 可执行文件：{binary_name}。"
            f"请安装 FFmpeg 并把 ffmpeg.exe 放到 {' 或 '.join(expected_paths)}，"
            "或在 backend/.env 中配置 FFMPEG_BINARY=ffmpeg.exe 的完整路径。"
        )

    def is_available(self) -> bool:
        """Return whether the configured FFmpeg binary can be resolved by the OS."""

        configured_path = Path(str(self.ffmpeg_binary)).expanduser()
        return configured_path.exists() or shutil.which(str(self.ffmpeg_binary)) is not None
