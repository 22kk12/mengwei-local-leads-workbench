from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import DBSession
from app.core.config import get_settings
from app.schemas.license import AuthVerifyRequest, LicenseActivationResponse, PublicVersionPolicyRead
from app.schemas.runtime import ActiveLicenseContextRead, RuntimeModeRead
from app.schemas.runtime_policy import RuntimePolicyResponse
from app.services.license_context import get_active_license_context
from app.services.license_service import (
    activate_license_code,
    get_remote_runtime_policy,
    get_version_policy,
    serialize_version_policy,
)
from app.services.runtime_policy import build_runtime_policy
from app.services.text_encoding import repair_mojibake


router = APIRouter(prefix="/public", tags=["public"])


@router.post("/auth/verify", response_model=LicenseActivationResponse)
def public_verify_license(payload: AuthVerifyRequest, db: DBSession):
    return activate_license_code(
        db,
        code=payload.license_code,
        device_fingerprint=payload.device_id,
        device_name=payload.device_name,
        persist_local_context=False,
    )


@router.get("/version-policy", response_model=PublicVersionPolicyRead)
def public_version_policy(
    db: DBSession,
    platform: str = Query(default="desktop", min_length=1, max_length=32),
):
    return serialize_version_policy(get_version_policy(db, platform=platform))


@router.get("/runtime-mode", response_model=RuntimeModeRead)
def public_runtime_mode() -> RuntimeModeRead:
    settings = get_settings()
    if settings.build_profile == "prod":
        version_type = "\u6b63\u5f0f\u7248"
    elif settings.build_profile == "staging":
        version_type = "\u9884\u53d1\u5e03\u7248"
    else:
        version_type = "\u6d4b\u8bd5\u7248"

    environment_label = _resolve_environment_label(settings.runtime_env_key, settings.runtime_env_label)
    authorization_status = "\u6b63\u5f0f\u6388\u6743" if settings.license_auth_mode == "remote" else "\u672c\u5730\u6388\u6743"
    return RuntimeModeRead(
        version_type=version_type,
        environment_type=settings.runtime_env_key,
        environment_label=environment_label,
        auth_mode=settings.license_auth_mode,
        authorization_status=authorization_status,
        build_profile=settings.build_profile,
        server_role=settings.server_role,
        admin_web_enabled=settings.admin_web_enabled,
        version_label=f"{version_type} / {environment_label}",
    )


def _resolve_environment_label(environment_key: str, raw_label: str) -> str:
    normalized_key = str(environment_key or "").strip().lower()
    if normalized_key in {"prod", "production", "live"}:
        return "\u6b63\u5f0f\u73af\u5883"
    if normalized_key in {"staging", "stage", "preprod"}:
        return "\u9884\u53d1\u73af\u5883"
    if normalized_key in {"test", "dev", "local"}:
        return "\u6d4b\u8bd5\u73af\u5883"
    return repair_mojibake(raw_label) or "\u672c\u5730\u73af\u5883"


@router.get("/runtime-policy", response_model=RuntimePolicyResponse)
def public_runtime_policy() -> RuntimePolicyResponse:
    settings = get_settings()
    if settings.license_auth_mode == "remote" and settings.license_server_base_url:
        return RuntimePolicyResponse.model_validate(get_remote_runtime_policy(settings))
    return build_runtime_policy(settings)


@router.get("/active-license", response_model=ActiveLicenseContextRead)
def public_active_license() -> ActiveLicenseContextRead:
    context = get_active_license_context()
    if context is None:
        return ActiveLicenseContextRead()
    return ActiveLicenseContextRead(
        license_id=context["license_id"],
        masked_code=context["masked_code"],
        customer_name=repair_mojibake(context["customer_name"]),
        role=context["role"],
        has_context=True,
    )
