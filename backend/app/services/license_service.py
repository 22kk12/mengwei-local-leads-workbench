from __future__ import annotations

from datetime import datetime, timezone
from urllib import error as urlerror
from urllib import request as urlrequest
import json
import secrets
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    ClientVersionPolicy,
    LICENSE_ROLE_ADMIN,
    LICENSE_ROLE_CLIENT,
    LICENSE_STATUS_ACTIVE,
    LICENSE_STATUS_EXPIRED,
    LICENSE_STATUS_FROZEN,
    LICENSE_STATUS_REVOKED,
    LICENSE_STATUS_UNUSED,
    LicenseCode,
    LicenseLoginEvent,
    utc_now,
)
from app.core.config import Settings, get_settings
from app.schemas.license import (
    AuthVerifyRequest,
    ClientVersionPolicyRead,
    ClientVersionPolicyUpsert,
    LicenseActivationRequest,
    LicenseActivationResponse,
    LicenseCodeCreate,
    LicenseCodeRead,
    LicenseLoginEventRead,
)
from app.services.license_context import save_active_license_context


LICENSE_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def ensure_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def normalize_license_code(raw_code: str) -> str:
    return raw_code.strip().upper()


def mask_license_code(code: str) -> str:
    normalized = normalize_license_code(code)
    if len(normalized) <= 8:
        return normalized
    return f"{normalized[:4]}****{normalized[-4:]}"


def generate_license_code() -> str:
    parts = ["".join(secrets.choice(LICENSE_CODE_ALPHABET) for _ in range(4)) for _ in range(4)]
    return "-".join(parts)


def derive_license_status(record: LicenseCode) -> str:
    if record.status in {LICENSE_STATUS_FROZEN, LICENSE_STATUS_REVOKED}:
        return record.status

    expires_at = ensure_aware(record.expires_at)
    if expires_at and expires_at <= utc_now():
        return LICENSE_STATUS_EXPIRED

    if record.bound_devices:
        return LICENSE_STATUS_ACTIVE

    return LICENSE_STATUS_UNUSED


def sync_license_status(db: Session, record: LicenseCode, *, commit: bool = False) -> LicenseCode:
    normalized_status = derive_license_status(record)
    if record.status != normalized_status:
        record.status = normalized_status
        db.add(record)
        if commit:
            db.commit()
            db.refresh(record)
    return record


def serialize_license(record: LicenseCode) -> LicenseCodeRead:
    bound_devices = [
        {
            "device_fingerprint": device.get("device_fingerprint", ""),
            "device_name": device.get("device_name"),
            "bound_at": ensure_aware(_coerce_datetime(device.get("bound_at"))) or utc_now(),
            "last_seen_at": ensure_aware(_coerce_datetime(device.get("last_seen_at"))) or utc_now(),
        }
        for device in (record.bound_devices or [])
    ]
    return LicenseCodeRead(
        id=record.id,
        code=record.code,
        masked_code=mask_license_code(record.code),
        customer_name=record.customer_name,
        plan_name=record.plan_name,
        role=record.role,
        status=derive_license_status(record),
        expires_at=ensure_aware(record.expires_at),
        max_devices=record.max_devices,
        activated_at=ensure_aware(record.activated_at),
        last_verified_at=ensure_aware(record.last_verified_at),
        bound_device_count=len(bound_devices),
        bound_devices=bound_devices,
        notes=record.notes,
        created_at=ensure_aware(record.created_at) or utc_now(),
        updated_at=ensure_aware(record.updated_at) or utc_now(),
    )


def serialize_version_policy(record: ClientVersionPolicy) -> ClientVersionPolicyRead:
    return ClientVersionPolicyRead(
        id=record.id,
        platform=record.platform,
        current_version=record.current_version,
        minimum_supported_version=record.minimum_supported_version,
        force_upgrade=record.force_upgrade,
        download_url=record.download_url,
        release_notes=record.release_notes,
        created_at=ensure_aware(record.created_at) or utc_now(),
        updated_at=ensure_aware(record.updated_at) or utc_now(),
    )


