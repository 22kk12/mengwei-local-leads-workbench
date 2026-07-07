from __future__ import annotations

import asyncio

import app.api.v1.routes.system as system_route_module
from app.db.session import get_db
from app.platform_capabilities import get_platform_label, list_supported_platform_keys, platform_supports
from app.runtime_control import ServiceRuntimeController


class FakeManagedService:
    def __init__(self) -> None:
        self._stop_event = asyncio.Event()

    async def start_loop(self) -> None:
        await self._stop_event.wait()

    def request_stop(self) -> None:
        self._stop_event.set()


class FakeRuntimeController:
    async def get_status(self) -> dict[str, dict[str, bool]]:
        return {
            "scheduler": {"active": True, "task_running": True},
            "monitor": {"active": False, "task_running": False},
            "queue": {
                "total": 3,
                "pending": 1,
                "publishing": 0,
                "waiting_manual_action": 1,
                "published": 0,
                "failed": 1,
            },
            "recent_failures": [
                {
                    "id": 99,
                    "account_id": 7,
                    "status": "failed",
                    "failure_reason": "publish failed",
                    "target_city": "Nanjing",
                    "target_zone_tag": "Jianye",
                    "created_at": "2026-05-09T00:00:00Z",
                }
            ],
            "pending_task_warnings": [],
        }

    async def toggle_scheduler(self, active: bool) -> dict[str, bool]:
        return {"active": active, "task_running": active}

    async def toggle_monitor(self, active: bool) -> dict[str, bool]:
        return {"active": active, "task_running": active}


def test_service_runtime_controller_toggles_services() -> None:
    scheduler_instances: list[FakeManagedService] = []
    monitor_instances: list[FakeManagedService] = []

    controller = ServiceRuntimeController(
        scheduler_factory=lambda: _build_fake_service(scheduler_instances),
        monitor_factory=lambda: _build_fake_service(monitor_instances),
    )

    async def exercise_controller() -> None:
        scheduler_started = await controller.toggle_scheduler(True)
        monitor_started = await controller.toggle_monitor(True)
        status_running = await controller.get_status()

        assert scheduler_started == {"active": True, "task_running": True}
        assert monitor_started == {"active": True, "task_running": True}
        assert status_running["scheduler"]["active"] is True
        assert status_running["monitor"]["active"] is True
        assert len(scheduler_instances) == 1
        assert len(monitor_instances) == 1

        scheduler_stopped = await controller.toggle_scheduler(False)
        monitor_stopped = await controller.toggle_monitor(False)
        status_stopped = await controller.get_status()

        assert scheduler_stopped == {"active": False, "task_running": False}
        assert monitor_stopped == {"active": False, "task_running": False}
        assert status_stopped["scheduler"]["active"] is False
        assert status_stopped["monitor"]["active"] is False

    asyncio.run(exercise_controller())


def test_system_routes_toggle_services_and_report_status(client, monkeypatch) -> None:
    monkeypatch.setattr(system_route_module, "service_runtime", FakeRuntimeController())

    status_response = client.get("/api/v1/system/status")
    scheduler_toggle_response = client.post("/api/v1/system/scheduler/toggle", json={"active": False})
    monitor_toggle_response = client.post("/api/v1/system/monitor/toggle", json={"active": True})

    assert status_response.status_code == 200
    assert status_response.json()["scheduler"]["active"] is True
    assert status_response.json()["monitor"]["active"] is False
    assert status_response.json()["queue"]["waiting_manual_action"] == 1
    assert status_response.json()["recent_failures"][0]["id"] == 99

    assert scheduler_toggle_response.status_code == 200
    assert scheduler_toggle_response.json() == {
        "service": "scheduler",
        "active": False,
        "task_running": False,
        "message": "调度服务已成功暂停",
    }

    assert monitor_toggle_response.status_code == 200
    assert monitor_toggle_response.json() == {
        "service": "monitor",
        "active": True,
        "task_running": True,
        "message": "线索监控已成功启动",
    }


