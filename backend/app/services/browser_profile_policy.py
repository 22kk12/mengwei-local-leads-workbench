from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import re
from typing import Any

from app.services.matrix_rules import ACCOUNT_LEVEL_RISK, get_account_config, get_account_level, get_account_cooldown_until

DEFAULT_LOCALE = "zh-CN"
DEFAULT_TIMEZONE_ID = "Asia/Shanghai"
DEFAULT_VIEWPORT = {"width": 1440, "height": 900}
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36"
)
PROFILE_POLICY_MARKER = "PROFILE_POLICY.json"
MANUAL_INTERVENTION_AUTH_STATUSES = {"login_failed", "cooldown", "frozen", "revoked"}


@dataclass(frozen=True, slots=True)
class BrowserProfilePolicy:
    account_id: int
    profile_key: str
    platform: str | None
    locale: str
    timezone_id: str
    viewport: dict[str, int]
    user_agent: str
    account_level: str
    auth_status: str | None
    cooldown_until: str | None
    cooldown_reason: str | None
    launch_allowed: bool
    manual_intervention_required: bool
    block_reason: str | None

    def to_marker_payload(self, *, updated_at: datetime | None = None) -> dict[str, Any]:
        payload = asdict(self)
        stamp = updated_at or datetime.now(timezone.utc)
        payload["updated_at"] = stamp.isoformat().replace("+00:00", "Z")
        payload["reset_policy"] = "preserve_login_state_by_default"
        return payload


class BrowserProfileRiskBlockedError(RuntimeError):
    """Raised when a profile launch is blocked by account risk policy."""


def build_browser_profile_policy(
    account_id: int,
    *,
    platform: str | None = None,
    account: Any | None = None,
    profile_key: str | None = None,
    now: datetime | None = None,
) -> BrowserProfilePolicy:
    current_time = now or datetime.now(timezone.utc)
    resolved_platform = _resolve_platform(platform, account)
    account_level = get_account_level(account) if account is not None else "normal_account"
    auth_status = _resolve_auth_status(account)
    cooldown_until_dt = get_account_cooldown_until(account) if account is not None else None
    cooldown_reason = _resolve_cooldown_reason(account)

    block_reasons: list[str] = []
    if account_level == ACCOUNT_LEVEL_RISK:
        block_reasons.append("risk_account")
    if cooldown_until_dt is not None and cooldown_until_dt > current_time:
        block_reasons.append("account_cooldown")
    if auth_status in {"frozen", "revoked"}:
        block_reasons.append(f"auth_status:{auth_status}")

    manual_required = bool(block_reasons) or auth_status in MANUAL_INTERVENTION_AUTH_STATUSES
    block_reason = ",".join(block_reasons) if block_reasons else None

    return BrowserProfilePolicy(
        account_id=account_id,
        profile_key=_resolve_profile_key(account_id, profile_key),
        platform=resolved_platform,
        locale=DEFAULT_LOCALE,
        timezone_id=DEFAULT_TIMEZONE_ID,
        viewport=dict(DEFAULT_VIEWPORT),
        user_agent=DEFAULT_USER_AGENT,
        account_level=account_level,
        auth_status=auth_status,
        cooldown_until=_format_datetime(cooldown_until_dt),
        cooldown_reason=cooldown_reason,
        launch_allowed=block_reason is None,
        manual_intervention_required=manual_required,
        block_reason=block_reason,
    )


def assert_profile_launch_allowed(policy: BrowserProfilePolicy) -> None:
    if policy.launch_allowed:
        return
    reason = policy.block_reason or "manual_intervention_required"
    raise BrowserProfileRiskBlockedError(
        f"Browser profile launch blocked for account {policy.account_id}: {reason}"
    )


def _resolve_platform(platform: str | None, account: Any | None) -> str | None:
    raw_platform = platform or getattr(account, "platform", None)
    value = str(raw_platform or "").strip()
    return value or None


def _resolve_profile_key(account_id: int, profile_key: str | None) -> str:
    value = str(profile_key or f"account_{account_id}").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value):
        raise ValueError("profile_key must contain only letters, numbers, underscores, or hyphens")
    return value


def _resolve_auth_status(account: Any | None) -> str | None:
    if account is None:
        return None
    status = str(getattr(account, "effective_auth_status", None) or getattr(account, "auth_status", "") or "").strip()
    return status or None


def _resolve_cooldown_reason(account: Any | None) -> str | None:
    if account is None:
        return None
    reason = getattr(account, "auth_cooldown_reason", None)
    if reason:
        return str(reason)
    config = get_account_config(account)
    raw_reason = str(config.get("cooldown_reason") or "").strip()
    return raw_reason or None


def _format_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
