from fastapi import APIRouter, Query, Response, status

from app.api.deps import DBSession
from app.models import Merchant
from app.schemas.merchant import MerchantCreate, MerchantRead, MerchantUpdate
from app.services.crud import delete_record, get_record_or_404, list_records, persist_record, update_record


router = APIRouter(prefix="/merchants", tags=["merchants"])


@router.get("", response_model=list[MerchantRead])
def list_merchants(db: DBSession, skip: int = 0, limit: int = Query(default=100, ge=1, le=500), status_filter: str | None = None):
    return list_records(db, Merchant, filters={"status": status_filter}, skip=skip, limit=limit)


@router.post("", response_model=MerchantRead, status_code=status.HTTP_201_CREATED)
def create_merchant(payload: MerchantCreate, db: DBSession):
    return persist_record(db, Merchant(**payload.model_dump()))


@router.get("/{merchant_id}", response_model=MerchantRead)
def get_merchant(merchant_id: int, db: DBSession):
    return get_record_or_404(db, Merchant, merchant_id)


@router.patch("/{merchant_id}", response_model=MerchantRead)
def patch_merchant(merchant_id: int, payload: MerchantUpdate, db: DBSession):
    merchant = get_record_or_404(db, Merchant, merchant_id)
    return update_record(db, merchant, payload.model_dump(exclude_unset=True))


@router.delete("/{merchant_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_merchant(merchant_id: int, db: DBSession):
    delete_record(db, get_record_or_404(db, Merchant, merchant_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
