from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.core.config import get_settings
from app.models import SocialAccount
from app.platform_capabilities import is_supported_account_platform, normalize_platform
from app.schemas.social_account import SocialAccountCreate, SocialAccountRead, SocialAccountUpdate
from app.services.crud import delete_record, get_record_or_404, list_records, persist_record, update_record


router = APIRouter(prefix="/social-accounts", tags=["social-accounts"])


@router.get("", response_model=list[SocialAccountRead])
def list_social_accounts(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    merchant_id: int | None = None,
    target_city: str | None = None,
    area_keyword: str | None = None,
    platform: str | None = None,
):
    return list_records(
        db,
        SocialAccount,
        filters={
            "license_id": current_license.id if current_license else None,
            "merchant_id": merchant_id,
            "target_city": target_city,
            "area_keyword": area_keyword,
            "platform": platform,
        },
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=SocialAccountRead, status_code=status.HTTP_201_CREATED)
def create_social_account(payload: SocialAccountCreate, db: DBSession, current_license: OptionalCurrentLicense):
    settings = get_settings()
    if settings.license_auth_mode == "remote" and current_license is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="授权上下文异常：请重新输入激活码进入系统后再添加账号。",
        )
    if not payload.target_city.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_city is required")
    normalized_platform = normalize_platform(payload.platform)
    if not is_supported_account_platform(normalized_platform):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported account platform for commercial runtime: {payload.platform}",
        )
    payload_data = payload.model_dump()
    payload_data["platform"] = normalized_platform
    payload_data["target_city"] = payload.target_city.strip()
    payload_data["area_keyword"] = (payload.area_keyword or "").strip() or None
    existing_draft = _find_existing_hijack_draft(
        db,
        license_id=current_license.id if current_license else None,
        platform=normalized_platform,
        target_city=payload_data["target_city"],
        persona_config=payload_data.get("persona_config"),
    )
    if existing_draft is not None:
        return existing_draft
    return persist_record(
        db,
        SocialAccount(
            license_id=current_license.id if current_license else None,
            **payload_data,
        ),
    )


def _find_existing_hijack_draft(
    db: DBSession,
    *,
    license_id: int | None,
    platform: str,
    target_city: str,
    persona_config: dict | None,
) -> SocialAccount | None:
    role_identity = str((persona_config or {}).get("role_identity") or "").strip()
    if not role_identity:
        return None

    statement = (
        select(SocialAccount)
        .where(SocialAccount.platform == platform)
        .where(SocialAccount.target_city == target_city)
        .where(SocialAccount.auth_status.in_(("pending", "login_failed", "check_timeout")))
        .order_by(SocialAccount.id.asc())
    )
    if license_id is None:
        statement = statement.where(SocialAccount.license_id.is_(None))
    else:
        statement = statement.where(SocialAccount.license_id == license_id)

    for account in db.scalars(statement):
        account_persona = account.persona_config if isinstance(account.persona_config, dict) else {}
        if str(account_persona.get("role_identity") or "").strip() == role_identity:
            return account
    return None


@router.get("/{account_id}", response_model=SocialAccountRead)
def get_social_account(account_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    return get_record_or_404(
        db,
        SocialAccount,
        account_id,
        license_id=current_license.id if current_license else None,
    )


@router.patch("/{account_id}", response_model=SocialAccountRead)
def patch_social_account(account_id: int, payload: SocialAccountUpdate, db: DBSession, current_license: OptionalCurrentLicense):
    account = get_record_or_404(
        db,
        SocialAccount,
        account_id,
        license_id=current_license.id if current_license else None,
    )
    update_data = payload.model_dump(exclude_unset=True)
    if "platform" in update_data:
        normalized_platform = normalize_platform(update_data["platform"])
        if not is_supported_account_platform(normalized_platform):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported account platform for commercial runtime: {update_data['platform']}",
            )
        update_data["platform"] = normalized_platform
    if "persona_config" in update_data and isinstance(update_data["persona_config"], dict):
        current_persona = account.persona_config if isinstance(account.persona_config, dict) else {}
        update_data["persona_config"] = {**current_persona, **update_data["persona_config"]}
    return update_record(db, account, update_data)


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_social_account(account_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    delete_record(
        db,
        get_record_or_404(
            db,
            SocialAccount,
            account_id,
            license_id=current_license.id if current_license else None,
        ),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
