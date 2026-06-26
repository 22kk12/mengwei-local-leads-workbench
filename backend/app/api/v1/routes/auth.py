from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DBSession
from app.core.config import get_settings
from app.schemas.license import AuthVerifyRequest, LicenseActivationResponse, PublicVersionPolicyRead
from app.services.license_context import clear_active_license_context
from app.services.license_service import (
    get_remote_version_policy,
    get_version_policy,
    serialize_version_policy,
    verify_license_device,
)


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/verify", response_model=LicenseActivationResponse)
def verify_auth_license(payload: AuthVerifyRequest, db: DBSession):
    return verify_license_device(db, payload)


@router.get("/version-policy", response_model=PublicVersionPolicyRead)
def get_auth_version_policy(db: DBSession, platform: str = "desktop"):
    settings = get_settings()
    if settings.license_auth_mode == "remote":
        return PublicVersionPolicyRead.model_validate(get_remote_version_policy(settings, platform=platform))
    return serialize_version_policy(get_version_policy(db, platform=platform))


@router.post("/logout-local")
def logout_local_license():
    clear_active_license_context()
    return {"message": "本地授权上下文已清除"}