def serialize_login_event(record: LicenseLoginEvent) -> LicenseLoginEventRead:
    return LicenseLoginEventRead(
        id=record.id,
        license_id=record.license_id,
        license_code=record.license_code,
        customer_name=record.customer_name,
        device_fingerprint=record.device_fingerprint,
        device_name=record.device_name,
        status=record.status,
        reason=record.reason,
        ip_address=record.ip_address,
        created_at=ensure_aware(record.created_at) or utc_now(),
        updated_at=ensure_aware(record.updated_at) or utc_now(),
    )


def create_license(db: Session, payload: LicenseCodeCreate) -> LicenseCode:
    role = normalize_license_role(payload.role)
    code = normalize_license_code(payload.code or generate_license_code())
    record = LicenseCode(
        code=code,
        customer_name=payload.customer_name.strip(),
        plan_name=payload.plan_name.strip() if payload.plan_name else None,
        role=role,
        expires_at=ensure_aware(payload.expires_at),
        max_devices=payload.max_devices,
        notes=payload.notes.strip() if payload.notes else None,
        status=LICENSE_STATUS_UNUSED,
    )
    try:
        db.add(record)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Activation code already exists.",
        ) from exc

    db.refresh(record)
    return record


def list_licenses(db: Session) -> list[LicenseCode]:
    records = list(db.scalars(select(LicenseCode).order_by(LicenseCode.created_at.desc(), LicenseCode.id.desc())))
    changed = False
    for record in records:
        normalized = derive_license_status(record)
        if record.status != normalized:
            record.status = normalized
            db.add(record)
            changed = True
    if changed:
        db.commit()
        for record in records:
            db.refresh(record)
    return records


def get_license_or_404(db: Session, license_id: int) -> LicenseCode:
    record = db.get(LicenseCode, license_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Activation code does not exist.")
    return sync_license_status(db, record, commit=True)


def update_license(db: Session, record: LicenseCode, payload: dict[str, Any]) -> LicenseCode:
    for field_name, value in payload.items():
        if field_name == "expires_at":
            setattr(record, field_name, ensure_aware(value))
        elif field_name == "role" and isinstance(value, str):
            setattr(record, field_name, normalize_license_role(value))
        elif field_name == "customer_name" and isinstance(value, str):
            setattr(record, field_name, value.strip())
        elif field_name == "plan_name" and isinstance(value, str):
            setattr(record, field_name, value.strip())
        elif field_name == "notes" and isinstance(value, str):
            setattr(record, field_name, value.strip())
        elif field_name == "status" and isinstance(value, str):
            setattr(record, field_name, normalize_license_status(value))
        else:
            setattr(record, field_name, value)

    normalized_status = derive_license_status(record)
    if record.status not in {LICENSE_STATUS_FROZEN, LICENSE_STATUS_REVOKED}:
        record.status = normalized_status

    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def revoke_license(db: Session, record: LicenseCode) -> LicenseCode:
    record.status = LICENSE_STATUS_REVOKED
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def rotate_license_code(
    db: Session,
    record: LicenseCode,
    *,
    code: str | None = None,
    clear_devices: bool = True,
) -> LicenseCode:
    record.code = normalize_license_code(code or generate_license_code())
    if clear_devices:
        record.bound_devices = []
        record.activated_at = None
        record.last_verified_at = None
        if record.status != LICENSE_STATUS_REVOKED:
            record.status = LICENSE_STATUS_UNUSED

    try:
        db.add(record)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Activation code already exists.",
        ) from exc

    db.refresh(record)
    return record


