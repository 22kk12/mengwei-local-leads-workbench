from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import APP_RUNTIME_DIR


ACTIVE_LICENSE_CONTEXT_PATH = APP_RUNTIME_DIR / "active_license.json"


def _read_context_file() -> dict[str, Any] | None:
    path = Path(ACTIVE_LICENSE_CONTEXT_PATH)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def save_active_license_context(
    *,
    license_id: int,
    masked_code: str,
    customer_name: str,
    role: str,
) -> None:
    payload = {
        "license_id": int(license_id),
        "masked_code": masked_code,
        "customer_name": customer_name,
        "role": role,
    }
    ACTIVE_LICENSE_CONTEXT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clear_active_license_context() -> None:
    try:
        ACTIVE_LICENSE_CONTEXT_PATH.unlink(missing_ok=True)
    except OSError:
        return


def get_active_license_id() -> int | None:
    payload = _read_context_file()
    if not payload:
        return None
    raw_license_id = payload.get("license_id")
    try:
        return int(raw_license_id)
    except (TypeError, ValueError):
        return None


def get_active_license_context() -> dict[str, Any] | None:
    payload = _read_context_file()
    if not payload:
        return None
    license_id = get_active_license_id()
    if license_id is None:
        return None
    return {
        "license_id": license_id,
        "masked_code": str(payload.get("masked_code") or ""),
        "customer_name": str(payload.get("customer_name") or ""),
        "role": str(payload.get("role") or ""),
    }
