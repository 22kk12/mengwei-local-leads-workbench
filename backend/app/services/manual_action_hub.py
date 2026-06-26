from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass


logger = logging.getLogger(__name__)


class ManualActionFinalizeError(RuntimeError):
    """Raised when manual confirmation cannot be verified as a real publish success."""


class ManualActionSessionTimeoutError(ManualActionFinalizeError):
    """Raised when a manual action session does not resume in time."""


@dataclass(slots=True)
class ManualActionSession:
    task_id: int
    account_id: int
    resume_event: asyncio.Event
    waiter_task: asyncio.Task[None]
    resume_timeout_seconds: float


class ManualActionHub:
    """In-memory coordinator for tasks waiting on manual browser confirmation."""

    def __init__(self) -> None:
        self._sessions: dict[int, ManualActionSession] = {}
        self._waiting_account_ids: set[int] = set()
        self._lock = asyncio.Lock()

    async def register(
        self,
        *,
        task_id: int,
        account_id: int,
        finalize: Callable[[], Awaitable[None]],
        on_finalize_error: Callable[[Exception], Awaitable[None]] | None = None,
        resume_timeout_seconds: float = 24 * 60 * 60,
    ) -> None:
        if resume_timeout_seconds <= 0:
            raise ValueError("resume_timeout_seconds must be positive")

        async with self._lock:
            if task_id in self._sessions:
                raise RuntimeError(f"Manual action session already exists for task {task_id}")
            if account_id in self._waiting_account_ids:
                raise RuntimeError(f"Account {account_id} already has a pending manual action session")

            resume_event = asyncio.Event()
            waiter_task = asyncio.create_task(
                self._wait_and_finalize(
                    task_id=task_id,
                    account_id=account_id,
                    resume_event=resume_event,
                    finalize=finalize,
                    on_finalize_error=on_finalize_error,
                    resume_timeout_seconds=resume_timeout_seconds,
                ),
                name=f"manual-action-task-{task_id}",
            )
            self._sessions[task_id] = ManualActionSession(
                task_id=task_id,
                account_id=account_id,
                resume_event=resume_event,
                waiter_task=waiter_task,
                resume_timeout_seconds=resume_timeout_seconds,
            )
            self._waiting_account_ids.add(account_id)

    async def resume(self, task_id: int) -> bool:
        async with self._lock:
            session = self._sessions.get(task_id)
            if session is None:
                return False
            session.resume_event.set()
            return True

    def has_task(self, task_id: int) -> bool:
        return task_id in self._sessions

    def is_account_waiting(self, account_id: int | None) -> bool:
        return account_id is not None and account_id in self._waiting_account_ids

    async def reset(self) -> None:
        """Cancel all in-memory sessions so startup/tests can begin from a clean state."""

        async with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            self._waiting_account_ids.clear()

        for session in sessions:
            session.waiter_task.cancel()

        for session in sessions:
            try:
                await session.waiter_task
            except asyncio.CancelledError:
                continue

    async def _wait_and_finalize(
        self,
        *,
        task_id: int,
        account_id: int,
        resume_event: asyncio.Event,
        finalize: Callable[[], Awaitable[None]],
        on_finalize_error: Callable[[Exception], Awaitable[None]] | None,
        resume_timeout_seconds: float,
    ) -> None:
        try:
            # [Core Logic] Manual confirmation runs in a detached task so scheduler slots
            # are released while the browser waits for the human to finish the publish step.
            try:
                await asyncio.wait_for(resume_event.wait(), timeout=resume_timeout_seconds)
            except asyncio.TimeoutError:
                timeout_error = ManualActionSessionTimeoutError(
                    f"Manual action session timed out after {resume_timeout_seconds:.0f} seconds"
                )
                logger.warning(
                    "Manual action session timed out for task=%s account=%s after %.0f seconds",
                    task_id,
                    account_id,
                    resume_timeout_seconds,
                )
                if on_finalize_error is not None:
                    try:
                        await on_finalize_error(timeout_error)
                    except Exception:
                        logger.exception(
                            "Manual action timeout handler failed for task=%s account=%s",
                            task_id,
                            account_id,
                        )
                return
            await finalize()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Manual action finalizer failed for task=%s account=%s", task_id, account_id)
            if on_finalize_error is not None:
                try:
                    await on_finalize_error(exc)
                except Exception:
                    logger.exception(
                        "Manual action failure handler failed for task=%s account=%s",
                        task_id,
                        account_id,
                    )
        finally:
            async with self._lock:
                self._sessions.pop(task_id, None)
                self._waiting_account_ids.discard(account_id)


manual_action_hub = ManualActionHub()
