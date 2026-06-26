from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


DirectorAction = Literal[
    "add_text_card",
    "add_subtitle",
    "add_cta",
    "highlight_product",
    "add_price_hint",
    "add_location_badge",
]


class FissionGenerateRequest(BaseModel):
    """Payload for five-dimension copy fission generation."""

    scene: list[str] = Field(default_factory=list)
    subject: list[str] = Field(default_factory=list)
    suffix: list[str] = Field(default_factory=list)
    advantage: list[str] = Field(default_factory=list)
    call_to_action: list[str] = Field(default_factory=list)
    max_limit: int = Field(default=500, ge=1, le=5000)


class FissionGenerateResponse(BaseModel):
    """Generated fission copy payload."""

    items: list[str]
    count: int


class FissionAssistRequest(BaseModel):
    """Payload for the AI-assisted five-dimension matrix suggestion endpoint."""

    keyword: str = Field(min_length=1, max_length=64)
    training_profile_id: int | None = Field(default=None, ge=1)


class FissionAssistResponse(BaseModel):
    """Suggested five-dimension matrix payload."""

    keyword: str
    scene: list[str]
    subject: list[str]
    suffix: list[str]
    advantage: list[str]
    call_to_action: list[str]


class FissionSubtitleScriptRequest(BaseModel):
    """Payload for generating a short subtitle/voiceover script from the five-dimension matrix."""

    keyword: str = Field(default="", max_length=64)
    scene: list[str] = Field(default_factory=list)
    subject: list[str] = Field(default_factory=list)
    suffix: list[str] = Field(default_factory=list)
    advantage: list[str] = Field(default_factory=list)
    call_to_action: list[str] = Field(default_factory=list)
    training_profile_id: int | None = Field(default=None, ge=1)


class FissionSubtitleScriptResponse(BaseModel):
    """Generated short-form subtitle script."""

    keyword: str
    script_lines: list[str]
    subtitle_text: str


class DirectorTimelineItem(BaseModel):
    """Single timeline directive for FFmpeg-side video rendering."""

    start_sec: float = Field(ge=0.0, le=120.0)
    end_sec: float = Field(ge=0.0, le=120.0)
    action: DirectorAction
    content: str = Field(min_length=1, max_length=120)

    @field_validator("content")
    @classmethod
    def normalize_content(cls, value: str) -> str:
        return " ".join(str(value).strip().split())

    @model_validator(mode="after")
    def validate_range(self) -> "DirectorTimelineItem":
        if self.end_sec <= self.start_sec:
            raise ValueError("timeline_script end_sec must be greater than start_sec")
        return self


class FissionDirectorScriptRequest(BaseModel):
    """Payload for generating a director-style timeline script from the five-dimension matrix."""

    keyword: str = Field(default="", max_length=64)
    city: str = Field(default="", max_length=32)
    zone_tag: str = Field(default="", max_length=64)
    target_platform: str = Field(default="douyin", max_length=64)
    content_type: str = Field(default="short_video_script", max_length=64)
    account_ids: list[int] = Field(default_factory=list, max_length=64)
    video_duration_hint: int = Field(default=12, ge=6, le=90)
    scene: list[str] = Field(default_factory=list)
    subject: list[str] = Field(default_factory=list)
    suffix: list[str] = Field(default_factory=list)
    advantage: list[str] = Field(default_factory=list)
    call_to_action: list[str] = Field(default_factory=list)
    script_count: int = Field(default=6, ge=1, le=24)
    training_profile_id: int | None = Field(default=None, ge=1)


class DirectorScriptVariant(BaseModel):
    """Single content/script variant derived from one strategy skeleton."""

    variant_id: str = Field(min_length=1, max_length=32)
    account_id: int | None = Field(default=None, ge=1)
    post_text: str = Field(min_length=1, max_length=400)
    seo_tags: list[str] = Field(min_length=1, max_length=8)
    subtitle_text: str = Field(default="", max_length=400)
    timeline_script: list[DirectorTimelineItem] = Field(min_length=2, max_length=8)
    geo_decision_keywords_hit: list[str] = Field(default_factory=list, max_length=40)
    geo_trust_anchors_used: list[str] = Field(default_factory=list, max_length=20)
    geo_comparison_used: str = Field(default="", max_length=240)
    geo_action_entry_used: str = Field(default="", max_length=240)
    geo_completeness_score: int = Field(default=0, ge=0, le=100)
    geo_quality_scores: dict[str, int] = Field(default_factory=dict)

    @field_validator("post_text")
    @classmethod
    def normalize_post_text(cls, value: str) -> str:
        return "\n".join(part.strip() for part in str(value).replace("\r", "").split("\n") if part.strip())

    @field_validator("seo_tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            tag = str(item).strip().lstrip("#").replace(" ", "")
            if not tag or tag in seen:
                continue
            seen.add(tag)
            normalized.append(tag[:24])
        if not normalized:
            raise ValueError("seo_tags must contain at least one valid tag")
        return normalized[:8]

    @model_validator(mode="after")
    def ensure_subtitle_text(self) -> "DirectorScriptVariant":
        if not self.subtitle_text:
            subtitle_lines = [item.content for item in self.timeline_script if item.action != "add_text_card"]
            self.subtitle_text = "\n".join(line.strip() for line in subtitle_lines if line.strip())
        else:
            self.subtitle_text = "\n".join(part.strip() for part in self.subtitle_text.replace("\r", "").split("\n") if part.strip())
        return self


class FissionDirectorScriptBatchResponse(BaseModel):
    """Director-style script batch that can drive copy, subtitles, and FFmpeg rendering."""

    keyword: str
    city: str = ""
    zone_tag: str = ""
    post_text: str = ""
    seo_tags: list[str] = Field(default_factory=list)
    subtitle_text: str = ""
    timeline_script: list[DirectorTimelineItem] = Field(default_factory=list)
    script_variants: list[DirectorScriptVariant] = Field(min_length=1, max_length=24)

    @model_validator(mode="after")
    def populate_compatibility_fields(self) -> "FissionDirectorScriptBatchResponse":
        if self.script_variants:
            first_variant = self.script_variants[0]
            if not self.post_text:
                self.post_text = first_variant.post_text
            if not self.seo_tags:
                self.seo_tags = list(first_variant.seo_tags)
            if not self.subtitle_text:
                self.subtitle_text = first_variant.subtitle_text
            if not self.timeline_script:
                self.timeline_script = list(first_variant.timeline_script)
        return self
