from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from app.schemas.common import TimestampedSchema


class LicenseCodeCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=120)
    plan_name: str | None = Field(default=None, max_length=80)
    role: str = Field(default="client", max_length=16)
    expires_at: datetime | None = None
    max_devices: int = Field(default=1, ge=1, le=20)
    notes: str | None = None
    code: str | None = Field(default=None, max_length=64)


class LicenseCodeUpdate(BaseModel):
    customer_name: str | None = Field(default=None, min_length=1, max_length=120)
    plan_name: str | None = Field(default=None, max_length=80)
    role: str | None = Field(default=None, max_length=16)
    status: str | None = Field(default=None, max_length=16)
    expires_at: datetime | None = None
    max_devices: int | None = Field(default=None, ge=1, le=20)
    notes: str | None = None


class LicenseCodeRotateRequest(BaseModel):
    code: str | None = Field(default=None, max_length=64)
    clear_devices: bool = True


class LicenseDeviceUnbindRequest(BaseModel):
    device_fingerprint: str = Field(min_length=8, max_length=128)


class LicenseBoundDevice(BaseModel):
    device_fingerprint: str
    device_name: str | None = None
    bound_at: datetime
    last_seen_at: datetime


class LicenseCodeRead(TimestampedSchema):
    code: str
    masked_code: str
    customer_name: str
    plan_name: str | None = None
    role: str
    status: str
    expires_at: datetime | None = None
    max_devices: int
    activated_at: datetime | None = None
    last_verified_at: datetime | None = None
    bound_device_count: int = 0
    bound_devices: list[LicenseBoundDevice] = Field(default_factory=list)
    notes: str | None = None


class ClientVersionPolicyUpsert(BaseModel):
    platform: str = Field(default="desktop", min_length=1, max_length=32)
    current_version: str = Field(min_length=1, max_length=32)
    minimum_supported_version: str = Field(min_length=1, max_length=32)
    force_upgrade: bool = False
    download_url: str = Field(default="", max_length=500)
    release_notes: str = ""


class ClientVersionPolicyRead(TimestampedSchema):
    platform: str
    current_version: str
    minimum_supported_version: str
    force_upgrade: bool
    download_url: str
    release_notes: str


class LicenseLoginEventRead(TimestampedSchema):
    license_id: int | None = None
    license_code: str
    customer_name: str
    device_fingerprint: str
    device_name: str | None = None
    status: str
    reason: str
    ip_address: str | None = None


class LicenseActivationRequest(BaseModel):
    code: str = Field(min_length=4, max_length=64)
    device_fingerprint: str = Field(min_length=8, max_length=128)
    device_name: str | None = Field(default=None, max_length=120)


class AuthVerifyRequest(BaseModel):
    license_code: str = Field(min_length=4, max_length=64)
    device_id: str = Field(min_length=8, max_length=128)
    device_name: str | None = Field(default=None, max_length=120)


class LicenseActivationResponse(BaseModel):
    license_id: int
    masked_code: str
    customer_name: str
    plan_name: str | None = None
    role: str
    status: str
    expires_at: datetime | None = None
    max_devices: int
    bound_device_count: int
    device_fingerprint: str
    device_name: str | None = None
    activated_at: datetime
    message: str


class PublicVersionPolicyRead(BaseModel):
    platform: str
    current_version: str
    minimum_supported_version: str
    force_upgrade: bool
    download_url: str
    release_notes: str
