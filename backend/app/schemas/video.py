from __future__ import annotations

from typing import Any
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.fission import DirectorTimelineItem

VideoEditStyle = Literal["keep_original", "portrait_fit", "portrait_crop"]
SubtitleStyle = Literal["clean", "bold", "trust"]
VoiceMode = Literal["original", "tts_preview", "voice_clone_sidecar"]


class VideoRenderPlan(BaseModel):
    """Single render plan binding one source video to one script variant."""

    input_path: str
    script_variant_id: str | None = None
    subtitle_text: str | None = None
    intro_text: str | None = None
    timeline_script: list[DirectorTimelineItem] = Field(default_factory=list)
    smart_cut_segments: list["VideoSmartCutSegment"] = Field(default_factory=list)
    voice_text: str | None = None
    voice_reference_audio_path: str | None = None

    @model_validator(mode="after")
    def normalize_payload(self) -> "VideoRenderPlan":
        if self.subtitle_text:
            self.subtitle_text = self.subtitle_text.strip()
        if self.intro_text:
            self.intro_text = self.intro_text.strip()
        if self.voice_text:
            self.voice_text = self.voice_text.strip()
        if self.voice_reference_audio_path:
            self.voice_reference_audio_path = self.voice_reference_audio_path.strip()
        if self.timeline_script:
            self.timeline_script = sorted(self.timeline_script, key=lambda item: item.start_sec)
        if self.smart_cut_segments:
            self.smart_cut_segments = sorted(self.smart_cut_segments, key=lambda item: item.start_sec)
        return self


class VideoObfuscateItem(BaseModel):
    """Single obfuscated video artifact."""

    input_path: str
    output_path: str
    obfuscated_video_md5: str
    script_variant_id: str | None = None
    file_name: str | None = None
    file_size: int | None = None
    preview_url: str | None = None
    voice_mode: VoiceMode = "original"
    voice_audio_path: str | None = None
    voice_applied: bool = False
    warnings: list[str] = Field(default_factory=list)


class VideoObfuscateRequest(BaseModel):
    """Payload for single or batch local video obfuscation."""

    input_path: str | None = None
    video_paths: list[str] = Field(default_factory=list)
    render_plans: list[VideoRenderPlan] = Field(default_factory=list)
    renderer_mode: Literal["ffmpeg", "hyperframes"] = "ffmpeg"
    edit_style: VideoEditStyle = "keep_original"
    output_path: str | None = None
    total_variants: int = Field(default=1, ge=1, le=5000)
    burn_subtitles: bool = False
    subtitle_text: str | None = None
    auto_edit_enabled: bool = False
    normalize_portrait: bool = True
    trim_head_max_seconds: float = Field(default=0.8, ge=0.0, le=5.0)
    trim_tail_max_seconds: float = Field(default=0.8, ge=0.0, le=5.0)
    target_duration_seconds: float | None = Field(default=None, ge=3.0, le=180.0)
    mirror_enabled: bool = False
    random_scale_enabled: bool = False
    subtitle_style: SubtitleStyle = "clean"
    music_pool: list[str] = Field(default_factory=list, max_length=20)
    music_paths: list[str] = Field(default_factory=list, max_length=20)
    music_selection_mode: Literal["first", "random"] = "random"
    music_volume: float = Field(default=0.18, ge=0.0, le=1.0)
    original_audio_volume: float = Field(default=1.0, ge=0.0, le=1.0)
    transition_style: str | None = Field(default=None, max_length=64)
    smart_rewrite_enabled: bool = False
    voice_mode: VoiceMode = "original"
    voice_clone_provider: str | None = Field(default=None, max_length=64)
    voice_text: str | None = None
    voice_reference_audio_path: str | None = None
    smart_cut_segments: list["VideoSmartCutSegment"] = Field(default_factory=list)
    intro_text: str | None = None
    timeline_script: list[DirectorTimelineItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def normalize_paths(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        values = dict(data)
        if values.get("input_path") and not values.get("video_paths") and not values.get("render_plans"):
            values["video_paths"] = [values["input_path"]]
        if not values.get("edit_style"):
            values["edit_style"] = "portrait_fit" if values.get("normalize_portrait") else "keep_original"
        return values

    @model_validator(mode="after")
    def validate_paths(self) -> "VideoObfuscateRequest":
        if not self.render_plans and not self.video_paths:
            raise ValueError("请至少提供一个待处理视频路径")
        if self.subtitle_text:
            self.subtitle_text = self.subtitle_text.strip()
        if self.intro_text:
            self.intro_text = self.intro_text.strip()
        if self.voice_text:
            self.voice_text = self.voice_text.strip()
        if self.voice_reference_audio_path:
            self.voice_reference_audio_path = self.voice_reference_audio_path.strip()
        if self.timeline_script:
            self.timeline_script = sorted(self.timeline_script, key=lambda item: item.start_sec)
        if self.smart_cut_segments:
            self.smart_cut_segments = sorted(self.smart_cut_segments, key=lambda item: item.start_sec)
        if self.render_plans:
            for plan in self.render_plans:
                if self.burn_subtitles and not plan.subtitle_text and not plan.timeline_script and not self.subtitle_text and not self.timeline_script:
                    raise ValueError("开启字幕烧录时，每个渲染计划都需要字幕脚本或时间线剧本")
            return self
        if self.burn_subtitles and not self.subtitle_text and not self.timeline_script:
            raise ValueError("开启字幕烧录时，请先输入字幕脚本或时间线剧本")
        return self


class VideoObfuscateResponse(BaseModel):
    """Result returned after a single or batch video fingerprint obfuscation job."""

    input_path: str | None = None
    output_path: str | None = None
    obfuscated_video_md5: str | None = None
    items: list[VideoObfuscateItem] = Field(default_factory=list)
    output_paths: list[str] = Field(default_factory=list)
    count: int = 0


class VideoSmartCutSegment(BaseModel):
    """A keep/drop segment suggested by local silence analysis."""

    start_sec: float = Field(ge=0.0)
    end_sec: float = Field(ge=0.0)
    keep: bool = True
    reason: str = "speech"


class VideoSmartCutRequest(BaseModel):
    """Preview a local rough-cut plan without rendering a final video."""

    input_path: str
    silence_threshold_db: int = Field(default=-35, ge=-60, le=-15)
    min_silence_seconds: float = Field(default=0.45, ge=0.15, le=3.0)
    pad_seconds: float = Field(default=0.12, ge=0.0, le=0.8)
    target_aspect: VideoEditStyle = "portrait_fit"
    subtitle_style: SubtitleStyle = "clean"
    voice_mode: VoiceMode = "original"
    music_paths: list[str] = Field(default_factory=list, max_length=20)


class VideoSmartCutResponse(BaseModel):
    input_path: str
    duration_seconds: float | None = None
    source_width: int | None = None
    source_height: int | None = None
    estimated_output_seconds: float | None = None
    segments: list[VideoSmartCutSegment] = Field(default_factory=list)
    aspect_recommendation: VideoEditStyle = "portrait_fit"
    subtitle_recommendation: SubtitleStyle = "clean"
    voice_mode: VoiceMode = "original"
    music_candidates: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
