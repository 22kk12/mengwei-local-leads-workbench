from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ORMSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class TimestampedSchema(ORMSchema):
    id: int
    created_at: datetime
    updated_at: datetime
