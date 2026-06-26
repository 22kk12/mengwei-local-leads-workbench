from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import LocalLead
from app.schemas.local_lead import LocalLeadRead


router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("", response_model=list[LocalLeadRead])
def list_leads(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    intent_level: str | None = None,
    is_followed: bool | None = None,
):
    statement = select(LocalLead)
    if current_license:
        statement = statement.where(LocalLead.license_id == current_license.id)
    if intent_level:
        statement = statement.where(LocalLead.intent_level == intent_level)
    if is_followed is not None:
        statement = statement.where(LocalLead.is_followed == is_followed)
    statement = statement.order_by(LocalLead.created_at.desc(), LocalLead.id.desc()).offset(skip).limit(limit)
    return list(db.scalars(statement))


@router.get("/latest", response_model=list[LocalLeadRead])
def list_latest_high_intent_leads(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    after_id: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
):
    statement = select(LocalLead).where(LocalLead.intent_level == "high")
    if current_license:
        statement = statement.where(LocalLead.license_id == current_license.id)
    if after_id > 0:
        statement = statement.where(LocalLead.id > after_id)
    statement = statement.order_by(LocalLead.id.asc()).limit(limit)
    return list(db.scalars(statement))