def clear_license_devices(db: Session, record: LicenseCode) -> LicenseCode:
    record.bound_devices = []
    record.status = LICENSE_STATUS_UNUSED if record.status != LICENSE_STATUS_REVOKED else LICENSE_STATUS_REVOKED
    record.last_verified_at = None
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def remove_license_device(db: Session, record: LicenseCode, device_fingerprint: str) -> LicenseCode:
    normalized_fingerprint = device_fingerprint.strip()
    old_devices = list(record.bound_devices or [])
    new_devices = [item for item in old_devices if item.get("device_fingerprint") != normalized_fingerprint]
    if len(new_devices) == len(old_devices):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bound device does not exist.")

    record.bound_devices = new_devices
    if not new_devices:
        record.last_verified_at = None
        if record.status != LICENSE_STATUS_REVOKED:
            record.status = LICENSE_STATUS_UNUSED
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def delete_license(db: Session, record: LicenseCode) -> None:
    db.delete(record)
    db.commit()


def activate_license(db: Session, payload: LicenseActivationRequest) -> LicenseActivationResponse:
    return activate_license_code(
        db,
        code=payload.code,
        device_fingerprint=payload.device_fingerprint,
        device_name=payload.device_name,
    )


def verify_license_device(db: Session, payload: AuthVerifyRequest) -> LicenseActivationResponse:
    settings = get_settings()
    if settings.license_auth_mode == "remote":
        return verify_remote_license_device(db, payload, settings)

    return activate_license_code(
        db,
        code=payload.license_code,
        device_fingerprint=payload.device_id,
        device_name=payload.device_name,
    )


def activate_license_code(
    db: Session,
    *,
    code: str,
    device_fingerprint: str,
    device_name: str | None,
    persist_local_context: bool = True,
) -> LicenseActivationResponse:
    code = normalize_license_code(code)
    record = db.scalar(select(LicenseCode).where(LicenseCode.code == code))
    if record is None:
        record_login_event(
            db,
            license_id=None,
            license_code=code,
            customer_name="",
            device_fingerprint=device_fingerprint,
            device_name=device_name,
            status="not_found",
            reason="license code not found",
        )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="激活码不存在或已失效")

    sync_license_status(db, record, commit=True)
    if record.status == LICENSE_STATUS_FROZEN:
        _record_blocked_login(db, record, device_fingerprint, device_name, "license frozen")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该激活码已被冻结，请联系管理员")
    if record.status == LICENSE_STATUS_REVOKED:
        _record_blocked_login(db, record, device_fingerprint, device_name, "license revoked")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该激活码已作废，请联系管理员")
    if record.status == LICENSE_STATUS_EXPIRED:
        _record_blocked_login(db, record, device_fingerprint, device_name, "license expired")
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="该激活码已过期，请续费后再使用")

    now = utc_now()
    bound_devices = list(record.bound_devices or [])
    matched = next(
        (item for item in bound_devices if item.get("device_fingerprint") == device_fingerprint),
        None,
    )
    normalized_device_name = device_name.strip() if device_name else None

    if matched is None:
        if bound_devices:
            _record_blocked_login(db, record, device_fingerprint, device_name, "different device attempted login")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="该激活码已绑定其他设备，请联系管理员解绑设备",
            )
        bound_devices.append(
            {
                "device_fingerprint": device_fingerprint,
                "device_name": normalized_device_name,
                "bound_at": now.isoformat(),
                "last_seen_at": now.isoformat(),
            }
        )
    else:
        matched["device_name"] = normalized_device_name or matched.get("device_name")
        matched["last_seen_at"] = now.isoformat()

    record.bound_devices = bound_devices
    record.activated_at = record.activated_at or now
    record.last_verified_at = now
    record.status = LICENSE_STATUS_ACTIVE
    db.add(record)
    db.commit()
    db.refresh(record)
    record_login_event(
        db,
        license_id=record.id,
        license_code=record.code,
        customer_name=record.customer_name,
        device_fingerprint=device_fingerprint,
        device_name=normalized_device_name,
        status="success",
        reason="verified",
    )

    if persist_local_context:
        from app.db.session import ensure_license_database

        ensure_license_database(record.id)
        save_active_license_context(
            license_id=record.id,
            masked_code=mask_license_code(record.code),
            customer_name=record.customer_name,
            role=record.role,
        )

    return LicenseActivationResponse(
        license_id=record.id,
        masked_code=mask_license_code(record.code),
        customer_name=record.customer_name,
        plan_name=record.plan_name,
        role=record.role,
        status=record.status,
        expires_at=ensure_aware(record.expires_at),
        max_devices=record.max_devices,
        bound_device_count=len(record.bound_devices or []),
        device_fingerprint=device_fingerprint,
        device_name=normalized_device_name,
        activated_at=ensure_aware(record.activated_at) or now,
        message="Activated.",
    )


