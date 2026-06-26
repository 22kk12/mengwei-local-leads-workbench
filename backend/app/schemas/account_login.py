from __future__ import annotations

from pydantic import BaseModel, Field


class AccountLoginHijackRequest(BaseModel):
    platform: str = Field(min_length=1, max_length=32)


class AccountLoginHijackResponse(BaseModel):
    account_id: int
    platform: str
    message: str


class AccountEnvironmentLaunchResponse(BaseModel):
    account_id: int
    platform: str
    message: str


class AccountAuthRefreshResponse(BaseModel):
    account_id: int
    platform: str
    auth_status: str
    probe_status: str
    message: str


class AccountAuthBatchRefreshRequest(BaseModel):
    account_ids: list[int] | None = None


class AccountAuthBatchRefreshResponse(BaseModel):
    checked_count: int
    connected_count: int
    login_failed_count: int
    check_timeout_count: int
    items: list[AccountAuthRefreshResponse]
