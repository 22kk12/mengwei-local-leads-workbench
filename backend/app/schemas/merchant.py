from __future__ import annotations

from pydantic import BaseModel

from app.schemas.common import TimestampedSchema


class MerchantBase(BaseModel):
    name: str
    contact_name: str | None = None
    contact_phone: str | None = None
    industry: str | None = None
    status: str = "active"
    notes: str | None = None


class MerchantCreate(MerchantBase):
    pass


class MerchantUpdate(BaseModel):
    name: str | None = None
    contact_name: str | None = None
    contact_phone: str | None = None
    industry: str | None = None
    status: str | None = None
    notes: str | None = None


class MerchantRead(TimestampedSchema):
    name: str
    contact_name: str | None = None
    contact_phone: str | None = None
    industry: str | None = None
    status: str
    notes: str | None = None
