from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status

from app.admin_auth import require_admin_api
from app.api.deps import DBSession
from app.schemas.license import (
    LicenseActivationRequest,
    LicenseActivationResponse,
    ClientVersionPolicyRead,
    ClientVersionPolicyUpsert,
    LicenseBoundDevice,
    LicenseCodeCreate,
    LicenseCodeRead,
    LicenseCodeRotateRequest,
    LicenseCodeUpdate,
    LicenseDeviceUnbindRequest,
    LicenseLoginEventRead,
)
from app.services.license_service import (
    activate_license,
    clear_license_devices,
    create_license,
    delete_license,
    get_version_policy,
    get_license_or_404,
    list_licenses,
    list_login_events,
    remove_license_device,
    revoke_license,
    rotate_license_code,
    serialize_license,
    serialize_login_event,
    serialize_version_policy,
    update_license,
    upsert_version_policy,
)


router = APIRouter(prefix="/licenses", tags=["licenses"])


@router.get("/version-policy", response_model=ClientVersionPolicyRead)
def get_client_version_policy(
    db: DBSession,
    _: dict = Depends(require_admin_api),
    platform: str = "desktop",
):
    return serialize_version_policy(get_version_policy(db, platform=platform))


@router.put("/version-policy", response_model=ClientVersionPolicyRead)
def put_client_version_policy(
    payload: ClientVersionPolicyUpsert,
    db: DBSession,
    _: dict = Depends(require_admin_api),
):
    return serialize_version_policy(upsert_version_policy(db, payload))


@router.get("/login-events", response_model=list[LicenseLoginEventRead])
def get_license_login_events(
    db: DBSession,
    _: dict = Depends(require_admin_api),
    limit: int = Query(default=100, ge=1, le=500),
    status_filter: str | None = Query(default=None, alias="status"),
):
    return [serialize_login_event(record) for record in list_login_events(db, limit=limit, status_filter=status_filter)]


@router.get("", response_model=list[LicenseCodeRead])
def get_license_codes(
    db: DBSession,
    _: dict = Depends(require_admin_api),
    status_filter: str | None = Query(default=None, alias="status"),
    customer_name: str | None = None,
):
    records = list_licenses(db)
    payload = [serialize_license(record) for record in records]
    if status_filter:
        payload = [item for item in payload if item.status == status_filter]
    if customer_name:
        keyword = customer_name.strip().lower()
        payload = [item for item in payload if keyword in item.customer_name.lower()]
    return payload


@router.post("", response_model=LicenseCodeRead, status_code=status.HTTP_201_CREATED)
def create_license_code(payload: LicenseCodeCreate, db: DBSession, _: dict = Depends(require_admin_api)):
    return serialize_license(create_license(db, payload))


@router.post("/activate", response_model=LicenseActivationResponse)
def activate_license_code(payload: LicenseActivationRequest, db: DBSession):
    return activate_license(db, payload)


@router.get("/{license_id}", response_model=LicenseCodeRead)
def get_license_code(license_id: int, db: DBSession, _: dict = Depends(require_admin_api)):
    return serialize_license(get_license_or_404(db, license_id))


@router.patch("/{license_id}", response_model=LicenseCodeRead)
def patch_license_code(license_id: int, payload: LicenseCodeUpdate, db: DBSession, _: dict = Depends(require_admin_api)):
    record = get_license_or_404(db, license_id)
    updated = update_license(db, record, payload.model_dump(exclude_unset=True))
    return serialize_license(updated)


@router.post("/{license_id}/revoke", response_model=LicenseCodeRead)
def revoke_license_code(license_id: int, db: DBSession, _: dict = Depends(require_admin_api)):
    record = get_license_or_404(db, license_id)
    return serialize_license(revoke_license(db, record))


@router.post("/{license_id}/rotate-code", response_model=LicenseCodeRead)
def rotate_license_code_route(
    license_id: int,
    payload: LicenseCodeRotateRequest,
    db: DBSession,
    _: dict = Depends(require_admin_api),
):
    record = get_license_or_404(db, license_id)
    updated = rotate_license_code(db, record, code=payload.code, clear_devices=payload.clear_devices)
    return serialize_license(updated)


@router.get("/{license_id}/devices", response_model=list[LicenseBoundDevice])
def get_license_devices(license_id: int, db: DBSession, _: dict = Depends(require_admin_api)):
    record = get_license_or_404(db, license_id)
    return serialize_license(record).bound_devices


@router.post("/{license_id}/unbind-devices", response_model=LicenseCodeRead)
def unbind_license_devices(license_id: int, db: DBSession, _: dict = Depends(require_admin_api)):
    record = get_license_or_404(db, license_id)
    updated = clear_license_devices(db, record)
    return serialize_license(updated)


@router.post("/{license_id}/unbind-device", response_model=LicenseCodeRead)
def unbind_license_device(
    license_id: int,
    payload: LicenseDeviceUnbindRequest,
    db: DBSession,
    _: dict = Depends(require_admin_api),
):
    record = get_license_or_404(db, license_id)
    updated = remove_license_device(db, record, payload.device_fingerprint)
    return serialize_license(updated)


@router.delete("/{license_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_license_code(license_id: int, db: DBSession, _: dict = Depends(require_admin_api)):
    record = get_license_or_404(db, license_id)
    delete_license(db, record)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
