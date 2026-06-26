from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable

from app.core.config import Settings, get_settings
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.session import resolve_session
from app.models import (
    LOCAL_TASK_STATUS_FAILED,
    LOCAL_TASK_STATUS_PUBLISHING,
    LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
    LocalTask,
)
from app.services.lead_monitor import LeadMonitor
from app.services.manual_action_hub import manual_action_hub
from app.services.scheduler import TaskScheduler


SchedulerFactory = Callable[[], TaskScheduler]
MonitorFactory = Callable[[], LeadMonitor]
SessionFactory = Callable[[], Session]


class ServiceRuntimeController:
    """Coordinate singleton lifecycle for scheduler and lead-monitor services."""

    def __init__(
        self,
        *,
        scheduler_factory: SchedulerFactory | None = None,
        monitor_factory: MonitorFactory | None = None,
        session_factory: SessionFactory | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.logger = logger or logging.getLogger(__name__)
        self._lock = asyncio.Lock()
        self._settings = get_settings()
        self._scheduler_factory = scheduler_factory or self._build_scheduler
        self._monitor_factory = monitor_factory or self._build_monitor
        self._session_factory = session_factory or resolve_session
        self._scheduler: TaskScheduler | None = None
        self._scheduler_task: asyncio.Task[None] | None = None
        self._monitor: LeadMonitor | None = None
        self._monitor_task: asyncio.Task[None] | None = None

    def configure(
        self,
        *,
        settings: Settings | None = None,
        scheduler_factory: SchedulerFactory | None = None,
        monitor_factory: MonitorFactory | None = None,
        session_factory: SessionFactory | None = None,
    ) -> None:
        """Refresh runtime settings or override factories."""

        if settings is not None:
            self._settings = settings
        if scheduler_factory is not None:
            self._scheduler_factory = scheduler_factory
        if monitor_factory is not None:
            self._monitor_factory = monitor_factory
        if session_factory is not None:
            self._session_factory = session_factory

    async def apply_startup(self) -> dict[str, dict[str, bool]]:
        """Start background services enabled by current startup settings."""

        await self._sweep_orphaned_manual_tasks()
        if self._settings.scheduler_autostart:
            await self.toggle_scheduler(True)
        if self._settings.monitor_autostart:
            await self.toggle_monitor(True)
        return await self.get_status()

    async def shutdown(self) -> None:
        """Stop all managed services and wait for them to exit."""

        async with self._lock:
            await self._stop_scheduler_locked()
            await self._stop_monitor_locked()
        await manual_action_hub.reset()

    async def toggle_scheduler(self, active: bool) -> dict[str, bool]:
        """Start or stop the publishing scheduler."""

        async with self._lock:
            if active:
                await self._ensure_scheduler_started_locked()
            else:
                await self._stop_scheduler_locked()
            return self._get_service_snapshot_locked("scheduler")

    async def toggle_monitor(self, active: bool) -> dict[str, bool]:
        """Start or stop the lead monitor."""

        async with self._lock:
            if active:
                await self._ensure_monitor_started_locked()
            else:
                await self._stop_monitor_locked()
            return self._get_service_snapshot_locked("monitor")

    async def get_status(self) -> dict[str, dict[str, bool]]:
        """Return the live status of both background services."""

        async with self._lock:
            scheduler_status = self._get_service_snapshot_locked("scheduler")
            monitor_status = self._get_service_snapshot_locked("monitor")
        queue_status, recent_failures, pending_warnings = await asyncio.to_thread(self._collect_runtime_health_sync)
        return {
                "scheduler": scheduler_status,
                "monitor": monitor_status,
                "queue": queue_status,
                "recent_failures": recent_failures,
                "pending_task_warnings": pending_warnings,
            }

    def _collect_runtime_health_sync(self) -> tuple[dict[str, int], list[dict[str, object]], list[dict[str, object]]]:
        with self._session_factory() as db:
            queue_status = self._collect_queue_status_sync(db)
            recent_failures = self._collect_recent_failures_sync(db)
            pending_warnings = self._collect_pending_task_warnings_sync(db)
            return queue_status, recent_failures, pending_warnings

    def _collect_queue_status_sync(self, db: Session) -> dict[str, int]:
        counts = {
            "pending": 0,
            "scheduled": 0,
            "publishing": 0,
            "waiting_manual_action": 0,
            "published": 0,
            "failed": 0,
            "cancelled": 0,
        }
        statement = select(LocalTask.status, func.count()).group_by(LocalTask.status)
        for status, count in db.execute(statement).all():
            if status in counts:
                counts[status] = int(count or 0)
        counts["total"] = sum(counts.values())
        return counts

    def _collect_recent_failures_sync(self, db: Session) -> list[dict[str, object]]:
        tasks = (
            db.query(LocalTask)
            .filter(LocalTask.status == LOCAL_TASK_STATUS_FAILED)
            .order_by(LocalTask.created_at.desc(), LocalTask.id.desc())
            .limit(5)
            .all()
        )
        return [
            {
                "id": task.id,
                "account_id": task.account_id,
                "status": task.status,
                "failure_reason": task.failure_reason,
                "target_city": task.target_city,
                "target_zone_tag": task.target_zone_tag,
                "created_at": task.created_at,
            }
            for task in tasks
        ]

    def _collect_pending_task_warnings_sync(self, db: Session) -> list[dict[str, object]]:
        tasks = (
            db.query(LocalTask)
            .filter(LocalTask.status.in_(("pending", "scheduled")))
            .order_by(LocalTask.created_at.asc(), LocalTask.id.asc())
            .limit(20)
            .all()
        )
        warnings: list[dict[str, object]] = []
        for task in tasks:
            warning_codes = self._task_readiness_warning_codes(task)
            if not warning_codes:
                continue
            warnings.append(
                {
                    "id": task.id,
                    "account_id": task.account_id,
                    "target_platform": task.target_platform,
                    "status": task.status,
                    "target_city": task.target_city,
                    "target_zone_tag": task.target_zone_tag,
                    "warning_codes": warning_codes,
                    "message": self._format_task_readiness_warning(warning_codes),
                }
            )
            if len(warnings) >= 10:
                break
        return warnings

    def _task_readiness_warning_codes(self, task: LocalTask) -> list[str]:
        codes: list[str] = []
        if task.account_id is None:
            codes.append("missing_account")
        if not task.account_display_name:
            codes.append("missing_account_display")
        if not task.copy_id and not task.script_variant_id:
            codes.append("missing_copy_binding")
        if not task.persona_snapshot:
            codes.append("missing_persona")
        if not task.target_poi_name and not task.target_poi_id:
            codes.append("missing_poi")
        if not task.target_city or not task.target_zone_tag:
            codes.append("missing_zone")
        return codes

    def _format_task_readiness_warning(self, codes: list[str]) -> str:
        labels = {
            "missing_account": "未绑定发布账号",
            "missing_account_display": "缺少账号展示信息",
            "missing_copy_binding": "缺少文案编号",
            "missing_persona": "缺少账号人设快照",
            "missing_poi": "未预绑定POI",
            "missing_zone": "缺少城市或区域",
        }
        return " / ".join(labels.get(code, code) for code in codes)

    async def _ensure_scheduler_started_locked(self) -> None:
        if self._is_task_running(self._scheduler_task):
            return

        self._scheduler = self._scheduler_factory()
        self._scheduler_task = asyncio.create_task(
            self._scheduler.start_loop(),
            name="matrix-task-scheduler",
        )
        self.logger.info("Runtime controller started task scheduler")

    async def _ensure_monitor_started_locked(self) -> None:
        if self._is_task_running(self._monitor_task):
            return

        self._monitor = self._monitor_factory()
        self._monitor_task = asyncio.create_task(
            self._monitor.start_loop(),
            name="matrix-lead-monitor",
        )
        self.logger.info("Runtime controller started lead monitor")

    async def _stop_scheduler_locked(self) -> None:
        scheduler = self._scheduler
        scheduler_task = self._scheduler_task
        self._scheduler = None
        self._scheduler_task = None

        if scheduler is None and scheduler_task is None:
            return

        if scheduler is not None:
            scheduler.request_stop()
        await self._await_task_shutdown(scheduler_task, "scheduler")
        self.logger.info("Runtime controller stopped task scheduler")

    async def _stop_monitor_locked(self) -> None:
        monitor = self._monitor
        monitor_task = self._monitor_task
        self._monitor = None
        self._monitor_task = None

        if monitor is None and monitor_task is None:
            return

        if monitor is not None:
            monitor.request_stop()
        await self._await_task_shutdown(monitor_task, "monitor")
        self.logger.info("Runtime controller stopped lead monitor")

    async def _await_task_shutdown(self, task: asyncio.Task[None] | None, service_name: str) -> None:
        if task is None:
            return

        try:
            await asyncio.wait_for(task, timeout=5)
        except asyncio.TimeoutError:
            self.logger.warning("%s shutdown timed out; cancelling task", service_name)
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        except asyncio.CancelledError:
            raise
        except Exception:
            self.logger.exception("%s task exited with an unexpected error during shutdown", service_name)

    def _get_service_snapshot_locked(self, service_name: str) -> dict[str, bool]:
        if service_name == "scheduler":
            running = self._is_task_running(self._scheduler_task)
            return {"active": running, "task_running": running}
        if service_name == "monitor":
            running = self._is_task_running(self._monitor_task)
            return {"active": running, "task_running": running}
        raise ValueError(f"Unsupported service name: {service_name}")

    def _build_scheduler(self) -> TaskScheduler:
        return TaskScheduler(
            poll_interval=self._settings.scheduler_poll_interval_seconds,
            batch_size=self._settings.scheduler_batch_size,
        )

    def _build_monitor(self) -> LeadMonitor:
        return LeadMonitor(poll_interval=self._settings.monitor_interval_seconds)

    def _is_task_running(self, task: asyncio.Task[None] | None) -> bool:
        return task is not None and not task.done()

    async def _sweep_orphaned_manual_tasks(self) -> None:
        # [Core Logic] Cold-start sweeper prevents in-flight publish states from hanging forever
        # after a process crash or restart.
        await manual_action_hub.reset()
        swept = await asyncio.to_thread(self._sweep_orphaned_manual_tasks_sync)
        if swept:
            self.logger.warning("Cold-start sweeper marked %s orphaned in-flight tasks as failed", swept)

    def _sweep_orphaned_manual_tasks_sync(self) -> int:
        with self._session_factory() as db:
            tasks = list(
                db.query(LocalTask)
                .filter(LocalTask.status.in_((LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION, LOCAL_TASK_STATUS_PUBLISHING)))
                .all()
            )
            for task in tasks:
                previous_status = task.status
                task.status = LOCAL_TASK_STATUS_FAILED
                if previous_status == LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION:
                    task.failure_reason = "Process terminated during manual action session"
                else:
                    task.failure_reason = "Process terminated during publishing session"
            db.commit()
            return len(tasks)


service_runtime = ServiceRuntimeController()