def test_system_routes_save_and_load_dispatch_rules(client, tmp_path, monkeypatch) -> None:
    from app.services.dispatch_rules import DispatchRuleStore

    monkeypatch.setattr(
        system_route_module,
        "dispatch_rule_store",
        DispatchRuleStore(tmp_path / "dispatch_rules.json"),
    )

    save_response = client.post(
        "/api/v1/system/dispatch-rules",
        json={
            "daily_account_limit": 5,
            "active_start": "08:00",
            "active_end": "22:00",
            "max_warmup_concurrent": 999,
            "max_publish_concurrent": 999,
            "account_failure_circuit_breaker_threshold": 4,
            "account_failure_circuit_breaker_cooldown_minutes": 180,
        },
    )
    load_response = client.get("/api/v1/system/dispatch-rules")

    assert save_response.status_code == 200
    assert load_response.status_code == 200
    payload = load_response.json()
    assert payload["daily_account_limit"] == 5
    assert payload["daily_publish_limit_per_account"] == 5
    assert payload["active_start"] == "08:00"
    assert payload["active_end"] == "22:00"
    assert payload["active_time_windows"] == [{"start": "08:00", "end": "22:00"}]
    assert payload["max_warmup_concurrent"] == 5
    assert payload["max_publish_concurrent"] == 3
    assert payload["matrix_daily_publish_limit"] == 6
    assert payload["account_failure_circuit_breaker_threshold"] == 4
    assert payload["account_failure_circuit_breaker_cooldown_minutes"] == 180
    assert payload["dispatch_start_gap_seconds"] == 180
    assert payload["post_publish_cooldown_seconds_min"] == 300
    assert payload["post_publish_cooldown_seconds_max"] == 900


def test_dispatch_rules_defaults_are_conservative_for_matrix_trial() -> None:
    from app.schemas.system import DispatchRulePayload

    payload = DispatchRulePayload()

    assert payload.max_warmup_concurrent == 3
    assert payload.max_publish_concurrent == 1
    assert payload.matrix_daily_publish_limit == 6
    assert payload.daily_publish_limit_per_account == 2
    assert payload.new_account_daily_publish_limit == 1
    assert payload.main_account_daily_publish_limit == 3
    assert payload.min_publish_interval_minutes == 240
    assert payload.new_account_min_publish_interval_minutes == 360
    assert payload.account_failure_circuit_breaker_threshold == 3
    assert payload.account_failure_circuit_breaker_cooldown_minutes == 720
    assert payload.dispatch_start_gap_seconds == 180
    assert payload.post_publish_cooldown_seconds_min == 300
    assert payload.post_publish_cooldown_seconds_max == 900


def test_dispatch_rules_normalize_post_publish_cooldown_range() -> None:
    from app.schemas.system import DispatchRulePayload

    payload = DispatchRulePayload(
        post_publish_cooldown_seconds_min=900,
        post_publish_cooldown_seconds_max=300,
    )

    assert payload.post_publish_cooldown_seconds_min == 300
    assert payload.post_publish_cooldown_seconds_max == 900


def test_system_routes_return_platform_capabilities(client) -> None:
    response = client.get("/api/v1/system/platform-capabilities")

    assert response.status_code == 200
    payload = response.json()
    assert any(item["key"] == "douyin" and item["commercial_ready"] is True for item in payload)
    assert any(item["key"] == "douyin" and item["auto_publish_supported"] is True for item in payload)
    assert any(item["key"] == "wechat_channels_web" and item["supports_warmup"] is False for item in payload)
    assert any(item["key"] == "wechat_channels_web" and item["auto_publish_supported"] is True for item in payload)
    assert any(item["key"] == "wechat_channels_web" and item["manual_publish_recommended"] is True for item in payload)
    assert any(
        item["key"] == "xiaohongshu"
        and item["experimental"] is False
        and item["commercial_ready"] is True
        and item["auto_publish_supported"] is True
        and item["publish_mode"] == "auto_attempt_manual_fallback"
        for item in payload
    )


def test_system_status_reports_pending_task_readiness_warnings(client) -> None:
    system_route_module.service_runtime = ServiceRuntimeController(session_factory=_resolve_client_session_factory(client))
    create_response = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/legacy.mp4",
            "fission_text": "legacy pending task",
            "script_variant_id": "script-001",
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "status": "pending",
        },
    )
    assert create_response.status_code == 201

    response = client.get("/api/v1/system/status")

    assert response.status_code == 200
    warnings = response.json()["pending_task_warnings"]
    warning = next(item for item in warnings if item["id"] == create_response.json()["id"])
    assert set(warning["warning_codes"]) >= {
        "missing_account",
        "missing_account_display",
        "missing_persona",
        "missing_poi",
    }
    assert "missing_copy_binding" not in warning["warning_codes"]
    assert "未绑定发布账号" in warning["message"]


