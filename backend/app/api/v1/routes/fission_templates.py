from fastapi import APIRouter, Query, Response, status

from app.api.deps import DBSession, OptionalCurrentLicense
from app.models import FissionTemplate
from app.schemas.fission_template import FissionTemplateCreate, FissionTemplateRead, FissionTemplateUpdate
from app.services.crud import delete_record, get_record_or_404, list_records, persist_record, update_record


router = APIRouter(prefix="/fission-templates", tags=["fission-templates"])


@router.get("", response_model=list[FissionTemplateRead])
def list_fission_templates(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    skip: int = 0,
    limit: int = Query(default=100, ge=1, le=500),
    account_id: int | None = None,
    is_active: bool | None = None,
):
    return list_records(
        db,
        FissionTemplate,
        filters={
            "license_id": current_license.id if current_license else None,
            "account_id": account_id,
            "is_active": is_active,
        },
        skip=skip,
        limit=limit,
    )


@router.post("", response_model=FissionTemplateRead, status_code=status.HTTP_201_CREATED)
def create_fission_template(payload: FissionTemplateCreate, db: DBSession, current_license: OptionalCurrentLicense):
    return persist_record(
        db,
        FissionTemplate(
            license_id=current_license.id if current_license else None,
            **payload.model_dump(),
        ),
    )


@router.get("/{template_id}", response_model=FissionTemplateRead)
def get_fission_template(template_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    return get_record_or_404(
        db,
        FissionTemplate,
        template_id,
        license_id=current_license.id if current_license else None,
    )


@router.patch("/{template_id}", response_model=FissionTemplateRead)
def patch_fission_template(
    template_id: int,
    payload: FissionTemplateUpdate,
    db: DBSession,
    current_license: OptionalCurrentLicense,
):
    template = get_record_or_404(
        db,
        FissionTemplate,
        template_id,
        license_id=current_license.id if current_license else None,
    )
    return update_record(db, template, payload.model_dump(exclude_unset=True))


@router.delete("/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_fission_template(template_id: int, db: DBSession, current_license: OptionalCurrentLicense):
    delete_record(
        db,
        get_record_or_404(
            db,
            FissionTemplate,
            template_id,
            license_id=current_license.id if current_license else None,
        ),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
