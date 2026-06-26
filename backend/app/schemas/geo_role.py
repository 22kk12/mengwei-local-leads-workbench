from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import TimestampedSchema


def _normalize_text(value: str | None, max_length: int) -> str:
    return " ".join(str(value or "").strip().split())[:max_length]


class GeoRoleProfileBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    industry_type: str = Field(default="", max_length=80)
    brand_name: str = Field(default="", max_length=120)
    city: str = Field(default="", max_length=64)
    service_areas: list[str] = Field(default_factory=list, max_length=50)
    core_services: list[str] = Field(default_factory=list, max_length=50)
    target_customers: list[str] = Field(default_factory=list, max_length=50)
    store_advantages: list[str] = Field(default_factory=list, max_length=80)
    real_cases: list[str] = Field(default_factory=list, max_length=100)
    pain_points: list[str] = Field(default_factory=list, max_length=80)
    avoid_phrases: list[str] = Field(default_factory=list, max_length=80)
    geo_prompt_rules: str = Field(default="", max_length=2000)
    contact_method: str = Field(default="", max_length=200)
    is_active: bool = False

    @field_validator("name", "industry_type", "brand_name", "city", "contact_method", mode="before")
    @classmethod
    def normalize_short_text(cls, value: str | None) -> str:
        return _normalize_text(value, 200)

    @field_validator("geo_prompt_rules", mode="before")
    @classmethod
    def normalize_long_text(cls, value: str | None) -> str:
        return str(value or "").strip()[:2000]

    @field_validator(
        "service_areas",
        "core_services",
        "target_customers",
        "store_advantages",
        "real_cases",
        "pain_points",
        "avoid_phrases",
    )
    @classmethod
    def normalize_string_list(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for raw in value:
            item = " ".join(str(raw or "").strip().split())
            if not item:
                continue
            key = item.lower()
            if key in seen:
                continue
            seen.add(key)
            normalized.append(item[:240])
        return normalized


class GeoRoleProfileCreate(GeoRoleProfileBase):
    pass


class GeoRoleProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    industry_type: str | None = Field(default=None, max_length=80)
    brand_name: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=64)
    service_areas: list[str] | None = Field(default=None, max_length=50)
    core_services: list[str] | None = Field(default=None, max_length=50)
    target_customers: list[str] | None = Field(default=None, max_length=50)
    store_advantages: list[str] | None = Field(default=None, max_length=80)
    real_cases: list[str] | None = Field(default=None, max_length=100)
    pain_points: list[str] | None = Field(default=None, max_length=80)
    avoid_phrases: list[str] | None = Field(default=None, max_length=80)
    geo_prompt_rules: str | None = Field(default=None, max_length=2000)
    contact_method: str | None = Field(default=None, max_length=200)
    is_active: bool | None = None

    @field_validator("name", "industry_type", "brand_name", "city", "contact_method", mode="before")
    @classmethod
    def normalize_optional_short_text(cls, value: str | None) -> str | None:
        return None if value is None else _normalize_text(value, 200)

    @field_validator("geo_prompt_rules", mode="before")
    @classmethod
    def normalize_optional_long_text(cls, value: str | None) -> str | None:
        return None if value is None else str(value or "").strip()[:2000]

    @field_validator(
        "service_areas",
        "core_services",
        "target_customers",
        "store_advantages",
        "real_cases",
        "pain_points",
        "avoid_phrases",
    )
    @classmethod
    def normalize_optional_string_list(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return GeoRoleProfileBase.normalize_string_list(value)


class GeoRoleProfileRead(TimestampedSchema, GeoRoleProfileBase):
    license_id: int | None = None
