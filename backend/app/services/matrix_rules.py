from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


ACCOUNT_LEVEL_NEW = "new_account"
ACCOUNT_LEVEL_NORMAL = "normal_account"
ACCOUNT_LEVEL_MAIN = "main_account"
ACCOUNT_LEVEL_RISK = "risk_account"

VALID_ACCOUNT_LEVELS = {
    ACCOUNT_LEVEL_NEW,
    ACCOUNT_LEVEL_NORMAL,
    ACCOUNT_LEVEL_MAIN,
    ACCOUNT_LEVEL_RISK,
}


@dataclass(frozen=True, slots=True)
class AccountPublishPolicy:
    account_level: str
    daily_publish_limit: int
    min_publish_interval_minutes: int
    cooldown_until: datetime | None


def get_account_config(account: Any) -> dict[str, Any]:
    raw_config = getattr(account, "persona_config", None)
    return raw_config if isinstance(raw_config, dict) else {}


def get_account_level(account: Any) -> str:
    config = get_account_config(account)
    level = str(config.get("account_level") or config.get("level") or ACCOUNT_LEVEL_NORMAL).strip()
    return level if level in VALID_ACCOUNT_LEVELS else ACCOUNT_LEVEL_NORMAL


def is_risk_account(account: Any) -> bool:
    return get_account_level(account) == ACCOUNT_LEVEL_RISK


def get_account_cooldown_until(account: Any) -> datetime | None:
    raw_value = str(get_account_config(account).get("cooldown_until") or "").strip()
    if not raw_value:
        return None
    try:
        parsed = datetime.fromisoformat(raw_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def resolve_account_publish_policy(account: Any, rules: Any) -> AccountPublishPolicy:
    level = get_account_level(account)
    if level == ACCOUNT_LEVEL_NEW:
        daily_limit = int(getattr(rules, "new_account_daily_publish_limit", 1))
        min_interval = int(getattr(rules, "new_account_min_publish_interval_minutes", 360))
    elif level == ACCOUNT_LEVEL_MAIN:
        daily_limit = int(getattr(rules, "main_account_daily_publish_limit", 3))
        min_interval = int(getattr(rules, "main_account_min_publish_interval_minutes", 180))
    elif level == ACCOUNT_LEVEL_RISK:
        daily_limit = 0
        min_interval = int(getattr(rules, "risk_cooldown_minutes", 720))
    else:
        daily_limit = int(getattr(rules, "daily_publish_limit_per_account", getattr(rules, "daily_account_limit", 2)))
        min_interval = int(getattr(rules, "min_publish_interval_minutes", 240))

    return AccountPublishPolicy(
        account_level=level,
        daily_publish_limit=max(0, daily_limit),
        min_publish_interval_minutes=max(0, min_interval),
        cooldown_until=get_account_cooldown_until(account),
    )