def test_system_commercial_readiness_blocks_without_accounts_and_poi(client) -> None:
    system_route_module.service_runtime = ServiceRuntimeController(session_factory=_resolve_client_session_factory(client))

    response = client.get("/api/v1/system/commercial-readiness")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ready"] is False
    assert payload["level"] == "error"
    checks = {item["key"]: item for item in payload["checks"]}
    assert checks["accounts"]["level"] == "error"
    assert checks["poi_pool"]["level"] == "error"
    assert "不建议开始客户试跑" in payload["message"]


def test_system_commercial_readiness_excludes_risk_and_cooldown_accounts(client) -> None:
    from datetime import datetime, timedelta, timezone

    system_route_module.service_runtime = ServiceRuntimeController(session_factory=_resolve_client_session_factory(client))

    risk_response = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "risk-001",
            "display_name": "风险号",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
            "persona_config": {"account_level": "risk_account"},
        },
    )
    cooldown_response = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "cooldown-001",
            "display_name": "冷却号",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
            "persona_config": {
                "account_level": "normal_account",
                "cooldown_until": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            },
        },
    )
    assert risk_response.status_code == 201
    assert cooldown_response.status_code == 201

    response = client.get("/api/v1/system/commercial-readiness")

    assert response.status_code == 200
    payload = response.json()
    checks = {item["key"]: item for item in payload["checks"]}
    assert payload["account_pool"]["total"] == 2
    assert payload["account_pool"]["connected"] == 1
    assert payload["account_pool"]["cooldown"] == 1
    assert payload["account_pool"]["risk_account"] == 1
    assert payload["account_pool"]["publishable"] == 0
    assert checks["accounts"]["level"] == "error"
    assert checks["account_risk"]["level"] == "error"


def test_system_commercial_readiness_counts_one_km_deployable_poi_pool(client) -> None:
    from app.models import LocalPOIAsset

    system_route_module.service_runtime = ServiceRuntimeController(session_factory=_resolve_client_session_factory(client))

    session_factory = _resolve_client_session_factory(client)
    with session_factory() as db:
        db.add_all(
            [
                LocalPOIAsset(
                    city="本地城市",
                    zone_tag="云龙区",
                    poi_id="poi-missing-1",
                    name="无坐标地标A",
                    location="",
                ),
                LocalPOIAsset(
                    city="本地城市",
                    zone_tag="云龙区",
                    poi_id="poi-missing-2",
                    name="无坐标地标B",
                    location="",
                ),
            ]
        )
        db.commit()

    blocked_response = client.get("/api/v1/system/commercial-readiness")
    blocked_payload = blocked_response.json()
    blocked_checks = {item["key"]: item for item in blocked_payload["checks"]}
    assert blocked_payload["poi_pool"]["zone_count"] == 1
    assert blocked_payload["poi_pool"]["total_poi_count"] == 2
    assert blocked_payload["poi_pool"]["deployable_zone_count"] == 0
    assert blocked_payload["poi_pool"]["deployable_poi_count"] == 0
    assert blocked_checks["poi_pool"]["level"] == "error"

    with session_factory() as db:
        db.add(
            LocalPOIAsset(
                city="本地城市",
                zone_tag="泉山区",
                poi_id="poi-valid-1",
                name="可投放地标",
                location="117.200000,34.260000",
            )
        )
        db.commit()

    ready_response = client.get("/api/v1/system/commercial-readiness")
    ready_payload = ready_response.json()
    ready_checks = {item["key"]: item for item in ready_payload["checks"]}
    assert ready_payload["poi_pool"]["zone_count"] == 2
    assert ready_payload["poi_pool"]["deployable_zone_count"] == 1
    assert ready_payload["poi_pool"]["deployable_poi_count"] == 1
    assert ready_payload["poi_pool"]["min_spacing_meters"] == 1000
    assert ready_checks["poi_pool"]["level"] == "ok"


