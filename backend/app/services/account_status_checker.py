from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy.orm import Session

from app.models import SocialAccount
from app.platform_capabilities import normalize_platform
from app.publisher import BrowserManager, DouyinPlaywrightPublisher, WeChatChannelsWebPublisher, XiaohongshuLoginPublisher
from app.publisher.auth_probe import AuthProbeResult, AuthProbeStatus


logger = logging.getLogger(__name__)


class AuthProbePublisher(Protocol):
    async def healthcheck(self) -> bool: ...


@dataclass(frozen=True)
class AccountAuthRefreshResult:
    account_id: int
    platform: str
    auth_status: str
    probe_status: AuthProbeStatus
    message: str


async def refresh_account_auth_status(
    account: SocialAccount,
    db: Session,
    *,
    browser_manager: BrowserManager | None = None,
) -> AccountAuthRefreshResult:
    """Refresh persisted auth status from the account's persistent browser profile."""

    platform = normalize_platform(account.platform)
    probe_result = await probe_account_auth_state(account, browser_manager=browser_manager)
    now = datetime.now(timezone.utc)
    previous_status = account.auth_status

    if probe_result.is_connected:
        account.auth_status = "connected"
        account.last_active_at = now
        account.last_synced_at = now
        persona_config = dict(account.persona_config or {})
        persona_config.pop("cooldown_until", None)
        persona_config.pop("cooldown_reason", None)
        account.persona_config = persona_config
        message = "真实登录状态已确认在线，账号状态已同步。"
    elif probe_result.is_conclusive_failure:
        account.auth_status = "login_failed"
        account.last_synced_at = now
        message = "真实页面已确认进入登录态，账号需要重新授权。"
    else:
        account.auth_status = "check_timeout"
        message = "状态探针超时，已标记为需复查；未确认在线前不再显示绿灯。"
        account.last_synced_at = now

    db.commit()
    db.refresh(account)
    logger.info(
        "Account auth status refreshed account=%s platform=%s previous=%s current=%s probe=%s reason=%s",
        account.id,
        platform,
        previous_status,
        account.auth_status,
        probe_result.status,
        probe_result.reason,
    )
    return AccountAuthRefreshResult(
        account_id=account.id,
        platform=platform,
        auth_status=account.auth_status,
        probe_status=probe_result.status,
        message=message,
    )


async def probe_account_auth_state(
    account: SocialAccount,
    *,
    browser_manager: BrowserManager | None = None,
) -> AuthProbeResult:
    publisher = _build_probe_publisher(account, browser_manager=browser_manager)
    probe_method = getattr(publisher, "probe_auth_state", None)
    if callable(probe_method):
        try:
            return await probe_method()
        except TimeoutError as exc:
            logger.warning("Account auth probe timed out account=%s platform=%s: %s", account.id, account.platform, exc)
            return AuthProbeResult.check_timeout(str(exc))
        except RuntimeError as exc:
            logger.warning("Account auth probe failed account=%s platform=%s: %s", account.id, account.platform, exc)
            return AuthProbeResult.check_timeout(str(exc))
        except Exception as exc:
            logger.exception(
                "Account auth probe crashed account=%s platform=%s",
                account.id,
                account.platform,
            )
            return AuthProbeResult.check_timeout(f"auth probe crashed: {exc}")

    try:
        is_healthy = await publisher.healthcheck()
    except TimeoutError as exc:
        logger.warning("Account auth probe timed out account=%s platform=%s: %s", account.id, account.platform, exc)
        return AuthProbeResult.check_timeout(str(exc))
    except RuntimeError as exc:
        logger.warning("Account auth probe failed account=%s platform=%s: %s", account.id, account.platform, exc)
        return AuthProbeResult.check_timeout(str(exc))
    except Exception as exc:
        logger.exception(
            "Account auth healthcheck crashed account=%s platform=%s",
            account.id,
            account.platform,
        )
        return AuthProbeResult.check_timeout(f"auth healthcheck crashed: {exc}")

    if is_healthy:
        return AuthProbeResult.connected()
    return AuthProbeResult.login_failed()


def _build_probe_publisher(
    account: SocialAccount,
    *,
    browser_manager: BrowserManager | None = None,
) -> AuthProbePublisher:
    platform = normalize_platform(account.platform)
    if platform == "douyin":
        return DouyinPlaywrightPublisher(account, browser_manager=browser_manager)
    if platform == "wechat_channels_web":
        return WeChatChannelsWebPublisher(account, browser_manager=browser_manager)
    if platform == "xiaohongshu":
        return XiaohongshuLoginPublisher(account, browser_manager=browser_manager)
    raise RuntimeError(f"Unsupported account platform for auth probe: {account.platform}")
