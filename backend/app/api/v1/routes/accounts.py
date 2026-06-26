from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm.exc import StaleDataError

from app.api.deps import DBSession, OptionalCurrentLicense
from app.db.session import MasterSessionLocal, get_session_factory_for_license
from app.models import SocialAccount
from app.platform_capabilities import normalize_platform, platform_supports
from app.publisher import (
    BasePlaywrightPublisher,
    BrowserManager,
    LoginHijackError,
    LoginHijackInterruptedError,
    XiaohongshuLoginPublisher,
)
from app.schemas.account_login import (
    AccountAuthBatchRefreshRequest,
    AccountAuthBatchRefreshResponse,
    AccountAuthRefreshResponse,
    AccountEnvironmentLaunchResponse,
    AccountLoginHijackRequest,
    AccountLoginHijackResponse,
)
from app.schemas.account_warmup import (
    AccountWarmupStartRequest,
    AccountWarmupStartResponse,
    AccountWarmupStatusItem,
    AccountWarmupStatusResponse,
)
from app.services import AccountWarmupEngine, WarmupConfig
from app.services.account_status_checker import refresh_account_auth_status
from app.services.browser_profile_policy import (
    BrowserProfileRiskBlockedError,
    assert_profile_launch_allowed,
    build_browser_profile_policy,
)
from app.services.dispatch_rules import dispatch_rule_store
from app.services.matrix_rules import is_risk_account


router = APIRouter(prefix="/accounts", tags=["accounts"])
logger = logging.getLogger(__name__)
warmup_engine = AccountWarmupEngine()
environment_tasks: set[asyncio.Task[None]] = set()

# Live verification note: keep login URLs and success selectors aligned with the real platform DOMs.
PLATFORM_LOGIN_CONFIG: dict[str, dict[str, str]] = {
    "douyin": {
        "login_url": "https://creator.douyin.com/",
        "launch_url": "https://creator.douyin.com/",
        "success_selector": "aside, [class*='semi-navigation'], [data-e2e='creator-side-nav']",
    },
    "wechat_channels_web": {
        "login_url": "https://channels.weixin.qq.com/platform/post/list",
        "launch_url": "https://channels.weixin.qq.com/platform/post/list",
        "success_selector": "text=发表视频",
    },
    "wechat_channels": {
        "login_url": "https://channels.weixin.qq.com/platform/post/list",
        "launch_url": "https://channels.weixin.qq.com/platform/post/list",
        "success_selector": "text=发表视频",
    },
    "xiaohongshu": {
        "login_url": "https://creator.xiaohongshu.com/login",
        "launch_url": "https://creator.xiaohongshu.com/publish/publish",
    },
}


@router.post("/{account_id}/login_hijack", response_model=AccountLoginHijackResponse)
async def login_hijack_account(
    account_id: int,
    payload: AccountLoginHijackRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountLoginHijackResponse:
    """Open a persistent local browser and wait for the user to complete login."""

    account_statement = select(SocialAccount).where(SocialAccount.id == account_id)
    if current_license:
        account_statement = account_statement.where(SocialAccount.license_id == current_license.id)
    account = db.scalar(account_statement)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SocialAccount {account_id} not found",
        )

    platform = normalize_platform(payload.platform)
    config = PLATFORM_LOGIN_CONFIG.get(platform)
    if config is None or not platform_supports(platform, "login_hijack"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported platform: {platform}",
        )

    if normalize_platform(account.platform) != platform:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Account platform mismatch: expected {account.platform}, got {platform}",
        )

    publisher = _build_login_publisher(account, platform)
    logger.info("Launching login hijack for account=%s platform=%s", account_id, platform)
    try:
        if platform == "xiaohongshu":
            login_ready = await publisher.ensure_login()
        else:
            login_ready = await publisher.ensure_login(
                login_url=config["login_url"],
                success_selector=config["success_selector"],
            )
    except LoginHijackInterruptedError as exc:
        logger.warning("Login hijack interrupted by user for account=%s", account_id)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except LoginHijackError as exc:
        account.auth_status = "login_failed"
        account.last_synced_at = datetime.now(timezone.utc)
        db.commit()
        logger.exception("Account login hijack failed for account=%s", account_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:  # pragma: no cover - last-resort guard
        account.auth_status = "login_failed"
        account.last_synced_at = datetime.now(timezone.utc)
        db.commit()
        logger.exception("Unexpected account login hijack failure for account=%s", account_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="账号接管失败，请稍后重试。",
        ) from exc

    if not login_ready:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="账号接管未确认成功，请重试。",
        )

    now = datetime.now(timezone.utc)
    account.auth_status = "connected"
    account.last_active_at = now
    account.last_synced_at = now
    db.commit()
    db.refresh(account)

    return AccountLoginHijackResponse(
        account_id=account.id,
        platform=platform,
        message="本地运行环境已完成接管，账号授权状态已成功保存。",
    )


