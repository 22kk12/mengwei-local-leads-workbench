from __future__ import annotations

from pydantic import BaseModel


class RuntimeModeRead(BaseModel):
    version_type: str
    environment_type: str
    environment_label: str
    auth_mode: str
    authorization_status: str
    build_profile: str
    server_role: str
    admin_web_enabled: bool
    version_label: str


class ActiveLicenseContextRead(BaseModel):
    license_id: int | None = None
    masked_code: str = ""
    customer_name: str = ""
    role: str = ""
    has_context: bool = False
