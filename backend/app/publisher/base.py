from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.models import LocalTask, SocialAccount


class BasePublisher(ABC):
    """Base adapter contract for platform-specific publishers."""

    platform_name = "base"

    def __init__(self, account_data: SocialAccount | None) -> None:
        self.account_data = account_data
        self.logger = logging.getLogger(f"{__name__}.{self.__class__.__name__}")

    @abstractmethod
    async def healthcheck(self) -> bool:
        """Return whether the current account session is healthy."""

    @abstractmethod
    async def ensure_login(self) -> bool:
        """Ensure the account is logged in and ready to publish."""

    @abstractmethod
    async def publish(self, task: LocalTask) -> dict[str, Any]:
        """Publish a task and return platform metadata such as work IDs."""


class MockPublisher(BasePublisher):
    """Temporary publisher used until real Playwright-based adapters land."""

    platform_name = "mock"

    async def healthcheck(self) -> bool:
        account_uid = getattr(self.account_data, "account_uid", "unknown-account")
        self.logger.info("Mock healthcheck passed for account=%s", account_uid)
        await asyncio.sleep(0)
        return True

    async def ensure_login(self) -> bool:
        account_uid = getattr(self.account_data, "account_uid", "unknown-account")
        self.logger.info("Mock ensure_login succeeded for account=%s", account_uid)
        await asyncio.sleep(0)
        return True

    async def publish(self, task: LocalTask) -> dict[str, Any]:
        platform = getattr(self.account_data, "platform", "mock")
        account_uid = getattr(self.account_data, "account_uid", "unknown-account")
        work_id = f"{platform}-work-{task.id}"
        published_at = datetime.now(timezone.utc).isoformat()

        self.logger.info(
            "Mock publish completed for task=%s platform=%s account=%s",
            task.id,
            platform,
            account_uid,
        )
        await asyncio.sleep(0)
        return {
            "platform": platform,
            "account_uid": account_uid,
            "platform_work_id": work_id,
            "published_at": published_at,
        }
