from fastapi import APIRouter, Query, Response, status

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import LocalLead
from app.schemas.local_lead import LocalLeadCreate, LocalLeadRead, LocalLeadUpdate
from app.services.crud import delete_record, get_record_or_404, list_records, persist_record, update_record


router = APIRouter(prefix="/local-leads", tags=["local-leads"])


@router.get("", response_model=list[LocalLeadRead])
def list_local_leads(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    account_id: int | None = None,
    conversion_status: str | None = None,
):
    return list_records(
        db,
        LocalLead,
        filters={
            "license_id": current_license.id if current_license else None,
            "account_id": account_id,
            "conversion_status": conversion_status,
        },
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=LocalLeadRead, status_code=status.HTTP_201_CREATED)
def create_local_lead(payload: LocalLeadCreate, db: DBSession, current_license: OptionalCurrentLicense):
    return persist_record(
        db,
        LocalLead(
            license_id=current_license.id if current_license else None,
            **payload.model_dump(),
        ),
    )


@router.get("/{lead_id}", response_model=LocalLeadRead)
def get_local_lead(lead_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    return get_record_or_404(
        db,
        LocalLead,
        lead_id,
        license_id=current_license.id if current_license else None,
    )


@router.patch("/{lead_id}", response_model=LocalLeadRead)
def patch_local_lead(lead_id: int, payload: LocalLeadUpdate, db: DBSession, current_license: OptionalCurrentLicense):
    lead = get_record_or_404(
        db,
        LocalLead,
        lead_id,
        license_id=current_license.id if current_license else None,
    )
    return update_record(db, lead, payload.model_dump(exclude_unset=True))


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_local_lead(lead_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    delete_record(
        db,
        get_record_or_404(
            db,
            LocalLead,
            lead_id,
            license_id=current_license.id if current_license else None,
        ),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