@router.post("/{account_id}/launch_environment", response_model=AccountEnvironmentLaunchResponse)
async def launch_account_environment(
    account_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountEnvironmentLaunchResponse:
    """Open the account's isolated browser profile without blocking the API response."""

    account_statement = select(SocialAccount).where(SocialAccount.id == account_id)
    if current_license:
        account_statement = account_statement.where(SocialAccount.license_id == current_license.id)
    account = db.scalar(account_statement)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SocialAccount {account_id} not found",
        )

    platform = normalize_platform(account.platform)
    config = PLATFORM_LOGIN_CONFIG.get(platform)
    if config is None or not platform_supports(platform, "launch_environment"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported platform: {platform}",
        )

    launch_policy = build_browser_profile_policy(account.id, platform=platform, account=account)
    try:
        assert_profile_launch_allowed(launch_policy)
    except BrowserProfileRiskBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    task = asyncio.create_task(
        _run_account_environment(
            account_id=account.id,
            platform=platform,
            target_url=config.get("launch_url", config["login_url"]),
            license_id=account.license_id,
            current_auth_status=account.auth_status,
            persona_config=dict(account.persona_config or {}),
        ),
        name=f"account-environment-{account.id}",
    )
    environment_tasks.add(task)
    task.add_done_callback(environment_tasks.discard)

    return AccountEnvironmentLaunchResponse(
        account_id=account.id,
        platform=platform,
        message="独立运行环境已拉起，您可以在本地窗口中继续操作该账号。",
    )


