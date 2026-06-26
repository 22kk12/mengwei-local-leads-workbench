from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks

from app.api.deps import DBSession, OptionalCurrentLicense
from app.api.v1.routes.accounts import _schedule_warmup_job, get_account_warmup_status
from app.schemas.account_warmup import AccountWarmupStartRequest, AccountWarmupStartResponse
from app.schemas.account_warmup import AccountWarmupStatusResponse


router = APIRouter(prefix="/warmup", tags=["warmup"])


@router.post("/start", response_model=AccountWarmupStartResponse)
def start_warmup_plan(
    payload: AccountWarmupStartRequest,
    background_tasks: BackgroundTasks,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountWarmupStartResponse:
    """Alias route for the upgraded warmup planning panel."""

    return _schedule_warmup_job(
        payload,
        background_tasks,
        db,
        current_license_id=current_license.id if current_license else None,
    )


@router.get("/status", response_model=AccountWarmupStatusResponse)
def get_warmup_plan_status(
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountWarmupStatusResponse:
    """Formal v1 warmup status route; `/api/accounts/warmup/status` remains legacy-only."""

    return get_account_warmup_status(db, current_license)
