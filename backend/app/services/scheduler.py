from __future__ import annotations

import asyncio
import json
import logging
import random
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.db.session import SessionLocal
from app.models import (
    AccountPOILock,
    LOCAL_TASK_STATUS_FAILED,
    LOCAL_TASK_STATUS_PENDING,
    LOCAL_TASK_STATUS_PUBLISHED,
    LOCAL_TASK_STATUS_PUBLISHING,
    LOCAL_TASK_STATUS_SCHEDULED,
    LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
    LocalPOIAsset,
    LocalTask,
    SocialAccount,
)
from app.platform_capabilities import normalize_platform, platform_supports
from app.publisher import BasePublisher, DouyinPlaywrightPublisher, WeChatChannelsWebPublisher, XiaohongshuLoginPublisher
from app.services.dispatch_rules import dispatch_rule_store
from app.services.geo_lbs_asset_pool import choose_lbs_candidate_for_task, mark_cluster_publish_result
from app.services.license_context import get_active_license_id
from app.services.manual_action_hub import manual_action_hub
from app.services.matrix_rules import resolve_account_publish_policy
from app.services.publish_check import build_publish_check
from app.utils.poi_deploy_pool import filter_deployable_pois


PublisherFactory = Callable[[SocialAccount | None], BasePublisher]
SessionFactory = Callable[[], Session]


def _resolve_local_timezone() -> timezone | ZoneInfo:
    try:
        return ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=8), name="Asia/Shanghai")


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class NoAvailableAccountError(RuntimeError):
    """Raised when a global-pool task has no healthy account to claim it."""


class UnsupportedPublishPlatformError(RuntimeError):
    """Raised when a task/account platform has no real publisher implementation."""


