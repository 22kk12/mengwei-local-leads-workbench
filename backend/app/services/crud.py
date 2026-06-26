from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


def apply_filters(query: Select, model, filters: dict[str, Any]) -> Select:
    for field_name, value in filters.items():
        if value is not None:
            query = query.where(getattr(model, field_name) == value)
    return query


def list_records(db: Session, model, *, filters: dict[str, Any] | None = None, skip: int = 0, limit: int = 100):
    query = select(model).order_by(model.id)
    if filters:
        query = apply_filters(query, model, filters)
    return list(db.scalars(query.offset(skip).limit(limit)))


def get_record_or_404(db: Session, model, record_id: int, *, license_id: int | None = None):
    query = select(model).where(model.id == record_id)
    if license_id is not None and hasattr(model, "license_id"):
        query = query.where(getattr(model, "license_id") == license_id)
    record = db.scalar(query)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{model.__name__} {record_id} not found")
    return record


def persist_record(db: Session, record):
    try:
        db.add(record)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc.orig)) from exc
    db.refresh(record)
    return record


def update_record(db: Session, record, payload: dict[str, Any]):
    for field_name, value in payload.items():
        setattr(record, field_name, value)
    return persist_record(db, record)


def delete_record(db: Session, record) -> None:
    db.delete(record)
    db.commit()