def test_system_diagnostics_export_contains_safe_runtime_summary(client) -> None:
    import io
    import json
    import zipfile

    system_route_module.service_runtime = ServiceRuntimeController(session_factory=_resolve_client_session_factory(client))
    account_response = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "diagnostic-001",
            "display_name": "诊断账号",
            "target_city": "本地城市",
            "area_keyword": "云龙区",
            "auth_status": "connected",
            "persona_config": {"account_level": "main_account"},
        },
    )
    assert account_response.status_code == 201

    response = client.post("/api/v1/system/diagnostics/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "README.txt" in names
        assert "diagnostics.json" in names
        assert "runtime_status.json" in names
        assert "commercial_readiness.json" in names
        assert not any(name.startswith("backend/app/") for name in names)
        assert not any("browser_profiles" in name for name in names)
        assert not any(name.endswith(".db") for name in names)
        payload = json.loads(archive.read("diagnostics.json").decode("utf-8"))
        readme = archive.read("README.txt").decode("utf-8")

    assert payload["account_statuses"][0]["display_name"] == "诊断账号"
    assert payload["account_statuses"][0]["account_level"] == "main_account"
    assert payload["commercial_readiness"]["account_pool"]["publishable"] == 1
    assert "commercial_readiness.json" in readme
    assert "must not include database files" in readme


def test_system_backup_export_contains_database_without_runtime_artifacts(client) -> None:
    import io
    import json
    import zipfile

    response = client.post("/api/v1/system/backup/export")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        assert "README.txt" in names
        assert "manifest.json" in names
        assert any(name.startswith("data/") and name.endswith(".db") for name in names)
        assert not any(name.startswith("logs/") for name in names)
        assert not any("browser_profiles" in name for name in names)
        assert not any(name.startswith("backend/app/") for name in names)
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        readme = archive.read("README.txt").decode("utf-8")

    assert manifest["database_files"]
    assert "browser_profiles" in manifest["excluded"]
    assert "data/*.db" in readme
    assert "Stop the local app before restoring" in readme


def test_system_trial_run_config_and_v1_gate_report_blockers(client) -> None:
    from datetime import datetime, timedelta, timezone
    from app.models import LocalTask, SocialAccount

    session_factory = _resolve_client_session_factory(client)
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        account = SocialAccount(
            platform="douyin",
            account_uid="trial-douyin-001",
            target_city="Xuzhou",
            area_keyword="Yunlong",
            auth_status="connected",
        )
        db.add(account)
        db.flush()
        db.add_all(
            [
                LocalTask(
                    account_id=account.id,
                    target_platform="douyin",
                    original_video_path="C:/videos/a.mp4",
                    obfuscated_video_path="C:/videos/a.mp4",
                    fission_text="trial success",
                    target_poi_name="POI A",
                    status="published",
                    published_at=now - timedelta(hours=1),
                ),
                LocalTask(
                    account_id=account.id,
                    target_platform="douyin",
                    original_video_path="C:/videos/b.mp4",
                    obfuscated_video_path="C:/videos/b.mp4",
                    fission_text="trial failed",
                    target_poi_name="POI B",
                    status="failed",
                    failure_reason="login state is invalid",
                    retry_count=1,
                ),
            ]
        )
        db.commit()

    config_response = client.get("/api/v1/system/trial-run/config")
    gate_response = client.get("/api/v1/system/trial-run/v1-gate")

    assert config_response.status_code == 200
    assert config_response.json()["days"] == 3
    assert gate_response.status_code == 200
    payload = gate_response.json()
    assert payload["ready_for_paid_trial"] is False
    assert payload["total_tasks"] >= 2
    checks = {item["key"]: item for item in payload["checks"]}
    assert checks["douyin_publish_success"]["status"] == "pass"
    assert checks["channels_publish_success"]["status"] == "blocked"
    assert checks["success_rate"]["status"] == "blocked"
    assert any(item["key"] == "installer_available" for item in payload["blocking_items"])
    assert set(payload) >= {"ready", "score", "blockers", "warnings", "passed_items", "report_time", "next_actions"}
    assert isinstance(payload["score"], int)
    assert 0 <= payload["score"] <= 100
    assert payload["ready"] is False
    assert payload["blockers"]
    assert payload["next_actions"]


def test_system_trial_report_endpoints_return_json_and_markdown(client) -> None:
    from datetime import datetime, timedelta, timezone
    from app.models import LocalTask, SocialAccount

    session_factory = _resolve_client_session_factory(client)
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        account = SocialAccount(
            platform="douyin",
            account_uid="trial-report-douyin-001",
            target_city="Xuzhou",
            area_keyword="Yunlong",
            auth_status="connected",
        )
        db.add(account)
        db.flush()
        db.add_all(
            [
                LocalTask(
                    account_id=account.id,
                    target_platform="douyin",
                    original_video_path="C:/videos/day1.mp4",
                    obfuscated_video_path="C:/videos/day1.mp4",
                    fission_text="day report success",
                    target_poi_name="Report POI",
                    status="published",
                    published_at=now - timedelta(hours=2),
                ),
                LocalTask(
                    account_id=account.id,
                    target_platform="douyin",
                    original_video_path="C:/videos/day1-fail.mp4",
                    obfuscated_video_path="C:/videos/day1-fail.mp4",
                    fission_text="day report failed",
                    target_poi_name="Report POI B",
                    status="failed",
                    failure_reason="upload timeout",
                    retry_count=1,
                ),
            ]
        )
        db.commit()

    day_response = client.get("/api/v1/system/trial-run/report/day3")
    summary_response = client.get("/api/v1/system/trial-run/report/summary")
    brief_response = client.get("/api/v1/system/trial-run/boss-brief")

    assert day_response.status_code == 200
    assert summary_response.status_code == 200
    assert brief_response.status_code == 200
    day_payload = day_response.json()
    summary_payload = summary_response.json()
    brief_payload = brief_response.json()
    assert day_payload["type"] == "day3"
    assert "markdown" in day_payload
    assert "json" in day_payload
    assert "建议动作" in day_payload["markdown"]
    assert summary_payload["type"] == "summary"
    assert summary_payload["json"]["total_tasks"] >= 2
    assert "markdown" in brief_payload
    assert "当前建议" in brief_payload["markdown"]
    assert 0 <= brief_payload["score"] <= 100


def test_system_trial_reports_and_customer_proof_exports(client) -> None:
    import io
    import json
    import zipfile
    from datetime import datetime, timedelta, timezone
    from app.models import LocalTask, SocialAccount

    session_factory = _resolve_client_session_factory(client)
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        account = SocialAccount(
            platform="douyin",
            account_uid="proof-douyin-001",
            target_city="Xuzhou",
            area_keyword="Yunlong",
            auth_status="connected",
        )
        db.add(account)
        db.flush()
        db.add(
            LocalTask(
                account_id=account.id,
                target_platform="douyin",
                original_video_path="C:/videos/proof.mp4",
                obfuscated_video_path="C:/videos/proof.mp4",
                fission_text="proof success",
                target_poi_name="Proof POI",
                status="published",
                published_at=now - timedelta(hours=2),
                copy_performance={"platform_work_id": "douyin-proof-1", "platform_status": "published"},
            )
        )
        db.commit()

    reports_response = client.post("/api/v1/system/trial-run/reports/export")
    proof_response = client.post("/api/v1/system/trial-run/customer-proof/export")

    assert reports_response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(reports_response.content)) as archive:
        names = set(archive.namelist())
        assert "reports/DAY1_REPORT.md" in names
        assert "reports/DAY2_REPORT.md" in names
        assert "reports/DAY3_REPORT.md" in names

    assert proof_response.status_code == 200
    assert proof_response.headers["content-disposition"].endswith('filename="customer-proof.zip"')
    with zipfile.ZipFile(io.BytesIO(proof_response.content)) as archive:
        names = set(archive.namelist())
        assert "README.txt" in names
        assert "summary.json" in names
        assert "timeline.csv" in names
        assert any(name.startswith("reports/DAY") for name in names)
        summary = json.loads(archive.read("summary.json").decode("utf-8"))

    assert "v1_gate" in summary
    assert summary["reports"]


def test_xiaohongshu_is_reported_as_delivery_platform() -> None:
    assert get_platform_label("xiaohongshu") == "小红书"
    assert "xiaohongshu" in list_supported_platform_keys()
    assert platform_supports("xiaohongshu", "login_hijack") is True
    assert platform_supports("xiaohongshu", "launch_environment") is True
    assert platform_supports("xiaohongshu", "publish") is True
    assert platform_supports("xiaohongshu", "commercial_publish") is True


def _build_fake_service(instances: list[FakeManagedService]) -> FakeManagedService:
    service = FakeManagedService()
    instances.append(service)
    return service


def _resolve_client_session_factory(client):
    return client.app.state.testing_session_factory