class TaskScheduler:
    """Async task scheduler that dispatches tasks to real publishers."""

    RING_WEIGHTS: tuple[tuple[str, float], ...] = (
        ("core", 0.5),
        ("premium", 0.3),
        ("guerrilla", 0.2),
    )
    RING_LABELS = {
        "core": "core ring",
        "premium": "premium ring",
        "guerrilla": "guerrilla ring",
    }
    ZONE_TO_RING_KEYS = {
        "core_zone": {"core", "core_zone"},
        "wealth_zone": {"premium", "wealth", "wealth_zone"},
        "city_zone": {"guerrilla", "city", "city_zone"},
    }
    HEALTHY_ACCOUNT_STATUSES = ("connected",)
    LOCAL_TIMEZONE = _resolve_local_timezone()
    ACCOUNT_COOLDOWN_RANGE = (900, 2700)
    DEFAULT_PUBLISH_TIMEOUT_SECONDS = 300.0
    NO_AVAILABLE_ACCOUNT_RETRY_DELAY_MINUTES = 15
    RISK_FAILURE_KEYWORDS = (
        "captcha",
        "verification",
        "verify",
        "login",
        "rate limit",
        "too many",
        "登录",
        "验证码",
        "验证",
        "操作频繁",
        "频繁",
        "风控",
        "风险",
    )
    TERMINAL_TASK_STATUSES = (
        LOCAL_TASK_STATUS_FAILED,
        LOCAL_TASK_STATUS_PUBLISHED,
        LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
        "cancelled",
    )

    def __init__(
        self,
        *,
        session_factory: SessionFactory = SessionLocal,
        publisher_factory: PublisherFactory | None = None,
        poll_interval: float = 10.0,
        batch_size: int = 5,
        jitter_range: tuple[int, int] = (30, 120),
        account_cooldown_range: tuple[int, int] = ACCOUNT_COOLDOWN_RANGE,
        publish_timeout_seconds: float = DEFAULT_PUBLISH_TIMEOUT_SECONDS,
        logger: logging.Logger | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.publisher_factory = publisher_factory
        self.poll_interval = max(1.0, poll_interval)
        self.batch_size = max(1, batch_size)
        self.jitter_range = self._normalize_jitter_range(jitter_range)
        self.account_cooldown_range = self._normalize_jitter_range(account_cooldown_range)
        self.publish_timeout_seconds = max(0.01, float(publish_timeout_seconds))
        self.logger = logger or logging.getLogger(__name__)
        self._stop_event = asyncio.Event()
        self._claim_lock = asyncio.Lock()
        self._inflight_tasks: set[asyncio.Task[None]] = set()
        self._inflight_task_ids: set[int] = set()
        self._busy_account_ids: set[int] = set()

    async def activate_scheduled_tasks(self) -> int:
        return await asyncio.to_thread(self._activate_scheduled_tasks_sync)

    async def fetch_pending_tasks(self, limit: int = 5) -> list[LocalTask]:
        return await asyncio.to_thread(self._fetch_pending_tasks_sync, max(1, limit))

    async def execute_task(self, task: LocalTask) -> dict[str, Any]:
        task_id = task.id
        claimed_account_id: int | None = None
        cancelled = False
        waiting_manual_action = False
        try:
            async with self._claim_lock:
                locked_task = await asyncio.to_thread(
                    self._mark_task_publishing_sync,
                    task_id,
                    tuple(sorted(self._busy_account_ids)),
                )
                claimed_account_id = locked_task.account_id
                if claimed_account_id is not None:
                    self._busy_account_ids.add(claimed_account_id)
                self.logger.info(
                    "[task-log] account_matched task_id=%s account_id=%s platform=%s",
                    task_id,
                    locked_task.account_id or "-",
                    locked_task.target_platform or normalize_platform(locked_task.account.platform if locked_task.account else None) or "-",
                )
            if locked_task.account is None:
                raise RuntimeError(f"Task {task_id} has no bound account")

            locked_task = await asyncio.to_thread(self._inject_lbs_poi_sync, task_id)
            self.logger.info(
                "[task-log] poi_injected task_id=%s poi=%s",
                task_id,
                locked_task.target_poi_name or locked_task.target_poi_id or "-",
            )
            gate_reason = self._publish_check_block_reason(locked_task)
            if gate_reason is not None:
                await asyncio.to_thread(self._mark_task_failed_sync, task_id, gate_reason)
                self.logger.info("[task-log] publish_check_failed task_id=%s reason=%s", task_id, gate_reason)
                return {"status": LOCAL_TASK_STATUS_FAILED, "error": gate_reason, "task_id": task_id}

            publisher = self._build_publisher(locked_task.account)

            self.logger.info("[task-log] publish_start task_id=%s account_id=%s", task_id, locked_task.account_id)
            publish_result = await asyncio.wait_for(
                self._run_publisher_flow(publisher, locked_task),
                timeout=self.publish_timeout_seconds,
            )
            if publish_result.get("status") == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION:
                waiting_manual_action = True
                await asyncio.to_thread(self._mark_task_waiting_manual_sync, task_id, publish_result)
                self.logger.info("[task-log] waiting_manual_action task_id=%s account_id=%s", task_id, locked_task.account_id)
                self.logger.info(
                    "[Core Logic] Task %s entered WAITING_MANUAL_ACTION and returned immediately, "
                    "so the scheduler's global concurrency slot is released now.",
                    task_id,
                )
                return publish_result
            await asyncio.to_thread(self._mark_task_published_sync, task_id, publish_result)
            self.logger.info("[task-log] publish_success task_id=%s account_id=%s", task_id, locked_task.account_id)
            self.logger.info(
                "Task %s completed publish; poi=%s ring=%s",
                task_id,
                locked_task.target_poi_name or locked_task.target_poi_id or "unassigned",
                self._extract_dispatch_ring_label(locked_task.target_poi_payload),
            )
            await self._sleep_with_jitter()
            return publish_result
        except asyncio.CancelledError:
            cancelled = True
            await asyncio.to_thread(self._requeue_cancelled_task_sync, task_id)
            self.logger.warning("Task %s was interrupted during publish and was requeued", task_id)
            raise
        except NoAvailableAccountError as exc:
            await asyncio.to_thread(self._requeue_waiting_for_account_sync, task_id, str(exc))
            self.logger.warning("Task %s has no available account to claim", task_id)
            return {"status": LOCAL_TASK_STATUS_PENDING, "error": str(exc), "task_id": task_id}
        except asyncio.TimeoutError:
            reason = f"Publisher timed out after {self.publish_timeout_seconds:.0f}s"
            await asyncio.to_thread(self._mark_task_failed_sync, task_id, reason)
            self.logger.info("[task-log] publish_failed task_id=%s reason=%s", task_id, reason)
            self.logger.exception("Task %s publish timed out", task_id)
            return {"status": LOCAL_TASK_STATUS_FAILED, "error": reason, "task_id": task_id}
        except Exception as exc:  # noqa: BLE001
            await asyncio.to_thread(self._mark_task_failed_sync, task_id, str(exc))
            self.logger.info("[task-log] publish_failed task_id=%s reason=%s", task_id, str(exc)[:300])
            self.logger.exception("Task %s publish failed", task_id)
            return {"status": LOCAL_TASK_STATUS_FAILED, "error": str(exc), "task_id": task_id}
        finally:
            if claimed_account_id is not None:
                try:
                    if not cancelled and not waiting_manual_action:
                        await self._sleep_with_account_cooldown(claimed_account_id)
                finally:
                    # [Core Logic] WAITING_MANUAL_ACTION 闂冭埖顔岄柌濠冩杹閻ㄥ嫭妲哥拫鍐ㄥ閸ｃ劎娈戦惉顒佹 busy 閺嶅洩顔囬妴?
                    # 閸氬矁澶勯崣閿嬫Ц閸氾箒绻曢懗鐣屾埛缂侇參顣禒璇插閿涘奔姘︾紒?manual_action_hub.is_account_waiting(account_id) 缂佺喍绔撮幎濠傚彠閵?
                    self._busy_account_ids.discard(claimed_account_id)

    async def start_loop(self) -> None:
        self._stop_event.clear()
        self._inflight_tasks.clear()
        self._inflight_task_ids.clear()
        self._busy_account_ids.clear()
        self.logger.info(
            "Scheduler started: poll_interval=%s batch_size=%s",
            self.poll_interval,
            self.batch_size,
        )
        try:
            while not self._stop_event.is_set():
                try:
                    activated = await self.activate_scheduled_tasks()
                    if activated:
                        self.logger.info("Activated %s scheduled tasks", activated)

                    dispatch_rules = dispatch_rule_store.load()
                    publish_capacity = max(1, min(self.batch_size, dispatch_rules.max_publish_concurrent))
                    available_slots = max(0, publish_capacity - len(self._inflight_tasks))
                    tasks = await self.fetch_pending_tasks(limit=available_slots) if available_slots > 0 else []
                    for pending_task in tasks:
                        if self._stop_event.is_set():
                            break
                        if len(self._inflight_tasks) >= publish_capacity:
                            break
                        if pending_task.id in self._inflight_task_ids:
                            continue
                        self._launch_task(pending_task)
                        await self._sleep_with_dispatch_start_gap(dispatch_rules)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    self.logger.exception("Scheduler loop iteration failed")

                try:
                    await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
                except asyncio.TimeoutError:
                    continue
        finally:
            await self._cancel_inflight_tasks()
            self.logger.info("Scheduler stopped")

    def request_stop(self) -> None:
        self._stop_event.set()

    def _build_publisher(self, account_data: SocialAccount | None) -> BasePublisher:
        if self.publisher_factory is not None:
            return self.publisher_factory(account_data)
        if account_data is None:
            raise UnsupportedPublishPlatformError("Task is missing bound account data")

        platform = normalize_platform(account_data.platform)
        if not platform_supports(platform, "commercial_publish"):
            raise UnsupportedPublishPlatformError(
                f"Platform {account_data.platform or 'unknown'} does not support real publishing"
            )
        if platform == "douyin":
            return DouyinPlaywrightPublisher(account_data)
        if platform == "wechat_channels_web":
            return WeChatChannelsWebPublisher(account_data)
        if platform == "xiaohongshu":
            return XiaohongshuLoginPublisher(account_data)

        raise UnsupportedPublishPlatformError(
            f"Platform {account_data.platform or 'unknown'} has no routed publisher implementation"
        )

    async def _run_publisher_flow(self, publisher: BasePublisher, task: LocalTask) -> dict[str, Any]:
        if task.account is None:
            raise RuntimeError(f"Task {task.id} has no bound account")

        is_healthy = await publisher.healthcheck()
        if not is_healthy:
            raise RuntimeError(
                f"Account {task.account.account_uid} login state is invalid; "
                "open account management to reconnect before scheduling publish"
            )
        return await publisher.publish(task)

    def _activate_scheduled_tasks_sync(self) -> int:
        now = utc_now()
        active_license_id = get_active_license_id()
        with self.session_factory() as db:
            statement = select(LocalTask).where(
                LocalTask.status == LOCAL_TASK_STATUS_SCHEDULED,
                LocalTask.scheduled_at.is_not(None),
            )
            if active_license_id is not None:
                statement = statement.where(LocalTask.license_id == active_license_id)
            tasks = [
                task
                for task in db.scalars(statement)
                if task.scheduled_at is not None and self._normalize_schedule_time(task.scheduled_at) <= now
            ]
            for task in tasks:
                task.status = LOCAL_TASK_STATUS_PENDING
                task.failure_reason = None
            db.commit()
            return len(tasks)

    def _fetch_pending_tasks_sync(self, limit: int) -> list[LocalTask]:
        now = utc_now()
        active_license_id = get_active_license_id()
        with self.session_factory() as db:
            statement = (
                select(LocalTask)
                .options(selectinload(LocalTask.account))
                .where(LocalTask.status == LOCAL_TASK_STATUS_PENDING)
            )
            if active_license_id is not None:
                statement = statement.where(LocalTask.license_id == active_license_id)
            statement = statement.order_by(LocalTask.scheduled_at.asc().nullsfirst(), LocalTask.id.asc())
            tasks = [
                task
                for task in db.scalars(statement)
                if task.scheduled_at is None or self._normalize_schedule_time(task.scheduled_at) <= now
            ][:limit]
            db.expunge_all()
            return tasks

    @classmethod
    def _normalize_schedule_time(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=cls.LOCAL_TIMEZONE).astimezone(timezone.utc)
        return value.astimezone(timezone.utc)

    @classmethod
    def _local_naive_time_after(cls, *, minutes: int = 0, seconds: int = 0) -> datetime:
        return (
            utc_now()
            + timedelta(minutes=minutes, seconds=seconds)
        ).astimezone(cls.LOCAL_TIMEZONE).replace(tzinfo=None)

    def _mark_task_published_sync(self, task_id: int, publish_result: dict[str, Any] | None = None) -> None:
        with self.session_factory() as db:
            task = db.get(LocalTask, task_id)
            if task is None:
                return
            actual_poi_name = str((publish_result or {}).get("target_poi_name") or "").strip()
            if actual_poi_name:
                task.target_poi_name = actual_poi_name
                task.target_poi_id = actual_poi_name
                payload = dict(task.target_poi_payload or {})
                payload["actual_selected_poi_name"] = actual_poi_name
                task.target_poi_payload = payload
            task.status = LOCAL_TASK_STATUS_PUBLISHED
            task.published_at = utc_now()
            self._merge_publish_evidence(task, publish_result or {})
            if task.target_poi_name:
                task.poi_locked = True
                task.poi_used_at = task.poi_used_at or utc_now()
                mark_cluster_publish_result(db, task, success=True)
            task.failure_reason = None
            self._clear_account_publish_failure_state(db, task)
            db.commit()

    def _mark_task_publishing_sync(self, task_id: int, busy_account_ids: tuple[int, ...] = ()) -> LocalTask:
        with self.session_factory() as db:
            task = self._get_task_with_relations(db, task_id)
            dispatch_rules = dispatch_rule_store.load()
            if not self._is_within_active_windows(dispatch_rules.active_time_windows):
                raise NoAvailableAccountError(
                    f"Current time is outside active dispatch windows {self._format_active_windows(dispatch_rules.active_time_windows)}"
                )
            if self._count_matrix_published_today(db) >= dispatch_rules.matrix_daily_publish_limit:
                raise NoAvailableAccountError(
                    f"matrix daily publish limit {dispatch_rules.matrix_daily_publish_limit} has been reached"
                )

            if task.account_id is None:
                account = self._choose_available_account(
                    db,
                    task,
                    dispatch_rules,
                    busy_account_ids=busy_account_ids,
                )
                if account is None:
                    if task.target_city and task.target_zone_tag:
                        raise NoAvailableAccountError(
                            f"No connected account is available for {task.target_city}/{task.target_zone_tag}"
                        )
                    raise NoAvailableAccountError("No connected publishing account is currently available")
                task.account_id = account.id
                task.account = account
            else:
                account = task.account or db.get(SocialAccount, task.account_id)
                if account is None:
                    raise UnsupportedPublishPlatformError("Bound account record no longer exists")
                if task.target_platform and normalize_platform(account.platform) != normalize_platform(task.target_platform):
                    raise UnsupportedPublishPlatformError(
                        f"Bound account platform {account.platform or 'unknown'} does not match task target platform {task.target_platform}"
                    )
                if not platform_supports(account.platform, "commercial_publish"):
                    raise UnsupportedPublishPlatformError(
                        f"Platform {account.platform or 'unknown'} does not support real publishing"
                    )
                block_reason = self._account_publish_block_reason(
                    db,
                    account,
                    dispatch_rules,
                    busy_account_ids=busy_account_ids,
                    task=task,
                )
                if block_reason is not None:
                    raise NoAvailableAccountError(block_reason)

            task.status = LOCAL_TASK_STATUS_PUBLISHING
            task.failure_reason = None
            db.commit()
            db.expunge_all()
            return task

    def _mark_task_waiting_manual_sync(self, task_id: int, publish_result: dict[str, Any] | None = None) -> None:
        with self.session_factory() as db:
            task = db.get(LocalTask, task_id)
            if task is None:
                return
            payload = dict(task.target_poi_payload or {})
            payload["manual_hint"] = str((publish_result or {}).get("manual_hint") or "").strip()
            payload["manual_account_id"] = (publish_result or {}).get("account_id")
            task.target_poi_payload = payload
            task.status = LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
            task.failure_reason = None
            evidence = dict(task.copy_performance or {})
            evidence["proof_status"] = LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
            evidence["proof_recorded_at"] = utc_now().isoformat()
            evidence["publish_result"] = dict(publish_result or {})
            evidence.pop("failure_reason", None)
            evidence.pop("failure_stage", None)
            task.copy_performance = evidence
            db.commit()

    def _mark_task_failed_sync(self, task_id: int, reason: str) -> None:
        with self.session_factory() as db:
            task = db.get(LocalTask, task_id)
            if task is None:
                return
            task.status = LOCAL_TASK_STATUS_FAILED
            task.failure_reason = self._truncate_failure_reason(reason)
            task.retry_count += 1
            self._merge_publish_failure_evidence(task, reason)
            self._mark_account_login_failed_if_needed(db, task, reason)
            self._apply_risk_cooldown_if_needed(db, task, reason)
            self._apply_failure_circuit_breaker_if_needed(db, task, reason)
            db.commit()

    def _requeue_cancelled_task_sync(self, task_id: int) -> None:
        with self.session_factory() as db:
            task = db.get(LocalTask, task_id)
            if task is None:
                return
            if task.status in self.TERMINAL_TASK_STATUSES:
                return
            task.status = LOCAL_TASK_STATUS_PENDING
            task.failure_reason = "Task was cancelled and requeued"
            db.commit()

    def _requeue_waiting_for_account_sync(self, task_id: int, reason: str) -> None:
        with self.session_factory() as db:
            task = db.get(LocalTask, task_id)
            if task is None:
                return
            task.status = LOCAL_TASK_STATUS_PENDING
            task.failure_reason = self._truncate_failure_reason(reason)
            task.scheduled_at = self._local_naive_time_after(minutes=self.NO_AVAILABLE_ACCOUNT_RETRY_DELAY_MINUTES)
            task.retry_count += 1
            db.commit()

    def _inject_lbs_poi_sync(self, task_id: int) -> LocalTask:
        with self.session_factory() as db:
            task = self._get_task_with_relations(db, task_id)
            if task.target_poi_id:
                if task.target_poi_name:
                    task.poi_locked = True
                    task.poi_used_at = task.poi_used_at or utc_now()
                    payload = dict(task.target_poi_payload or {})
                    payload.setdefault("poi_locked", True)
                    payload.setdefault("poi_source", "preassigned")
                    fallback_candidates = self._load_task_zone_candidates(db, task)
                    if fallback_candidates:
                        payload["poi_fallback_candidates"] = fallback_candidates[:10]
                    task.target_poi_payload = payload
                    db.commit()
                db.expunge_all()
                return task

            active_license_id = get_active_license_id()
            locked_candidate = self._load_account_locked_poi_candidate(db, task.account_id)
            cluster_candidate = None
            if task.target_city and task.target_zone_tag:
                cluster_candidate = choose_lbs_candidate_for_task(
                    db,
                    license_id=active_license_id,
                    account_id=task.account_id,
                    city=task.target_city,
                    zone_tag=task.target_zone_tag,
                )
            candidates = self._load_task_zone_candidates(db, task)
            selected = locked_candidate or cluster_candidate or (random.choice(candidates) if candidates else None)
            if selected:
                task.target_poi_id = selected["name"]
                task.target_poi_name = selected["name"]
                payload = dict(task.target_poi_payload or {})
                payload.update(selected)
                payload["dispatch_city"] = task.target_city
                payload["dispatch_zone_tag"] = task.target_zone_tag
                payload["dispatch_strategy"] = (
                    "account_poi_lock"
                    if locked_candidate
                    else str(selected.get("dispatch_strategy") or "zone_random_pool")
                )
                task.target_poi_payload = payload
                task.poi_locked = True
                task.poi_used_at = utc_now()
                self.logger.info(
                    "[LBS lock] Task %s matched POI %s for %s/%s",
                    task.id,
                    task.target_poi_name,
                    task.target_city or "-",
                    task.target_zone_tag or "-",
                )
                db.commit()
            else:
                self.logger.warning(
                    "Task %s did not find available POIs for %s/%s",
                    task.id,
                    task.target_city or "-",
                    task.target_zone_tag or "-",
                )

            db.expunge_all()
            return task

    def _get_task_with_relations(self, db: Session, task_id: int) -> LocalTask:
        statement = select(LocalTask).options(selectinload(LocalTask.account)).where(LocalTask.id == task_id)
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalTask.license_id == active_license_id)
        task = db.scalar(statement)
        if task is None:
            raise RuntimeError(f"Task {task_id} does not exist")
        return task

    def _publish_check_block_reason(self, task: LocalTask) -> str | None:
        result = build_publish_check(task)
        if result.ready:
            return None
        error_codes = ", ".join(item.code for item in result.errors)
        error_messages = "；".join(item.message for item in result.errors)
        return f"publish_check_failed: {error_codes}. {error_messages}"

    def _choose_available_account(
        self,
        db: Session,
        task: LocalTask,
        dispatch_rules: Any,
        *,
        busy_account_ids: tuple[int, ...] = (),
    ) -> SocialAccount | None:
        statement = (
            select(SocialAccount)
            .where(SocialAccount.auth_status.in_(self.HEALTHY_ACCOUNT_STATUSES))
            .order_by(SocialAccount.last_active_at.asc().nullsfirst(), SocialAccount.id.asc())
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(SocialAccount.license_id == active_license_id)
        if task.target_city:
            statement = statement.where(SocialAccount.target_city == task.target_city)
        if task.target_zone_tag:
            statement = statement.where(
                or_(
                    SocialAccount.area_keyword == task.target_zone_tag,
                    SocialAccount.area_keyword.is_(None),
                    SocialAccount.area_keyword == "",
                )
            )
        accounts = list(db.scalars(statement))
        if not accounts:
            return None
        available_accounts = [
            account
            for account in accounts
            if platform_supports(account.platform, "commercial_publish")
            and self._account_matches_task_platform(account, task)
            and self._account_publish_block_reason(
                db,
                account,
                dispatch_rules,
                busy_account_ids=busy_account_ids,
                task=task,
            )
            is None
        ]
        if not available_accounts:
            return None
        return random.choice(available_accounts)

    def _account_publish_block_reason(
        self,
        db: Session,
        account: SocialAccount,
        dispatch_rules: Any,
        *,
        busy_account_ids: tuple[int, ...] = (),
        task: LocalTask | None = None,
    ) -> str | None:
        if account.id in set(busy_account_ids):
            return f"Account {account.id} is already publishing another task"
        if account.auth_status not in self.HEALTHY_ACCOUNT_STATUSES:
            return f"Account {account.id} auth_status={account.auth_status} is not connected"
        if not platform_supports(account.platform, "commercial_publish"):
            return f"Platform {account.platform or 'unknown'} does not support commercial publishing"

        policy = resolve_account_publish_policy(account, dispatch_rules)
        if policy.account_level == "risk_account":
            return f"Account {account.id} is risk_account and is excluded from publishing"
        if policy.cooldown_until is not None and policy.cooldown_until > utc_now():
            return f"Account {account.id} cooldown_until {policy.cooldown_until.isoformat()} has not expired"

        platform = normalize_platform(account.platform)
        if manual_action_hub.is_account_waiting(account.id) or self._has_waiting_manual_action_backlog(db, account_id=account.id):
            return f"Account {account.id} has waiting_manual_action backlog"
        if platform == "wechat_channels_web" and self._has_waiting_manual_action_backlog(db, platform=platform):
            return "wechat_channels_web has waiting_manual_action backlog"

        published_today = self._count_published_today(db, account.id)
        if published_today >= policy.daily_publish_limit:
            return f"Account {account.id} reached daily limit {policy.daily_publish_limit}"

        last_published_at = self._last_published_at(db, account.id)
        if last_published_at is not None and policy.min_publish_interval_minutes > 0:
            elapsed_minutes = (utc_now() - last_published_at).total_seconds() / 60
            if elapsed_minutes < policy.min_publish_interval_minutes:
                return (
                    f"Account {account.id} min publish interval {policy.min_publish_interval_minutes} minutes "
                    f"not reached"
                )

        if task is not None and not self._account_matches_task_platform(account, task):
            return f"Account {account.id} platform does not match task target platform"
        return None

    def _account_matches_task_platform(self, account: SocialAccount, task: LocalTask) -> bool:
        target_platform = normalize_platform(task.target_platform)
        if not target_platform:
            return True
        return normalize_platform(account.platform) == target_platform

    def _count_published_today(self, db: Session, account_id: int) -> int:
        start_utc, end_utc = self._local_day_bounds_utc()
        return int(
            db.scalar(
                select(func.count())
                .select_from(LocalTask)
                .where(
                    LocalTask.account_id == account_id,
                    LocalTask.status == LOCAL_TASK_STATUS_PUBLISHED,
                    LocalTask.published_at.is_not(None),
                    LocalTask.published_at >= start_utc,
                    LocalTask.published_at <= end_utc,
                )
            )
            or 0
        )

    def _count_matrix_published_today(self, db: Session) -> int:
        start_utc, end_utc = self._local_day_bounds_utc()
        statement = (
            select(func.count())
            .select_from(LocalTask)
            .where(
                LocalTask.status == LOCAL_TASK_STATUS_PUBLISHED,
                LocalTask.published_at.is_not(None),
                LocalTask.published_at >= start_utc,
                LocalTask.published_at <= end_utc,
            )
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalTask.license_id == active_license_id)
        return int(db.scalar(statement) or 0)

    def _last_published_at(self, db: Session, account_id: int) -> datetime | None:
        published_at = db.scalar(
            select(func.max(LocalTask.published_at)).where(
                LocalTask.account_id == account_id,
                LocalTask.status == LOCAL_TASK_STATUS_PUBLISHED,
                LocalTask.published_at.is_not(None),
            )
        )
        if published_at is not None and published_at.tzinfo is None:
            return published_at.replace(tzinfo=timezone.utc)
        return published_at

    def _has_waiting_manual_action_backlog(
        self,
        db: Session,
        *,
        account_id: int | None = None,
        platform: str | None = None,
    ) -> bool:
        statement = select(func.count()).select_from(LocalTask).where(
            LocalTask.status == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalTask.license_id == active_license_id)
        if account_id is not None:
            statement = statement.where(LocalTask.account_id == account_id)
        normalized_platform = normalize_platform(platform)
        if normalized_platform:
            statement = statement.where(LocalTask.target_platform == normalized_platform)
        return int(db.scalar(statement) or 0) > 0

    def _load_task_zone_candidates(self, db: Session, task: LocalTask) -> list[dict[str, Any]]:
        if not task.target_city or not task.target_zone_tag:
            return []

        statement = (
            select(LocalPOIAsset)
            .where(
                LocalPOIAsset.city == task.target_city,
                LocalPOIAsset.zone_tag == task.target_zone_tag,
            )
            .order_by(LocalPOIAsset.name.asc(), LocalPOIAsset.id.asc())
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalPOIAsset.license_id == active_license_id)

        records = [
            {
                "id": record.poi_id or str(record.id),
                "name": record.name,
                "address": record.address or "",
                "location": record.location or "",
                "city": record.city,
                "zone_tag": record.zone_tag,
            }
            for record in db.scalars(statement)
            if record.name
        ]
        used_names = self._load_used_poi_names_today(db)
        return [
            record
            for record in filter_deployable_pois(records)
            if str(record.get("name") or "") not in used_names
        ]

    def _load_used_poi_names_today(self, db: Session) -> set[str]:
        start_utc, end_utc = self._local_day_bounds_utc()
        statement = select(LocalTask.target_poi_name).where(
            LocalTask.target_poi_name.is_not(None),
            or_(
                LocalTask.poi_used_at.between(start_utc, end_utc),
                LocalTask.status.in_(
                    (
                        LOCAL_TASK_STATUS_PENDING,
                        LOCAL_TASK_STATUS_SCHEDULED,
                        LOCAL_TASK_STATUS_PUBLISHING,
                        LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
                        LOCAL_TASK_STATUS_PUBLISHED,
                    )
                ),
            ),
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalTask.license_id == active_license_id)
        return {str(name).strip() for name in db.scalars(statement) if str(name or "").strip()}

    def _load_account_locked_poi_candidate(self, db: Session, account_id: int | None) -> dict[str, Any] | None:
        if account_id is None:
            return None

        statement = (
            select(AccountPOILock, LocalPOIAsset)
            .join(LocalPOIAsset, AccountPOILock.poi_asset_id == LocalPOIAsset.id)
            .where(
                AccountPOILock.account_id == account_id,
                AccountPOILock.expire_at > utc_now(),
            )
            .order_by(AccountPOILock.expire_at.desc(), AccountPOILock.id.desc())
        )
        active_license_id = get_active_license_id()
        if active_license_id is not None:
            statement = statement.where(LocalPOIAsset.license_id == active_license_id)

        row = db.execute(statement).first()
        if row is None:
            return None

        _, asset = row
        if not asset.name:
            return None

        return {
            "id": asset.poi_id or str(asset.id),
            "name": asset.name,
            "address": asset.address or "",
            "location": asset.location or "",
            "city": asset.city,
            "zone_tag": asset.zone_tag,
        }

    def _local_day_bounds_utc(self) -> tuple[datetime, datetime]:
        now_local = datetime.now(self.LOCAL_TIMEZONE)
        start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=999999)
        return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)

    def _is_within_active_windows(self, active_time_windows: list[Any]) -> bool:
        windows = active_time_windows or []
        if not windows:
            return True
        return any(
            self._is_within_active_window(
                str(getattr(window, "start", "") or (window.get("start") if isinstance(window, dict) else "")),
                str(getattr(window, "end", "") or (window.get("end") if isinstance(window, dict) else "")),
            )
            for window in windows
        )

    def _format_active_windows(self, active_time_windows: list[Any]) -> str:
        labels: list[str] = []
        for window in active_time_windows or []:
            start = str(getattr(window, "start", "") or (window.get("start") if isinstance(window, dict) else ""))
            end = str(getattr(window, "end", "") or (window.get("end") if isinstance(window, dict) else ""))
            if start and end:
                labels.append(f"{start}-{end}")
        return ", ".join(labels) or "not configured"

    def _is_within_active_window(self, active_start: str, active_end: str) -> bool:
        now_local = datetime.now(self.LOCAL_TIMEZONE)
        current_minutes = now_local.hour * 60 + now_local.minute
        start_minutes = self._parse_hhmm(active_start)
        end_minutes = self._parse_hhmm(active_end)
        if start_minutes <= end_minutes:
            return start_minutes <= current_minutes <= end_minutes
        return current_minutes >= start_minutes or current_minutes <= end_minutes

    def _parse_hhmm(self, value: str) -> int:
        hour_text, minute_text = value.split(":", 1)
        return int(hour_text) * 60 + int(minute_text)

    def _extract_account_poi_candidates(self, account: SocialAccount | None) -> list[dict[str, Any]]:
        if account is None:
            return []
        return self._normalize_poi_candidates(account.poi_data)

    def _normalize_poi_candidates(self, raw_poi_data: Any) -> list[dict[str, Any]]:
        if isinstance(raw_poi_data, str):
            try:
                raw_poi_data = json.loads(raw_poi_data)
            except json.JSONDecodeError:
                return []

        if not isinstance(raw_poi_data, list):
            return []

        candidates: list[dict[str, Any]] = []
        for item in raw_poi_data:
            normalized = self._normalize_poi_candidate(item)
            if normalized is not None:
                candidates.append(normalized)
        return candidates

    def _normalize_poi_candidate(self, item: Any) -> dict[str, Any] | None:
        if isinstance(item, str):
            name = item.strip()
            if not name:
                return None
            return {
                "id": "",
                "name": name,
                "address": "",
                "distance": None,
                "location": "",
                "ring": "core",
                "zone_key": "core_zone",
            }

        if not isinstance(item, dict):
            return None

        name = str(item.get("name") or item.get("poi_name") or item.get("title") or "").strip()
        if not name:
            return None

        ring = str(item.get("ring") or "").strip().lower()
        if ring not in {"core", "premium", "guerrilla"}:
            ring = "core"
        zone_key = str(item.get("zone_key") or "").strip().lower()
        if zone_key not in self.ZONE_TO_RING_KEYS:
            zone_key = self._zone_key_from_ring(ring)

        return {
            "id": str(item.get("id") or "").strip(),
            "name": name,
            "address": str(item.get("address") or "").strip(),
            "distance": self._parse_distance(item.get("distance")),
            "location": str(item.get("location") or "").strip(),
            "ring": ring,
            "zone_key": zone_key,
        }

    def _extract_zone_candidates(self, candidates: list[dict[str, Any]], target_zone: str | None) -> list[dict[str, Any]]:
        normalized_zone = str(target_zone or "").strip().lower()
        if normalized_zone not in self.ZONE_TO_RING_KEYS:
            return []
        allowed_keys = self.ZONE_TO_RING_KEYS[normalized_zone]
        return [
            candidate
            for candidate in candidates
            if str(candidate.get("zone_key") or candidate.get("ring") or "").strip().lower() in allowed_keys
        ]

    def _choose_weighted_candidate(self, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
        if not candidates:
            return None

        pools = self._group_candidates_by_ring(candidates)
        weighted_pools = [(ring, weight, pools[ring]) for ring, weight in self.RING_WEIGHTS if pools[ring]]
        if not weighted_pools:
            return random.choice(candidates)

        total_weight = sum(weight for _, weight, _ in weighted_pools)
        threshold = random.uniform(0, total_weight)
        cumulative = 0.0

        selected_pool = weighted_pools[-1][2]
        for _, weight, pool in weighted_pools:
            cumulative += weight
            if threshold <= cumulative:
                selected_pool = pool
                break

        return random.choice(selected_pool)

    def _group_candidates_by_ring(self, candidates: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        groups: dict[str, list[dict[str, Any]]] = {"core": [], "premium": [], "guerrilla": []}
        for candidate in candidates:
            ring = str(candidate.get("ring") or "core").strip().lower()
            if ring not in groups:
                ring = "core"
            groups[ring].append(candidate)
        return groups

    def _extract_dispatch_ring_label(self, payload: dict[str, Any] | None) -> str:
        if not payload:
            return "unassigned"
        zone_tag = str(payload.get("dispatch_zone_tag") or payload.get("zone_tag") or "").strip()
        if zone_tag:
            return zone_tag
        ring = str(payload.get("dispatch_ring") or payload.get("ring") or "").strip().lower()
        return str(payload.get("dispatch_ring_label") or self.RING_LABELS.get(ring) or "unassigned")

    def _parse_distance(self, raw_distance: Any) -> int | None:
        try:
            value = int(str(raw_distance).strip())
        except (TypeError, ValueError):
            return None
        return value if value >= 0 else None

    def _zone_key_from_ring(self, ring: str) -> str:
        if ring == "premium":
            return "wealth_zone"
        if ring == "guerrilla":
            return "city_zone"
        return "core_zone"

    def _normalize_jitter_range(self, jitter_range: tuple[int, int]) -> tuple[int, int]:
        minimum, maximum = jitter_range
        minimum = max(0, int(minimum))
        maximum = max(0, int(maximum))
        if minimum > maximum:
            minimum, maximum = maximum, minimum
        return minimum, maximum

    def _launch_task(self, task: LocalTask) -> None:
        self._inflight_task_ids.add(task.id)
        runner = asyncio.create_task(self._run_dispatched_task(task), name=f"publish-task-{task.id}")
        self._inflight_tasks.add(runner)
        runner.add_done_callback(self._finalize_inflight_task)

    async def _run_dispatched_task(self, task: LocalTask) -> None:
        await self.execute_task(task)

    def _finalize_inflight_task(self, runner: asyncio.Task[None]) -> None:
        self._inflight_tasks.discard(runner)
        task_name = runner.get_name()
        if task_name.startswith("publish-task-"):
            try:
                self._inflight_task_ids.discard(int(task_name.removeprefix("publish-task-")))
            except ValueError:
                pass
        if runner.cancelled():
            return
        try:
            runner.result()
        except Exception:
            self.logger.exception("Runner exited with an unexpected error")

    async def _cancel_inflight_tasks(self) -> None:
        if not self._inflight_tasks:
            return
        runners = list(self._inflight_tasks)
        for runner in runners:
            runner.cancel()
        await asyncio.gather(*runners, return_exceptions=True)
        self._inflight_tasks.clear()
        self._inflight_task_ids.clear()
        self._busy_account_ids.clear()

    async def _sleep_with_dispatch_start_gap(self, dispatch_rules: Any) -> None:
        seconds = int(getattr(dispatch_rules, "dispatch_start_gap_seconds", 0) or 0)
        if seconds <= 0:
            return
        self.logger.info("[dispatch-gap] seconds=%s", seconds)
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return

    async def _sleep_with_account_cooldown(self, account_id: int) -> None:
        if self.account_cooldown_range == (0, 0):
            return
        dispatch_rules = dispatch_rule_store.load()
        minimum = int(getattr(dispatch_rules, "post_publish_cooldown_seconds_min", self.account_cooldown_range[0]) or 0)
        maximum = int(getattr(dispatch_rules, "post_publish_cooldown_seconds_max", self.account_cooldown_range[1]) or 0)
        minimum, maximum = self._normalize_jitter_range((minimum, maximum))
        if maximum <= 0:
            return
        seconds = random.randint(minimum, maximum)
        self.logger.info("[cooldown] account=%s seconds=%s", account_id, seconds)
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return

    async def _sleep_with_jitter(self) -> None:
        minimum, maximum = self.jitter_range
        if maximum <= 0:
            return
        seconds = random.randint(minimum, maximum)
        self.logger.debug("[jitter] seconds=%s", seconds)
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return

    def _truncate_failure_reason(self, reason: str) -> str:
        cleaned = reason.strip() or "Unknown failure"
        return cleaned[:2000]

    def _merge_publish_evidence(self, task: LocalTask, publish_result: dict[str, Any]) -> None:
        evidence = dict(task.copy_performance or {})
        for key in (
            "platform",
            "account_uid",
            "platform_work_id",
            "platform_status",
            "message",
            "debug_screenshot_path",
            "final_screenshot_path",
            "target_poi_name",
            "title",
        ):
            value = publish_result.get(key)
            if value is not None:
                evidence[key] = value
        evidence["publish_result"] = dict(publish_result)
        evidence["proof_status"] = "success"
        evidence["proof_recorded_at"] = utc_now().isoformat()
        task.copy_performance = evidence

    def _merge_publish_failure_evidence(self, task: LocalTask, reason: str) -> None:
        evidence = dict(task.copy_performance or {})
        evidence["failure_reason"] = self._truncate_failure_reason(reason)
        evidence["failure_stage"] = "publish"
        evidence["proof_status"] = "failed"
        evidence["proof_recorded_at"] = utc_now().isoformat()
        task.copy_performance = evidence

    def _apply_risk_cooldown_if_needed(self, db: Session, task: LocalTask, reason: str) -> None:
        account = task.account or (db.get(SocialAccount, task.account_id) if task.account_id else None)
        if account is None or not self._is_risk_failure_reason(reason):
            return

        dispatch_rules = dispatch_rule_store.load()
        cooldown_minutes = int(getattr(dispatch_rules, "risk_cooldown_minutes", 720) or 0)
        if cooldown_minutes <= 0:
            return

        cooldown_until = utc_now() + timedelta(minutes=cooldown_minutes)
        persona_config = dict(account.persona_config or {})
        persona_config["cooldown_until"] = cooldown_until.isoformat()
        persona_config["cooldown_reason"] = self._truncate_failure_reason(reason)
        account.persona_config = persona_config
        self.logger.warning(
            "[account-cooldown] account=%s cooldown_until=%s reason=%s",
            account.id,
            cooldown_until.isoformat(),
            str(reason)[:200],
        )

    def _apply_failure_circuit_breaker_if_needed(self, db: Session, task: LocalTask, reason: str) -> None:
        account = task.account or (db.get(SocialAccount, task.account_id) if task.account_id else None)
        if account is None or not self._is_publish_runtime_failure(reason):
            return

        dispatch_rules = dispatch_rule_store.load()
        threshold = int(getattr(dispatch_rules, "account_failure_circuit_breaker_threshold", 3) or 0)
        cooldown_minutes = int(getattr(dispatch_rules, "account_failure_circuit_breaker_cooldown_minutes", 720) or 0)
        persona_config = dict(account.persona_config or {})
        failure_count = int(persona_config.get("publish_failure_count") or 0) + 1
        persona_config["publish_failure_count"] = failure_count
        persona_config["last_publish_failure_reason"] = self._truncate_failure_reason(reason)
        persona_config["last_publish_failure_at"] = utc_now().isoformat()

        if threshold > 0 and cooldown_minutes > 0 and failure_count >= threshold:
            cooldown_until = utc_now() + timedelta(minutes=cooldown_minutes)
            persona_config["cooldown_until"] = cooldown_until.isoformat()
            persona_config["cooldown_reason"] = f"连续发布失败 {failure_count} 次，已自动暂停该账号。最近原因：{self._truncate_failure_reason(reason)}"
            self.logger.warning(
                "[account-circuit-breaker] account=%s failure_count=%s cooldown_until=%s reason=%s",
                account.id,
                failure_count,
                cooldown_until.isoformat(),
                str(reason)[:200],
            )

        account.persona_config = persona_config

    def _clear_account_publish_failure_state(self, db: Session, task: LocalTask) -> None:
        account = task.account or (db.get(SocialAccount, task.account_id) if task.account_id else None)
        if account is None:
            return
        persona_config = dict(account.persona_config or {})
        for key in ("publish_failure_count", "last_publish_failure_reason", "last_publish_failure_at"):
            persona_config.pop(key, None)
        account.persona_config = persona_config

    def _mark_account_login_failed_if_needed(self, db: Session, task: LocalTask, reason: str) -> None:
        normalized = str(reason or "").lower()
        if "login state is invalid" not in normalized and "not in a logged-in state" not in normalized:
            return
        account = task.account or (db.get(SocialAccount, task.account_id) if task.account_id else None)
        if account is None:
            return
        account.auth_status = "login_failed"
        account.last_synced_at = utc_now()
        self.logger.warning("[account-auth] account=%s marked login_failed after publish auth failure", account.id)

    def _is_risk_failure_reason(self, reason: str) -> bool:
        normalized = str(reason or "").lower()
        return any(keyword.lower() in normalized for keyword in self.RISK_FAILURE_KEYWORDS)

    def _is_publish_runtime_failure(self, reason: str) -> bool:
        normalized = str(reason or "").strip().lower()
        if not normalized:
            return True
        if normalized.startswith("publish_check_failed:"):
            return False
        if "no connected publishing account" in normalized:
            return False
        if "no connected account is available" in normalized:
            return False
        if "current time is outside active dispatch windows" in normalized:
            return False
        if "daily publish limit" in normalized or "min publish interval" in normalized:
            return False
        return True
