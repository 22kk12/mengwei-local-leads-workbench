import re
from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import LicenseCode
from app.services.license_context import get_active_license_id


DBSession = Annotated[Session, Depends(get_db)]


def parse_license_header(value: str | int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value

    raw_value = str(value).strip()
    if not raw_value:
        return None
    if raw_value.isdigit():
        return int(raw_value)

    legacy_match = re.fullmatch(r"license[_-](\d+)", raw_value, flags=re.IGNORECASE)
    if legacy_match:
        return int(legacy_match.group(1))

    return None


def get_optional_current_license(
    db: DBSession,
    x_license_id: Annotated[str | None, Header(alias="X-License-Id")] = None,
) -> LicenseCode | None:
    resolved_license_id = parse_license_header(x_license_id) or get_active_license_id()
    if resolved_license_id is None:
        return None
    return db.get(LicenseCode, resolved_license_id)


OptionalCurrentLicense = Annotated[LicenseCode | None, Depends(get_optional_current_license)]