@router.post("/{account_id}/refresh_status", response_model=AccountAuthRefreshResponse)
async def refresh_account_status(
    account_id: int,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountAuthRefreshResponse:
    """Force a real browser-profile auth status refresh for a social account."""

    account_statement = select(SocialAccount).where(SocialAccount.id == account_id)
    if current_license:
        account_statement = account_statement.where(SocialAccount.license_id == current_license.id)
    account = db.scalar(account_statement)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SocialAccount {account_id} not found",
        )

    try:
        result = await refresh_account_auth_status(account, db)
    except RuntimeError as exc:
        logger.warning("Account auth refresh is unsupported account=%s: %s", account_id, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return AccountAuthRefreshResponse(
        account_id=result.account_id,
        platform=result.platform,
        auth_status=result.auth_status,
        probe_status=result.probe_status,
        message=result.message,
    )


@router.post("/refresh_status_batch", response_model=AccountAuthBatchRefreshResponse)
async def refresh_account_status_batch(
    payload: AccountAuthBatchRefreshRequest,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountAuthBatchRefreshResponse:
    """Refresh multiple account auth states with a conservative sequential probe."""

    statement = select(SocialAccount).order_by(SocialAccount.id.asc())
    if current_license:
        statement = statement.where(SocialAccount.license_id == current_license.id)
    if payload.account_ids:
        statement = statement.where(SocialAccount.id.in_(payload.account_ids[:20]))

    accounts = list(db.scalars(statement).all())[:20]
    items: list[AccountAuthRefreshResponse] = []
    for account in accounts:
        try:
            result = await refresh_account_auth_status(account, db)
        except RuntimeError as exc:
            logger.warning("Batch account auth refresh skipped account=%s: %s", account.id, exc)
            items.append(
                AccountAuthRefreshResponse(
                    account_id=account.id,
                    platform=normalize_platform(account.platform),
                    auth_status=account.auth_status,
                    probe_status="check_timeout",
                    message=f"账号状态检查失败：{exc}",
                )
            )
            continue
        except Exception as exc:
            logger.exception("Batch account auth refresh crashed account=%s", account.id)
            items.append(
                AccountAuthRefreshResponse(
                    account_id=account.id,
                    platform=normalize_platform(account.platform),
                    auth_status="check_timeout",
                    probe_status="check_timeout",
                    message=f"账号体检异常，已跳过该账号，不影响其他账号：{exc}",
                )
            )
            continue
        items.append(
            AccountAuthRefreshResponse(
                account_id=result.account_id,
                platform=result.platform,
                auth_status=result.auth_status,
                probe_status=result.probe_status,
                message=result.message,
            )
        )

    return AccountAuthBatchRefreshResponse(
        checked_count=len(items),
        connected_count=sum(1 for item in items if item.auth_status == "connected"),
        login_failed_count=sum(1 for item in items if item.auth_status == "login_failed"),
        check_timeout_count=sum(1 for item in items if item.auth_status == "check_timeout"),
        items=items,
    )


@router.post("/warmup/start", response_model=AccountWarmupStartResponse)
def start_account_warmup(
    payload: AccountWarmupStartRequest,
    background_tasks: BackgroundTasks,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountWarmupStartResponse:
    """Launch the local warmup engine in the background for a set of social accounts."""

    return _schedule_warmup_job(payload, background_tasks, db, current_license_id=current_license.id if current_license else None)


def _schedule_warmup_job(
    payload: AccountWarmupStartRequest,
    background_tasks: BackgroundTasks,
    db: DBSession,
    *,
    current_license_id: int | None,
) -> AccountWarmupStartResponse:
    """Shared warmup launcher for legacy and v1 route aliases."""

    query = db.query(SocialAccount).filter(SocialAccount.id.in_(payload.account_ids))
    if current_license_id is not None:
        query = query.filter(SocialAccount.license_id == current_license_id)
    accounts = query.order_by(SocialAccount.id.asc()).all()
    found_ids = [account.id for account in accounts]
    missing_ids = sorted(set(payload.account_ids) - set(found_ids))
    if missing_ids:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"SocialAccount not found: {missing_ids}",
        )
    unsupported_accounts = [
        account.id
        for account in accounts
        if not platform_supports(account.platform, "warmup")
    ]
    if unsupported_accounts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Warmup is unsupported for account platforms: {unsupported_accounts}",
        )
    risk_accounts = [account.id for account in accounts if is_risk_account(account)]
    if risk_accounts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Warmup is disabled for risk_account: {risk_accounts}",
        )

    now = datetime.now(timezone.utc)
    for account in accounts:
        account.auth_status = "warming_up"
        account.last_synced_at = now
    db.commit()

    dispatch_rules = dispatch_rule_store.load()
    max_concurrent = min(payload.max_concurrent, dispatch_rules.max_warmup_concurrent)
    background_tasks.add_task(
        warmup_engine.start_sync,
        found_ids,
        WarmupConfig(
            video_count=payload.video_count,
            max_concurrent=max_concurrent,
            watch_seconds_min=payload.watch_seconds_min,
            watch_seconds_max=payload.watch_seconds_max,
            auto_append_zone=payload.auto_append_zone,
            search_keywords=payload.search_keywords,
            like_rate=payload.like_rate,
            comment_rate=payload.comment_rate,
            follow_rate=payload.follow_rate,
            comment_corpus=payload.comment_corpus,
        ),
    )

    return AccountWarmupStartResponse(
        started_account_ids=found_ids,
        message="自动养号任务已进入后台执行，请保持本地网络与运行环境可用。",
    )


