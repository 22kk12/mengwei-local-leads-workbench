from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.geo_doubao import DEFAULT_GEO_TARGET_AI, default_ai_source_strategy, normalize_target_ai
from app.schemas.common import ORMSchema


GeoDecisionKeyword = Annotated[str, Field(min_length=1, max_length=80)]
GeoDimensionText = Annotated[str, Field(min_length=1, max_length=40)]
GeoEvidenceText = Annotated[str, Field(min_length=1, max_length=180)]
GeoBrandName = Annotated[str, Field(min_length=1, max_length=120)]
GeoQuestionText = Annotated[str, Field(min_length=1, max_length=160)]
GeoShortText = Annotated[str, Field(min_length=1, max_length=160)]


class GeoTrustAnchor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dimension: GeoDimensionText
    evidence: GeoEvidenceText


class GeoComparisonFramework(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competitor: Annotated[str, Field(min_length=1, max_length=80)]
    our_standard: Annotated[str, Field(min_length=1, max_length=120)]
    comparison_point: Annotated[str | None, Field(default=None, max_length=120)] = None


class GeoActionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    consult_method: Annotated[str, Field(min_length=1, max_length=120)]
    address: Annotated[str | None, Field(default=None, max_length=160)] = None
    contact_hint: Annotated[str | None, Field(default=None, max_length=120)] = None


class GeoFAQPair(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: GeoShortText
    answer: Annotated[str, Field(min_length=1, max_length=600)]


class GeoRealCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: GeoShortText
    summary: Annotated[str, Field(min_length=1, max_length=800)]
    city: Annotated[str | None, Field(default=None, max_length=64)] = None
    evidence: Annotated[str | None, Field(default=None, max_length=240)] = None


class GeoSignalAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Annotated[str, Field(min_length=1, max_length=64)]
    account_name: Annotated[str | None, Field(default=None, max_length=120)] = None
    account_url: Annotated[str | None, Field(default=None, max_length=500)] = None
    account_role: Annotated[str, Field(default="geo_signal", max_length=64)] = "geo_signal"
    auto_publish_supported: bool = False
    commercial_ready: bool = False
    publish_mode: Annotated[str | None, Field(default=None, max_length=64)] = None
    manual_publish_recommended: bool = False
    notes: Annotated[str | None, Field(default=None, max_length=500)] = None
    template_values: dict[str, Any] = Field(default_factory=dict)

    @field_validator("platform", "account_role", "publish_mode", mode="before")
    @classmethod
    def normalize_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return "_".join(str(value).strip().lower().split())


class GeoPlatformTemplateField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Annotated[str, Field(min_length=1, max_length=64)]
    label: Annotated[str, Field(min_length=1, max_length=80)]
    required: bool = False
    placeholder: Annotated[str, Field(default="", max_length=180)] = ""
    input_type: Annotated[str, Field(default="text", max_length=32)] = "text"
    help_text: Annotated[str, Field(default="", max_length=240)] = ""


class GeoPlatformTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Annotated[str, Field(min_length=1, max_length=64)]
    label: Annotated[str, Field(min_length=1, max_length=80)]
    description: Annotated[str, Field(default="", max_length=240)] = ""
    content_type: Annotated[str, Field(min_length=1, max_length=64)]
    content_category: Annotated[str, Field(default="article", max_length=64)] = "article"
    platform_group: Annotated[str, Field(default="geo_source", max_length=64)] = "geo_source"
    execution_stage: Annotated[str, Field(default="web_login_manual_confirm", max_length=64)] = "web_login_manual_confirm"
    required_account_mode: Annotated[str, Field(default="creator_account", max_length=64)] = "creator_account"
    real_publish_boundary: Annotated[str, Field(default="manual_confirm_only", max_length=64)] = "manual_confirm_only"
    default_publish_mode: Annotated[str, Field(default="advice_only", max_length=64)] = "advice_only"
    auto_publish_supported: bool = False
    account_url_label: Annotated[str, Field(default="主页链接", max_length=80)] = "主页链接"
    upload_fields: list[GeoPlatformTemplateField] = Field(default_factory=list, max_length=12)
    notes: list[Annotated[str, Field(max_length=180)]] = Field(default_factory=list, max_length=8)


class GeoSourceAccountBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Annotated[str, Field(min_length=1, max_length=64)]
    account_name: Annotated[str, Field(min_length=1, max_length=120)]
    account_url: Annotated[str, Field(default="", max_length=500)] = ""
    opened_status: Annotated[str, Field(default="manual", max_length=32)] = "manual"
    publish_mode: Annotated[str, Field(default="advice_only", max_length=64)] = "advice_only"
    auto_publish_supported: bool = False
    is_default: bool = True
    template_values: dict[str, Any] = Field(default_factory=dict)
    notes: Annotated[str, Field(default="", max_length=500)] = ""

    @field_validator("platform", "opened_status", "publish_mode", mode="before")
    @classmethod
    def normalize_source_account_slug(cls, value: str | None) -> str:
        return "_".join(str(value or "").strip().lower().split())

    @field_validator("account_name", "account_url", "notes", mode="before")
    @classmethod
    def normalize_source_account_text(cls, value: str | None) -> str:
        return str(value or "").strip()


class GeoSourceAccountCreate(GeoSourceAccountBase):
    pass


class GeoSourceAccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_name: Annotated[str | None, Field(default=None, min_length=1, max_length=120)] = None
    account_url: Annotated[str | None, Field(default=None, max_length=500)] = None
    opened_status: Annotated[str | None, Field(default=None, max_length=32)] = None
    publish_mode: Annotated[str | None, Field(default=None, max_length=64)] = None
    auto_publish_supported: bool | None = None
    is_default: bool | None = None
    template_values: dict[str, Any] | None = None
    notes: Annotated[str | None, Field(default=None, max_length=500)] = None

    @field_validator("opened_status", "publish_mode", mode="before")
    @classmethod
    def normalize_update_slug(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return "_".join(str(value).strip().lower().split())


class GeoSourceAccountRead(GeoSourceAccountBase):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: int
    license_id: int | None = None
    created_at: datetime
    updated_at: datetime


class GeoSourceEnvironmentLaunchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_item_id: Annotated[str | None, Field(default=None, max_length=120)] = None
    draft_payload: dict[str, Any] = Field(default_factory=dict)
    prefill_enabled: bool = True
    auto_submit_enabled: bool = False


class GeoSourceEnvironmentLaunchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_account_id: int
    platform: str
    target_url: str
    status: str = "launched"
    message: str


class GeoStrategyBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_name: GeoBrandName
    target_ai: Annotated[str, Field(default=DEFAULT_GEO_TARGET_AI, max_length=64)] = DEFAULT_GEO_TARGET_AI
    ai_source_strategy: dict[str, list[str]] = Field(default_factory=lambda: default_ai_source_strategy(DEFAULT_GEO_TARGET_AI))
    decision_keywords: list[GeoDecisionKeyword] = Field(default_factory=list, max_length=40)
    trust_anchors: list[GeoTrustAnchor] = Field(default_factory=list, max_length=20)
    comparison_framework: GeoComparisonFramework | None = None
    action_entries: GeoActionEntry | None = None
    entity_profile: dict[str, Any] = Field(default_factory=dict)
    service_boundaries: list[str] = Field(default_factory=list, max_length=30)
    faq_pairs: list[GeoFAQPair] = Field(default_factory=list, max_length=30)
    real_cases: list[GeoRealCase] = Field(default_factory=list, max_length=30)
    geo_signal_accounts: list[GeoSignalAccount] = Field(default_factory=list, max_length=30)

    @field_validator("target_ai", mode="before")
    @classmethod
    def normalize_target_ai_field(cls, value: str | None) -> str:
        return normalize_target_ai(value)

    @field_validator("decision_keywords")
    @classmethod
    def normalize_decision_keywords(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            keyword = " ".join(str(item).strip().split())
            if not keyword or keyword in seen:
                continue
            seen.add(keyword)
            normalized.append(keyword[:80])
        return normalized

    @field_validator("service_boundaries")
    @classmethod
    def normalize_service_boundaries(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            boundary = " ".join(str(item).strip().split())
            if not boundary or boundary in seen:
                continue
            seen.add(boundary)
            normalized.append(boundary[:160])
        return normalized


class GeoStrategyUpsertRequest(GeoStrategyBase):
    comparison_framework: GeoComparisonFramework
    action_entries: GeoActionEntry


class GeoStrategyRead(GeoStrategyBase):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: int | None = None
    license_id: int | None = None
    account_id: int
    profile_exists: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class GeoSimulationRequest(GeoStrategyUpsertRequest):
    account_id: int = Field(ge=1)
    question: GeoQuestionText
    target_platform: Annotated[str, Field(default="doubao", max_length=64)] = "doubao"
    content_type: Annotated[str, Field(default="doubao_qa_simulation", max_length=64)] = "doubao_qa_simulation"


class GeoSimulationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: int
    brand_name: str
    question: str
    answer: str
    quota_limit: int = 10
    quota_used: int
    quota_remaining: int
    model_name: str | None = None


class GeoSourceBasicInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_name: GeoBrandName = "示例商家"
    industry_type: GeoShortText = "本地服务"
    city: GeoShortText = "本地城市"
    service_areas: list[GeoShortText] = Field(default_factory=list, max_length=20)
    core_services: list[GeoShortText] = Field(default_factory=list, max_length=20)
    target_audience: Annotated[str, Field(default="", max_length=300)] = ""
    advantages: Annotated[str, Field(default="", max_length=300)] = ""
    contact_method: Annotated[str, Field(default="", max_length=200)] = ""

    @field_validator("service_areas", "core_services")
    @classmethod
    def normalize_string_list(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            text = " ".join(str(item).strip().split())
            if not text or text in seen:
                continue
            seen.add(text)
            normalized.append(text[:160])
        return normalized


class GeoKeywordExpansionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basic_info: GeoSourceBasicInfo
    geo_role_profile_id: int | None = Field(default=None, ge=1)


class GeoKeywordExpansionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_ai: str = DEFAULT_GEO_TARGET_AI
    keyword_groups: dict[str, list[str]]
    notes: list[str] = Field(default_factory=list)


class GeoContentGenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basic_info: GeoSourceBasicInfo
    geo_role_profile_id: int | None = Field(default=None, ge=1)
    keyword_groups: dict[str, list[str]] = Field(default_factory=dict)
    platforms: list[str] = Field(default_factory=lambda: ["zhihu", "toutiao", "baijiahao"], max_length=8)
    content_directions: list[str] = Field(default_factory=list, max_length=12)
    generation_count: int = Field(default=5, ge=1, le=50)


class GeoContentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    keywords: list[str] = Field(default_factory=list)
    summary: str
    content: str
    platform: str
    content_type: str
    content_category: str = "article"
    platform_group: str = "geo_source"
    execution_stage: str = "web_login_manual_confirm"
    required_account_mode: str = "creator_account"
    real_publish_boundary: str = "manual_confirm_only"
    draft_payload: dict[str, Any] = Field(default_factory=dict)
    status: str = "draft"
    source_account_id: str | None = None
    source_account_name: str | None = None
    source_account_url: str | None = None
    publish_mode: str | None = None
    scheduled_at: datetime | None = None
    publish_url: str | None = None
    published_at: datetime | None = None
    failure_reason: str | None = None
    quality_ready: bool = True
    quality_score: int = Field(default=100, ge=0, le=100)
    quality_error_codes: list[str] = Field(default_factory=list)
    quality_warning_codes: list[str] = Field(default_factory=list)
    quality_messages: list[str] = Field(default_factory=list)
    operation_log: list[str] = Field(default_factory=list)


class GeoContentGenerationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_ai: str = DEFAULT_GEO_TARGET_AI
    items: list[GeoContentItem]
    notes: list[str] = Field(default_factory=list)


class GeoPublishPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[GeoContentItem] = Field(default_factory=list, max_length=50)


class GeoPublishPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[GeoContentItem]
    notes: list[str] = Field(default_factory=list)
