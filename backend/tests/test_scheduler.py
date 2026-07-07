from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import app.services.scheduler as scheduler_module
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine
from app.models import (
    AccountPOILock,
    LICENSE_ROLE_CLIENT,
    LICENSE_STATUS_ACTIVE,
    LOCAL_TASK_STATUS_FAILED,
    LOCAL_TASK_STATUS_PENDING,
    LOCAL_TASK_STATUS_PUBLISHED,
    LOCAL_TASK_STATUS_SCHEDULED,
    LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
    LicenseCode,
    LocalPOIAsset,
    LocalTask,
    Merchant,
    SocialAccount,
)
from app.publisher import BasePublisher, WeChatChannelsWebPublisher, XiaohongshuLoginPublisher
from app.schemas.system import DispatchRulePayload
from app.services import TaskScheduler
from app.services.dispatch_rules import DispatchRuleStore


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def test_scheduler_builds_publishers_for_channels_and_xiaohongshu() -> None:
    scheduler = TaskScheduler()
    channels_account = SocialAccount(id=101, platform="wechat_channels_web", account_uid="channels-route")
    xhs_account = SocialAccount(id=102, platform="xiaohongshu", account_uid="xhs-route")

    assert isinstance(scheduler._build_publisher(channels_account), WeChatChannelsWebPublisher)
    assert isinstance(scheduler._build_publisher(xhs_account), XiaohongshuLoginPublisher)


class SuccessfulPublisher(BasePublisher):
    async def healthcheck(self) -> bool:
        return True

    async def ensure_login(self) -> bool:
        return True

    async def publish(self, task: LocalTask) -> dict[str, str]:
        return {
            "platform_work_id": f"published-{task.id}",
            "platform_status": "published",
            "final_screenshot_path": f"C:/logs/success/task-{task.id}.png",
            "debug_screenshot_path": f"C:/logs/upload/task-{task.id}.png",
            "title": f"published title {task.id}",
        }


class FailingPublisher(BasePublisher):
    async def healthcheck(self) -> bool:
        return True

    async def ensure_login(self) -> bool:
        return True

    async def publish(self, task: LocalTask) -> dict[str, str]:
        raise RuntimeError(f"mock publish failed for task {task.id}")


class HangingPublisher(BasePublisher):
    async def healthcheck(self) -> bool:
        return True

    async def ensure_login(self) -> bool:
        return True

    async def publish(self, task: LocalTask) -> dict[str, str]:
        await asyncio.sleep(60)
        return {"platform_work_id": f"late-{task.id}"}


class HangingHealthcheckPublisher(BasePublisher):
    async def healthcheck(self) -> bool:
        await asyncio.sleep(60)
        return True

    async def ensure_login(self) -> bool:
        return True

    async def publish(self, task: LocalTask) -> dict[str, str]:
        return {"platform_work_id": f"should-not-publish-{task.id}"}


class UnhealthyPublisher(BasePublisher):
    ensure_login_called = False

    async def healthcheck(self) -> bool:
        return False

    async def ensure_login(self) -> bool:
        self.ensure_login_called = True
        return True

    async def publish(self, task: LocalTask) -> dict[str, str]:
        return {"platform_work_id": f"should-not-publish-{task.id}"}