@router.get("/warmup/status", response_model=AccountWarmupStatusResponse)
def get_account_warmup_status(
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> AccountWarmupStatusResponse:
    """Return persisted warmup status so frontend navigation does not reset state."""

    query = db.query(SocialAccount)
    if current_license:
        query = query.filter(SocialAccount.license_id == current_license.id)
    accounts = query.order_by(SocialAccount.id.asc()).all()
    items: list[AccountWarmupStatusItem] = []
    running_account_ids: list[int] = []

    for account in accounts:
        is_warming = account.auth_status == "warming_up"
        if is_warming:
            running_account_ids.append(account.id)

        items.append(
            AccountWarmupStatusItem(
                account_id=account.id,
                platform=account.platform,
                account_uid=account.account_uid,
                display_name=account.display_name,
                target_city=account.target_city,
                auth_status=account.auth_status,
                is_warming=is_warming,
                last_synced_at=account.last_synced_at.isoformat() if account.last_synced_at else None,
            )
        )

    return AccountWarmupStatusResponse(
        running_count=len(running_account_ids),
        running_account_ids=running_account_ids,
        items=items,
    )


async def _run_account_environment(
    account_id: int,
    platform: str,
    target_url: str,
    license_id: int | None,
    current_auth_status: str,
    persona_config: dict,
) -> None:
    browser_manager = BrowserManager()
    context = None
    account_snapshot = type(
        "AccountSnapshot",
        (),
        {
            "id": account_id,
            "platform": platform,
            "auth_status": current_auth_status,
            "persona_config": persona_config,
        },
    )()
    try:
        context = await browser_manager.get_context(
            account_id=account_id,
            headless=False,
            platform=platform,
            account=account_snapshot,
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await _safe_open_account_environment_page(page, target_url, account_id=account_id, platform=platform)
        await page.bring_to_front()

        try:
            await page.wait_for_event("close")
        except RuntimeError as exc:
            logger.debug(
                "Independent browser page close event was not observable account=%s platform=%s: %s",
                account_id,
                platform,
                exc,
            )
            while True:
                await asyncio.sleep(1)
                if not context.pages:
                    break
        except Exception as exc:  # pragma: no cover - Playwright may raise browser-specific close errors.
            logger.debug(
                "Independent browser page close watcher switched to polling account=%s platform=%s: %s",
                account_id,
                platform,
                exc,
            )
            while True:
                await asyncio.sleep(1)
                if not context.pages:
                    break
    except Exception:
        logger.exception("Independent browser environment crashed for account=%s platform=%s", account_id, platform)
    finally:
        if context is not None:
            with contextlib.suppress(Exception):
                await browser_manager.close_context(context)
        await _refresh_account_status_after_environment(account_id=account_id, license_id=license_id)


async def _refresh_account_status_after_environment(account_id: int, license_id: int | None) -> None:
    session_factory = get_session_factory_for_license(license_id) if license_id is not None else MasterSessionLocal

    try:
        with session_factory() as db:
            refreshed_account = db.get(SocialAccount, account_id)
            if refreshed_account is None:
                logger.warning("Skipped auth refresh after environment close; account=%s vanished", account_id)
                return
            # [Fix] 修复了状态机误判导致的假摔。
            await refresh_account_auth_status(refreshed_account, db)
    except RuntimeError as exc:
        logger.warning("Auth refresh after environment close failed account=%s: %s", account_id, exc)
    except StaleDataError as exc:
        logger.warning(
            "Auth refresh after environment close skipped stale account row account=%s license=%s: %s",
            account_id,
            license_id,
            exc,
        )


async def _safe_open_account_environment_page(page, target_url: str, *, account_id: int, platform: str) -> None:
    try:
        await page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
    except TypeError:
        await page.goto(target_url, wait_until="domcontentloaded")
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "net::ERR_ABORTED" in message or "maybe frame was detached" in message:
            logger.warning(
                "Independent account environment navigation was interrupted by platform redirect account=%s platform=%s url=%s: %s",
                account_id,
                platform,
                target_url,
                exc,
            )
            return
        raise


def _build_login_publisher(account: SocialAccount, platform: str) -> BasePlaywrightPublisher:
    if platform == "xiaohongshu":
        return XiaohongshuLoginPublisher(account)
    return BasePlaywrightPublisher(account)