def verify_remote_license_device(
    db: Session,
    payload: AuthVerifyRequest,
    settings: Settings | None = None,
) -> LicenseActivationResponse:
    runtime_settings = settings or get_settings()
    remote_payload = _request_remote_json(
        "POST",
        runtime_settings,
        "/api/v1/public/auth/verify",
        payload=payload.model_dump(),
    )
    response = LicenseActivationResponse.model_validate(remote_payload)
    _mirror_remote_license_to_local(db, payload, response)
    save_active_license_context(
        license_id=response.license_id,
        masked_code=response.masked_code,
        customer_name=response.customer_name,
        role=response.role,
    )
    return response


def get_remote_version_policy(settings: Settings | None = None, *, platform: str = "desktop") -> dict[str, Any]:
    runtime_settings = settings or get_settings()
    query_platform = platform.strip() or "desktop"
    return _request_remote_json(
        "GET",
        runtime_settings,
        f"/api/v1/public/version-policy?platform={query_platform}",
    )


def get_remote_runtime_policy(settings: Settings | None = None) -> dict[str, Any]:
    runtime_settings = settings or get_settings()
    return _request_remote_json("GET", runtime_settings, "/api/v1/public/runtime-policy")


def _request_remote_json(
    method: str,
    settings: Settings,
    path: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    base_url = settings.license_server_base_url.strip().rstrip("/")
    if not base_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="正式授权服务器未配置，请联系管理员配置 LICENSE_SERVER_BASE_URL。",
        )

    if not base_url.startswith(("http://", "https://")):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="正式授权服务器地址格式不正确。",
        )

    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    request = urlrequest.Request(f"{base_url}{path}", data=body, headers=headers, method=method)
    try:
        with urlrequest.urlopen(request, timeout=settings.license_server_timeout_seconds) as response:
            raw_body = response.read().decode("utf-8")
    except urlerror.HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        detail = _extract_remote_error_detail(error_body) or "远程授权失败，请检查激活码或联系管理员。"
        raise HTTPException(status_code=exc.code, detail=detail) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="连接正式授权服务器失败，请检查网络或稍后重试。",
        ) from exc

    try:
        data = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="正式授权服务器返回格式异常。",
        ) from exc

    if not isinstance(data, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="正式授权服务器返回格式异常。",
        )
    return data


def _extract_remote_error_detail(raw_body: str) -> str | None:
    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        return None

    if not isinstance(payload, dict):
        return None
    detail = payload.get("detail")
    if isinstance(detail, str) and detail.strip():
        return detail.strip()
    return None