def test_scheduler_blocks_task_before_publisher_when_publish_check_fails(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "publish-check-gate.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "publish-check-gate-rules.json")
    publish_called = False

    class TrackingPublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            nonlocal publish_called
            publish_called = True
            return {"platform_work_id": f"should-not-publish-{task.id}"}

    try:
        task_id = seed_task(
            session_factory,
            target_poi_id="existing-poi",
            video_path=str(workspace_tmp_path / "missing-output.mp4"),
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: TrackingPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        assert publish_called is False
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "missing_video" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_execute_task_marks_task_as_published(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "published.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "published-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        assert [task.id for task in tasks] == [task_id]

        result = asyncio.run(scheduler.execute_task(tasks[0]))
        assert result["platform_work_id"] == f"published-{task_id}"

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
            assert task.published_at is not None
            assert task.retry_count == 0
            assert task.copy_performance["platform_work_id"] == f"published-{task_id}"
            assert task.copy_performance["platform_status"] == "published"
            assert task.copy_performance["final_screenshot_path"].endswith(f"task-{task_id}.png")
            assert task.copy_performance["title"] == f"published title {task_id}"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_execute_task_marks_failures_and_increments_retry(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "failed.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "failed-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: FailingPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert task.retry_count == 1
            assert "mock publish failed" in str(task.failure_reason)
            assert task.copy_performance["failure_reason"] == "mock publish failed for task 1"
            assert task.copy_performance["failure_stage"] == "publish"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_does_not_requeue_already_published_task_on_late_cancel(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "published-late-cancel.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "published-late-cancel-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))
        assert result["platform_work_id"] == f"published-{task_id}"

        scheduler._requeue_cancelled_task_sync(task_id)

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
            assert task.published_at is not None
            assert task.failure_reason is None
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_does_not_wait_for_login_during_publish_dispatch(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "unhealthy-no-login-wait.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "unhealthy-no-login-wait-rules.json")
    publisher = UnhealthyPublisher(None)
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: publisher,
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        assert publisher.ensure_login_called is False
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "login state is invalid" in str(task.failure_reason)
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            assert account.auth_status == "login_failed"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_execute_task_times_out_hanging_publisher(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "publish-timeout.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "publish-timeout-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: HangingPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
            publish_timeout_seconds=0.01,
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert task.retry_count == 1
            assert "timed out" in str(task.failure_reason).lower() or "timeout" in str(task.failure_reason).lower()
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_execute_task_times_out_hanging_healthcheck(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "healthcheck-timeout.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "healthcheck-timeout-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            scheduled_at=utc_now() - timedelta(seconds=5),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: HangingHealthcheckPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
            publish_timeout_seconds=0.01,
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert task.retry_count == 1
            assert "timed out" in str(task.failure_reason).lower() or "timeout" in str(task.failure_reason).lower()
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_loop_promotes_scheduled_tasks_and_processes_them(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "loop.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "loop-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            status=LOCAL_TASK_STATUS_SCHEDULED,
            scheduled_at=utc_now() - timedelta(seconds=1),
            target_poi_id="existing-poi",
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            poll_interval=1,
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        async def run_scheduler_once() -> None:
            runner = asyncio.create_task(scheduler.start_loop())
            try:
                deadline = asyncio.get_running_loop().time() + 2
                while asyncio.get_running_loop().time() < deadline:
                    with session_factory() as db:
                        task = db.get(LocalTask, task_id)
                        if task is not None and task.status == LOCAL_TASK_STATUS_PUBLISHED:
                            return
                    await asyncio.sleep(0.05)
                raise AssertionError("Scheduler did not publish the scheduled task before timeout")
            finally:
                scheduler.request_stop()
                await asyncio.wait_for(runner, timeout=2)

        asyncio.run(run_scheduler_once())

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_promotes_due_local_naive_scheduled_tasks(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "local-naive-scheduled.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "local-naive-scheduled-rules.json")
    try:
        local_now = datetime.now(TaskScheduler.LOCAL_TIMEZONE).replace(tzinfo=None)
        task_id = seed_task(
            session_factory,
            status=LOCAL_TASK_STATUS_SCHEDULED,
            scheduled_at=local_now - timedelta(minutes=1),
        )
        scheduler = TaskScheduler(
            session_factory=session_factory,
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        activated = asyncio.run(scheduler.activate_scheduled_tasks())

        assert activated == 1
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PENDING
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_routes_douyin_tasks_and_injects_account_poi(workspace_tmp_path, monkeypatch) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "douyin-route.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "douyin-rules.json")
    published_poi: dict[str, str | None] = {}
    poi_choices = [
        {"name": "Jianye CBD", "ring": "core", "zone_key": "core_zone", "location": "118.700000,32.000000"},
        {"name": "Hexi Plaza", "ring": "premium", "zone_key": "wealth_zone", "location": "118.710000,32.010000"},
    ]

    class RoutedDouyinPublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            published_poi["value"] = task.target_poi_id
            return {"platform_work_id": f"douyin-{task.id}"}

    try:
        task_id = seed_task(
            session_factory,
            platform="douyin",
            poi_data=poi_choices,
        )
        monkeypatch.setattr(scheduler_module, "DouyinPlaywrightPublisher", RoutedDouyinPublisher)
        monkeypatch.setattr(scheduler_module.random, "uniform", lambda a, b: 0.1)
        monkeypatch.setattr(
            scheduler_module.random,
            "choice",
            lambda items: next(item for item in items if item["name"] == "Jianye CBD"),
        )

        scheduler = TaskScheduler(session_factory=session_factory, jitter_range=(0, 0), account_cooldown_range=(0, 0))
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"douyin-{task_id}"
        assert published_poi["value"] == "Jianye CBD"
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.target_poi_id == "Jianye CBD"
            assert task.target_poi_name == "Jianye CBD"
            assert task.target_poi_payload["dispatch_strategy"] == "zone_random_pool"
            assert task.target_poi_payload["dispatch_city"] == "Nanjing"
            assert task.target_poi_payload["dispatch_zone_tag"] == "Jianye"
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_adds_zone_fallback_candidates_for_preassigned_poi(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "preassigned-poi-fallback.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "preassigned-poi-fallback-rules.json")
    try:
        task_id = seed_task(
            session_factory,
            target_poi_id="Existing POI",
            poi_data=[
                {"id": "fallback-1", "name": "Fallback Plaza", "location": "118.1,32.1"},
                {"id": "fallback-2", "name": "Fallback Garden", "location": "118.2,32.2"},
            ],
        )
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            task.target_poi_name = "Existing POI"
            db.commit()
        scheduler = TaskScheduler(session_factory=session_factory, jitter_range=(0, 0), account_cooldown_range=(0, 0))

        scheduler._inject_lbs_poi_sync(task_id)

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            candidates = task.target_poi_payload["poi_fallback_candidates"]
            assert {candidate["name"] for candidate in candidates} == {"Fallback Plaza", "Fallback Garden"}
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_uses_account_target_zone_to_pick_matching_poi(workspace_tmp_path, monkeypatch) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "zone-pick.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "zone-pick-rules.json")
    poi_choices = [
        {"name": "核心地标", "ring": "core", "zone_key": "core_zone", "location": "118.70,32.00"},
        {"name": "高净值地标", "ring": "premium", "zone_key": "wealth_zone", "location": "118.71,32.01"},
        {"name": "游击地标", "ring": "guerrilla", "zone_key": "city_zone", "location": "118.72,32.02"},
    ]

    class ZonePublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            return {"platform_work_id": f"zone-{task.id}"}

    try:
        task_id = seed_task(
            session_factory,
            platform="douyin",
            poi_data=poi_choices,
            target_zone="wealth_zone",
        )
        monkeypatch.setattr(scheduler_module, "DouyinPlaywrightPublisher", ZonePublisher)
        monkeypatch.setattr(
            scheduler_module.random,
            "choice",
            lambda items: next(item for item in items if item["name"] == "高净值地标"),
        )

        scheduler = TaskScheduler(session_factory=session_factory, jitter_range=(0, 0), account_cooldown_range=(0, 0))
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"zone-{task_id}"
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.target_poi_name == "高净值地标"
            assert task.target_poi_payload["dispatch_strategy"] == "zone_random_pool"
            assert task.target_poi_payload["dispatch_zone_tag"] == "Jianye"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()

def test_scheduler_global_pool_task_is_claimed_by_connected_account(workspace_tmp_path, monkeypatch) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "global-pool.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "global-pool-rules.json")
    published: dict[str, int | str | None] = {}
    poi_choices = [
        {"name": "本地城市云龙万达", "ring": "core", "zone_key": "core_zone", "location": "117.200000,34.260000"},
    ]

    class PoolPublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            published["account_id"] = task.account_id
            published["poi"] = task.target_poi_name
            return {"platform_work_id": f"global-{task.id}"}

    try:
        task_id, account_id = seed_global_pool_task(session_factory, poi_data=poi_choices)

        def pick_account_or_poi(items):
            first_item = items[0]
            if isinstance(first_item, SocialAccount):
                return first_item
            return next(item for item in items if item["name"] == "本地城市云龙万达")

        monkeypatch.setattr(
            scheduler_module.random,
            "choice",
            pick_account_or_poi,
        )

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: PoolPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"global-{task_id}"
        assert published["account_id"] == account_id
        assert published["poi"] == "本地城市云龙万达"
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.account_id == account_id
            assert task.status == LOCAL_TASK_STATUS_PUBLISHED
            assert task.target_poi_name == "本地城市云龙万达"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()

def test_scheduler_city_level_account_can_claim_any_zone_task(workspace_tmp_path, monkeypatch) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "city-level-account.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "city-level-account-rules.json")
    published: dict[str, int | None] = {}

    class CityPublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            published["account_id"] = task.account_id
            return {"platform_work_id": f"city-{task.id}"}

    try:
        task_id, account_id = seed_global_pool_task(
            session_factory,
            poi_data=[
                {
                    "id": "yunlong-poi-001",
                    "name": "Xuzhou Yunlong POI",
                    "location": "117.200000,34.260000",
                }
            ],
        )
        with session_factory() as db:
            account = db.get(SocialAccount, account_id)
            assert account is not None
            account.area_keyword = None
            db.commit()

        monkeypatch.setattr(scheduler_module.random, "choice", lambda items: items[0])

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: CityPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"city-{task_id}"
        assert published["account_id"] == account_id
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()

def test_scheduler_global_pool_waits_when_no_connected_account(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "global-waiting.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "global-waiting-rules.json")
    try:
        task_id, _ = seed_global_pool_task(session_factory, account_status="pending")
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.account_id is None
            assert task.status == LOCAL_TASK_STATUS_PENDING
            assert task.scheduled_at is not None
            assert TaskScheduler._normalize_schedule_time(task.scheduled_at) > utc_now()
            assert "Xuzhou/Yunlong" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_prefers_account_locked_poi_over_random_pool(workspace_tmp_path, monkeypatch) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "locked-poi.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "locked-poi-rules.json")

    class LockedPoiPublisher(BasePublisher):
        async def healthcheck(self) -> bool:
            return True

        async def ensure_login(self) -> bool:
            return True

        async def publish(self, task: LocalTask) -> dict[str, str]:
            return {"platform_work_id": f"locked-{task.id}"}

    try:
        task_id = seed_task(
            session_factory,
            platform="douyin",
            target_poi_id=None,
        )
        active_license_id = scheduler_module.get_active_license_id()
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.account_id is not None

            asset = LocalPOIAsset(
                license_id=active_license_id,
                city="Nanjing",
                zone_tag="Jianye",
                poi_id="locked-poi-001",
                name="Locked Community",
                address="Locked Road 1",
                location="118.70,32.00",
            )
            db.add(asset)
            db.flush()
            db.add(
                AccountPOILock(
                    account_id=task.account_id,
                    poi_asset_id=asset.id,
                    expire_at=utc_now() + timedelta(hours=2),
                )
            )
            db.commit()

        monkeypatch.setattr(scheduler_module, "DouyinPlaywrightPublisher", LockedPoiPublisher)
        monkeypatch.setattr(
            scheduler_module.random,
            "choice",
            lambda items: {
                "id": "random-poi-001",
                "name": "Random Plaza",
                "address": "Random Road",
                "location": "118.80,32.10",
                "city": "Nanjing",
                "zone_tag": "Jianye",
            },
        )

        scheduler = TaskScheduler(
            session_factory=session_factory,
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"locked-{task_id}"
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.target_poi_name == "Locked Community"
            assert task.target_poi_payload["dispatch_strategy"] == "account_poi_lock"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_normalizes_poi_candidates_from_json_string() -> None:
    scheduler = TaskScheduler(jitter_range=(0, 0), account_cooldown_range=(0, 0))

    candidates = scheduler._normalize_poi_candidates('["Jianye CBD", "Hexi Plaza"]')

    assert [item["name"] for item in candidates] == ["Jianye CBD", "Hexi Plaza"]
    assert {item["zone_key"] for item in candidates} == {"core_zone"}


def test_scheduler_marks_unknown_platform_as_failed(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "fallback.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "fallback-rules.json")
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.platform = "unknown-platform"
            db.commit()

        scheduler = TaskScheduler(session_factory=session_factory, jitter_range=(0, 0), account_cooldown_range=(0, 0))
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        assert "does not support real publishing" in result["error"]
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "does not support real publishing" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_selects_account_matching_task_target_platform(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "platform-routed.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "platform-routed-rules.json")
    timestamp = utc_now().timestamp()
    try:
        active_license_id = scheduler_module.get_active_license_id()
        video_path = workspace_tmp_path / "platform-route.mp4"
        video_path.write_bytes(b"fake platform routed video")
        with session_factory() as db:
            merchant = Merchant(name=f"merchant-platform-routed-{timestamp}")
            db.add(merchant)
            douyin_account = SocialAccount(
                merchant=merchant,
                license_id=active_license_id,
                platform="douyin",
                account_uid=f"douyin-platform-{timestamp}",
                target_city="Nanjing",
                area_keyword="Jianye",
                auth_status="connected",
            )
            channels_account = SocialAccount(
                merchant=merchant,
                license_id=active_license_id,
                platform="wechat_channels_web",
                account_uid=f"channels-platform-{timestamp}",
                target_city="Nanjing",
                area_keyword="Jianye",
                auth_status="connected",
            )
            task = LocalTask(
                license_id=active_license_id,
                original_video_path=str(video_path),
                obfuscated_video_path=str(video_path),
                obfuscated_video_md5="platform-route-md5",
                fission_text="platform routed task",
                status=LOCAL_TASK_STATUS_PENDING,
                target_city="Nanjing",
                target_zone_tag="Jianye",
                target_poi_id="existing-poi",
                target_platform="wechat_channels_web",
            )
            db.add_all([douyin_account, channels_account, task])
            db.commit()
            db.refresh(task)
            task_id = task.id
            channels_account_id = channels_account.id

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["platform_work_id"] == f"published-{task_id}"
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.account_id == channels_account_id
            assert task.target_platform == "wechat_channels_web"
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_allows_xiaohongshu_delivery_platform_but_keeps_publish_gates(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "xhs-route.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "xhs-rules.json")

    try:
        task_id = seed_task(session_factory, platform="xiaohongshu")

        scheduler = TaskScheduler(session_factory=session_factory, jitter_range=(0, 0), account_cooldown_range=(0, 0))
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        assert "publish_check_failed" in result["error"]
        assert "does not support real publishing" not in result["error"]
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_keeps_risk_account_pending(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "risk-account.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "risk-rules.json")
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.persona_config = {"account_level": "risk_account"}
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_PENDING
            assert task.scheduled_at is not None
            assert TaskScheduler._normalize_schedule_time(task.scheduled_at) > utc_now()
            assert "risk_account" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_blocks_new_account_after_one_daily_publish(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "new-daily-limit.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "new-daily-rules.json")
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.persona_config = {"account_level": "new_account"}
            add_published_task_for_account(db, account)
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "daily limit 1" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_blocks_normal_account_after_daily_limit(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "normal-daily-limit.db")
    previous_store = use_dispatch_rules(
        workspace_tmp_path / "normal-daily-rules.json",
        DispatchRulePayload(
            matrix_daily_publish_limit=99,
            active_start="00:00",
            active_end="23:59",
        ),
    )
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.persona_config = {"account_level": "normal_account"}
            add_published_task_for_account(db, account)
            add_published_task_for_account(db, account)
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "daily limit 2" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_blocks_account_before_min_publish_interval(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "min-interval.db")
    previous_store = use_dispatch_rules(
        workspace_tmp_path / "min-interval-rules.json",
        DispatchRulePayload(
            daily_account_limit=3,
            daily_publish_limit_per_account=3,
            matrix_daily_publish_limit=99,
            active_start="00:00",
            active_end="23:59",
        ),
    )
    try:
        task_id = seed_task(session_factory, platform="douyin")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.persona_config = {"account_level": "normal_account"}
            add_published_task_for_account(db, account, published_at=utc_now() - timedelta(hours=1))
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "min publish interval" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_blocks_when_matrix_daily_limit_reached(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "matrix-daily-limit.db")
    previous_store = use_dispatch_rules(
        workspace_tmp_path / "matrix-daily-rules.json",
        DispatchRulePayload(
            daily_account_limit=3,
            daily_publish_limit_per_account=3,
            matrix_daily_publish_limit=1,
            active_start="00:00",
            active_end="23:59",
        ),
    )
    try:
        task_id = seed_task(session_factory, platform="douyin")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            add_published_task_for_account(db, account, published_at=utc_now())
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "matrix daily publish limit" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_blocks_account_in_cooldown(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "cooldown.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "cooldown-rules.json")
    try:
        task_id = seed_task(session_factory, platform="douyin")
        cooldown_until = utc_now() + timedelta(hours=2)
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            account.persona_config = {"account_level": "normal_account", "cooldown_until": cooldown_until.isoformat()}
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "cooldown_until" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_applies_account_cooldown_after_risk_failure(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "risk-failure-cooldown.db")
    previous_store = use_dispatch_rules(
        workspace_tmp_path / "risk-failure-cooldown-rules.json",
        DispatchRulePayload(
            daily_account_limit=20,
            daily_publish_limit_per_account=20,
            matrix_daily_publish_limit=99,
            active_start="00:00",
            active_end="23:59",
            risk_cooldown_minutes=30,
            post_publish_cooldown_seconds_min=0,
            post_publish_cooldown_seconds_max=0,
        ),
    )
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: FailingPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            assert "cooldown_until" not in dict(account.persona_config or {})

        class LoginFailedPublisher(FailingPublisher):
            async def publish(self, task: LocalTask) -> dict[str, str]:
                raise RuntimeError("login verification captcha required")

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            task.status = LOCAL_TASK_STATUS_PENDING
            task.failure_reason = None
            db.commit()

        retry_scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: LoginFailedPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        retry_tasks = asyncio.run(retry_scheduler.fetch_pending_tasks())
        retry_result = asyncio.run(retry_scheduler.execute_task(retry_tasks[0]))

        assert retry_result["status"] == LOCAL_TASK_STATUS_FAILED
        with session_factory() as db:
            retry_task = db.get(LocalTask, task_id)
            assert retry_task is not None
            account = db.get(SocialAccount, retry_task.account_id)
            assert account is not None
            persona = dict(account.persona_config or {})
            assert "cooldown_until" in persona
            assert "captcha" in persona["cooldown_reason"]
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_circuit_breaks_account_after_consecutive_publish_failures(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "consecutive-failure-circuit.db")
    previous_store = use_dispatch_rules(
        workspace_tmp_path / "consecutive-failure-circuit-rules.json",
        DispatchRulePayload(
            daily_account_limit=20,
            daily_publish_limit_per_account=20,
            matrix_daily_publish_limit=99,
            active_start="00:00",
            active_end="23:59",
            account_failure_circuit_breaker_threshold=2,
            account_failure_circuit_breaker_cooldown_minutes=45,
            post_publish_cooldown_seconds_min=0,
            post_publish_cooldown_seconds_max=0,
        ),
    )
    try:
        task_id = seed_task(session_factory, platform="douyin", target_poi_id="existing-poi")
        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: FailingPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )

        for _ in range(2):
            tasks = asyncio.run(scheduler.fetch_pending_tasks())
            result = asyncio.run(scheduler.execute_task(tasks[0]))
            assert result["status"] == LOCAL_TASK_STATUS_FAILED
            with session_factory() as db:
                task = db.get(LocalTask, task_id)
                assert task is not None
                task.status = LOCAL_TASK_STATUS_PENDING
                task.failure_reason = None
                db.commit()

        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            persona = dict(account.persona_config or {})
            assert persona["publish_failure_count"] == 2
            assert "cooldown_until" in persona
            assert "连续发布失败 2 次" in persona["cooldown_reason"]
            assert account.effective_auth_status == "cooldown"

        blocked_tasks = asyncio.run(scheduler.fetch_pending_tasks())
        blocked_result = asyncio.run(scheduler.execute_task(blocked_tasks[0]))

        assert blocked_result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "cooldown_until" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_pauses_channels_when_manual_action_backlog_exists(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "channels-backlog.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "channels-backlog-rules.json")
    try:
        task_id = seed_task(session_factory, platform="wechat_channels_web", target_poi_id="existing-poi")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            account = db.get(SocialAccount, task.account_id)
            assert account is not None
            add_waiting_manual_task_for_account(db, account)
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_PENDING
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert "waiting_manual_action backlog" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_fails_when_bound_account_platform_mismatches_task_target_platform(workspace_tmp_path) -> None:
    engine, session_factory = build_test_session_factory(workspace_tmp_path / "platform-mismatch.db")
    previous_store = use_always_on_dispatch_rules(workspace_tmp_path / "platform-mismatch-rules.json")
    try:
        task_id = seed_task(session_factory, platform="douyin")
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            task.target_platform = "wechat_channels_web"
            db.commit()

        scheduler = TaskScheduler(
            session_factory=session_factory,
            publisher_factory=lambda account: SuccessfulPublisher(account),
            jitter_range=(0, 0),
            account_cooldown_range=(0, 0),
        )
        tasks = asyncio.run(scheduler.fetch_pending_tasks())
        result = asyncio.run(scheduler.execute_task(tasks[0]))

        assert result["status"] == LOCAL_TASK_STATUS_FAILED
        assert "does not match task target platform" in result["error"]
        with session_factory() as db:
            task = db.get(LocalTask, task_id)
            assert task is not None
            assert task.status == LOCAL_TASK_STATUS_FAILED
            assert "does not match task target platform" in str(task.failure_reason)
    finally:
        scheduler_module.dispatch_rule_store = previous_store
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_scheduler_weighted_ring_selection_prefers_available_pool(monkeypatch) -> None:
    scheduler = TaskScheduler(jitter_range=(0, 0), account_cooldown_range=(0, 0))
    candidates = [
        {"name": "核心地标", "ring": "core", "zone_key": "core_zone", "address": "", "distance": 500, "location": "", "id": "1"},
        {
            "name": "高净值地标",
            "ring": "premium",
            "zone_key": "wealth_zone",
            "address": "",
            "distance": 2200,
            "location": "",
            "id": "2",
        },
        {
            "name": "游击地标",
            "ring": "guerrilla",
            "zone_key": "city_zone",
            "address": "",
            "distance": 4200,
            "location": "",
            "id": "3",
        },
    ]

    monkeypatch.setattr(scheduler_module.random, "uniform", lambda a, b: 0.62)
    monkeypatch.setattr(scheduler_module.random, "choice", lambda items: items[0])

    selected = scheduler._choose_weighted_candidate(candidates)

    assert selected is not None
    assert selected["name"] == "高净值地标"


def build_test_session_factory(database_file: Path):
    engine = build_engine(f"sqlite:///{database_file.as_posix()}", sql_echo=False)
    Base.metadata.create_all(engine)
    testing_session_local = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    active_license_id = scheduler_module.get_active_license_id()
    if active_license_id is not None:
        with testing_session_local() as db:
            db.add(
                LicenseCode(
                    id=active_license_id,
                    code=f"test-license-{active_license_id}",
                    customer_name="test-suite",
                    role=LICENSE_ROLE_CLIENT,
                    status=LICENSE_STATUS_ACTIVE,
                )
            )
            db.commit()
    return engine, testing_session_local


def use_always_on_dispatch_rules(file_path: Path):
    return use_dispatch_rules(
        file_path,
        DispatchRulePayload(
            daily_account_limit=20,
            daily_publish_limit_per_account=20,
            matrix_daily_publish_limit=99,
            active_start="00:00",
            active_end="23:59",
        ),
    )


def use_dispatch_rules(file_path: Path, payload: DispatchRulePayload):
    previous_store = scheduler_module.dispatch_rule_store
    store = DispatchRuleStore(file_path)
    store.save(payload)
    scheduler_module.dispatch_rule_store = store
    return previous_store


def add_published_task_for_account(
    db,
    account: SocialAccount,
    *,
    published_at: datetime | None = None,
) -> LocalTask:
    timestamp = utc_now().timestamp()
    task = LocalTask(
        account_id=account.id,
        license_id=account.license_id,
        original_video_path=f"C:/videos/published-{timestamp}.mp4",
        obfuscated_video_path=f"C:/videos/published-{timestamp}-obfuscated.mp4",
        obfuscated_video_md5=f"published-{timestamp}",
        fission_text="already published",
        status=LOCAL_TASK_STATUS_PUBLISHED,
        published_at=published_at or utc_now(),
        target_city=account.target_city,
        target_zone_tag=account.area_keyword,
        target_platform=account.platform,
        target_poi_id="already-published-poi",
    )
    db.add(task)
    return task


def add_waiting_manual_task_for_account(db, account: SocialAccount) -> LocalTask:
    timestamp = utc_now().timestamp()
    task = LocalTask(
        account_id=account.id,
        license_id=account.license_id,
        original_video_path=f"C:/videos/waiting-{timestamp}.mp4",
        obfuscated_video_path=f"C:/videos/waiting-{timestamp}-obfuscated.mp4",
        obfuscated_video_md5=f"waiting-{timestamp}",
        fission_text="waiting manual action",
        status=LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
        target_city=account.target_city,
        target_zone_tag=account.area_keyword,
        target_platform=account.platform,
        target_poi_id="waiting-poi",
    )
    db.add(task)
    return task


def seed_task(
    session_factory,
    *,
    status: str = LOCAL_TASK_STATUS_PENDING,
    scheduled_at: datetime | None = None,
    platform: str = "douyin",
    poi_data: list[dict[str, str]] | None = None,
    target_poi_id: str | None = None,
    target_zone: str = "core_zone",
    video_path: str | None = None,
) -> int:
    timestamp = utc_now().timestamp()
    active_license_id = scheduler_module.get_active_license_id()
    with session_factory() as db:
        merchant = Merchant(name=f"merchant-{timestamp}")
        target_city = "Nanjing"
        target_zone_tag = "Jianye"
        resolved_video_path = video_path or str(Path(db.bind.url.database or ".").with_suffix(".mp4"))
        if video_path is None:
            Path(resolved_video_path).write_bytes(b"fake scheduler video")
        account = SocialAccount(
            merchant=merchant,
            license_id=active_license_id,
            platform=platform,
            account_uid=f"{platform}-account-001",
            target_city=target_city,
            area_keyword=target_zone_tag,
            target_zone=target_zone,
            poi_data=poi_data if poi_data is not None else [],
            auth_status="connected",
        )
        task = LocalTask(
            account=account,
            license_id=active_license_id,
            original_video_path=resolved_video_path,
            obfuscated_video_path=resolved_video_path,
            obfuscated_video_md5="mock-md5",
            fission_text="Nanjing local lead generation video",
            status=status,
            scheduled_at=scheduled_at,
            target_poi_id=target_poi_id,
            target_city=target_city,
            target_zone_tag=target_zone_tag,
        )
        db.add(task)
        for index, poi in enumerate(poi_data or [], start=1):
            db.add(
                LocalPOIAsset(
                    license_id=active_license_id,
                    city=target_city,
                    zone_tag=target_zone_tag,
                    poi_id=str(poi.get("id") or index),
                    name=str(poi.get("name") or ""),
                    address=str(poi.get("address") or ""),
                    location=str(poi.get("location") or ""),
                    raw_payload=dict(poi),
                )
            )
        db.commit()
        db.refresh(task)
        return task.id

def seed_global_pool_task(
    session_factory,
    *,
    account_status: str = "connected",
    poi_data: list[dict[str, str]] | None = None,
    target_zone: str = "core_zone",
) -> tuple[int, int]:
    timestamp = utc_now().timestamp()
    active_license_id = scheduler_module.get_active_license_id()
    with session_factory() as db:
        merchant = Merchant(name=f"merchant-global-{timestamp}")
        target_city = "Xuzhou"
        target_zone_tag = "Yunlong"
        video_path = str(Path(db.bind.url.database or ".").with_name(f"global-{timestamp}.mp4"))
        Path(video_path).write_bytes(b"fake scheduler global video")
        account = SocialAccount(
            merchant=merchant,
            license_id=active_license_id,
            platform="douyin",
            account_uid=f"douyin-global-{timestamp}",
            target_city=target_city,
            area_keyword=target_zone_tag,
            target_zone=target_zone,
            poi_data=poi_data if poi_data is not None else [],
            auth_status=account_status,
        )
        task = LocalTask(
            license_id=active_license_id,
            account_id=None,
            original_video_path=video_path,
            obfuscated_video_path=video_path,
            obfuscated_video_md5="global-md5",
            fission_text="Xuzhou local lead generation video",
            status=LOCAL_TASK_STATUS_PENDING,
            target_city=target_city,
            target_zone_tag=target_zone_tag,
        )
        db.add_all([account, task])
        for index, poi in enumerate(poi_data or [], start=1):
            db.add(
                LocalPOIAsset(
                    license_id=active_license_id,
                    city=target_city,
                    zone_tag=target_zone_tag,
                    poi_id=str(poi.get("id") or index),
                    name=str(poi.get("name") or ""),
                    address=str(poi.get("address") or ""),
                    location=str(poi.get("location") or ""),
                    raw_payload=dict(poi),
                )
            )
        db.commit()
        db.refresh(account)
        db.refresh(task)
        return task.id, account.id

