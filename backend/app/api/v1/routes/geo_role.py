from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import GeoRoleProfile
from app.schemas.content_quality import ContentQualityCheckRequest, ContentQualityCheckResponse
from app.schemas.geo_role import GeoRoleProfileCreate, GeoRoleProfileRead, GeoRoleProfileUpdate
from app.services.crud import delete_record, persist_record, update_record
from app.services.content_quality_gate import evaluate_geo_content_quality
from app.services.geo_role import build_geo_role_context, deactivate_other_geo_role_profiles, get_geo_role_profile


router = APIRouter(prefix="/geo-role", tags=["geo-role"])


def _license_id(current_license: OptionalCurrentLicense) -> int | None:
    return current_license.id if current_license else None


def _get_profile_or_404(db: DBSession, profile_id: int, license_id: int | None) -> GeoRoleProfile:
    record = db.scalar(
        select(GeoRoleProfile).where(
            GeoRoleProfile.id == profile_id,
            GeoRoleProfile.license_id == license_id,
        )
    )
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"GeoRoleProfile {profile_id} not found")
    return record


@router.get("/profiles", response_model=list[GeoRoleProfileRead])
def list_geo_role_profiles(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    active_only: bool = False,
):
    license_id = _license_id(current_license)
    statement = select(GeoRoleProfile).where(GeoRoleProfile.license_id == license_id)
    if active_only:
        statement = statement.where(GeoRoleProfile.is_active.is_(True))
    statement = statement.order_by(GeoRoleProfile.is_active.desc(), GeoRoleProfile.updated_at.desc(), GeoRoleProfile.id.desc())
    return list(db.scalars(statement.offset(skip).limit(limit)))


@router.post("/profiles", response_model=GeoRoleProfileRead, status_code=status.HTTP_201_CREATED)
def create_geo_role_profile(
    payload: GeoRoleProfileCreate,
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    license_id = _license_id(current_license)
    if payload.is_active:
        deactivate_other_geo_role_profiles(db, license_id=license_id)
    return persist_record(db, GeoRoleProfile(license_id=license_id, **payload.model_dump()))


@router.get("/active", response_model=GeoRoleProfileRead | None)
def get_active_geo_role_profile(db: DBSession, current_license: OptionalCurrentLicense):
    license_id = _license_id(current_license)
    statement = (
        select(GeoRoleProfile)
        .where(GeoRoleProfile.license_id == license_id, GeoRoleProfile.is_active.is_(True))
        .order_by(GeoRoleProfile.updated_at.desc(), GeoRoleProfile.id.desc())
    )
    return db.scalar(statement)


@router.post("/quality-check", response_model=ContentQualityCheckResponse)
def check_geo_content_quality(
    payload: ContentQualityCheckRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    license_id = _license_id(current_license)
    profile = get_geo_role_profile(db, license_id=license_id, profile_id=payload.profile_id)
    if payload.profile_id is not None and profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"GeoRoleProfile {payload.profile_id} not found")
    result = evaluate_geo_content_quality(payload.text, build_geo_role_context(profile))
    return ContentQualityCheckResponse.model_validate(result.to_dict())


@router.get("/profiles/{profile_id}", response_model=GeoRoleProfileRead)
def get_geo_role_profile_by_id(profile_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    return _get_profile_or_404(db, profile_id, _license_id(current_license))


@router.patch("/profiles/{profile_id}", response_model=GeoRoleProfileRead)
def patch_geo_role_profile(
    profile_id: int,
    payload: GeoRoleProfileUpdate,
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    license_id = _license_id(current_license)
    record = _get_profile_or_404(db, profile_id, license_id)
    update_data = payload.model_dump(exclude_unset=True)
    if update_data.get("is_active") is True:
        deactivate_other_geo_role_profiles(db, license_id=license_id, keep_id=record.id)
    return update_record(db, record, update_data)


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_geo_role_profile(profile_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    record = _get_profile_or_404(db, profile_id, _license_id(current_license))
    delete_record(db, record)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