def _mirror_remote_license_to_local(
    db: Session,
    request_payload: AuthVerifyRequest,
    response: LicenseActivationResponse,
) -> LicenseCode:
    record = db.get(LicenseCode, response.license_id)
    now = ensure_aware(response.activated_at) or utc_now()
    local_code = f"REMOTE-{response.license_id}"
    bound_devices = [
        {
            "device_fingerprint": response.device_fingerprint,
            "device_name": response.device_name,
            "bound_at": now.isoformat(),
            "last_seen_at": utc_now().isoformat(),
        }
    ]

    if record is None:
        record = LicenseCode(
            id=response.license_id,
            code=local_code,
            customer_name=response.customer_name,
            plan_name=response.plan_name,
            role=response.role,
            status=response.status,
            expires_at=ensure_aware(response.expires_at),
            max_devices=response.max_devices,
            activated_at=now,
            last_verified_at=utc_now(),
            bound_devices=bound_devices,
            notes=f"Remote auth mirror for {mask_license_code(request_payload.license_code)}",
        )
    else:
        record.code = record.code or local_code
        if record.code.startswith("REMOTE-"):
            record.code = local_code
        record.customer_name = response.customer_name
        record.plan_name = response.plan_name
        record.role = response.role
        record.status = response.status
        record.expires_at = ensure_aware(response.expires_at)
        record.max_devices = response.max_devices
        record.activated_at = record.activated_at or now
        record.last_verified_at = utc_now()
        record.bound_devices = bound_devices

    db.add(record)
    db.commit()
    db.refresh(record)

    return record


def record_login_event(
    db: Session,
    *,
    license_id: int | None,
    license_code: str,
    customer_name: str,
    device_fingerprint: str,
    device_name: str | None,
    status: str,
    reason: str,
    ip_address: str | None = None,
) -> LicenseLoginEvent:
    event = LicenseLoginEvent(
        license_id=license_id,
        license_code=normalize_license_code(license_code) if license_code else "",
        customer_name=customer_name,
        device_fingerprint=device_fingerprint.strip(),
        device_name=device_name.strip() if device_name else None,
        status=status,
        reason=reason,
        ip_address=ip_address,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def list_login_events(db: Session, *, limit: int = 100, status_filter: str | None = None) -> list[LicenseLoginEvent]:
    statement = select(LicenseLoginEvent).order_by(LicenseLoginEvent.created_at.desc(), LicenseLoginEvent.id.desc())
    if status_filter:
        statement = statement.where(LicenseLoginEvent.status == status_filter)
    return list(db.scalars(statement.limit(max(1, min(limit, 500)))))


def get_version_policy(db: Session, *, platform: str = "desktop") -> ClientVersionPolicy:
    normalized_platform = platform.strip() or "desktop"
    record = db.scalar(select(ClientVersionPolicy).where(ClientVersionPolicy.platform == normalized_platform))
    if record is not None:
        return record

    record = ClientVersionPolicy(platform=normalized_platform)
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def upsert_version_policy(db: Session, payload: ClientVersionPolicyUpsert) -> ClientVersionPolicy:
    record = get_version_policy(db, platform=payload.platform)
    record.current_version = payload.current_version.strip()
    record.minimum_supported_version = payload.minimum_supported_version.strip()
    record.force_upgrade = payload.force_upgrade
    record.download_url = payload.download_url.strip()
    record.release_notes = payload.release_notes.strip()
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def normalize_license_role(raw_role: str | None) -> str:
    normalized = (raw_role or LICENSE_ROLE_CLIENT).strip().lower()
    if normalized not in {LICENSE_ROLE_CLIENT, LICENSE_ROLE_ADMIN}:
        return LICENSE_ROLE_CLIENT
    return normalized


def normalize_license_status(raw_status: str | None) -> str:
    normalized = (raw_status or LICENSE_STATUS_UNUSED).strip().lower()
    allowed_statuses = {
        LICENSE_STATUS_UNUSED,
        LICENSE_STATUS_ACTIVE,
        LICENSE_STATUS_EXPIRED,
        LICENSE_STATUS_FROZEN,
        LICENSE_STATUS_REVOKED,
    }
    if normalized not in allowed_statuses:
        return LICENSE_STATUS_UNUSED
    return normalized


def _record_blocked_login(
    db: Session,
    record: LicenseCode,
    device_fingerprint: str,
    device_name: str | None,
    reason: str,
) -> None:
    record_login_event(
        db,
        license_id=record.id,
        license_code=record.code,
        customer_name=record.customer_name,
        device_fingerprint=device_fingerprint,
        device_name=device_name,
        status="blocked",
        reason=reason,
    )


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return None
    return None
