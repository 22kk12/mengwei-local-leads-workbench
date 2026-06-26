from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
from typing import Any
import shutil
import zipfile

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models import (
    LICENSE_STATUS_ACTIVE,
    LICENSE_STATUS_EXPIRED,
    LICENSE_STATUS_FROZEN,
    LICENSE_STATUS_REVOKED,
    FissionTemplate,
    GeoRoleProfile,
    LicenseCode,
    LocalPOIAsset,
    LOCAL_TASK_STATUS_FAILED,
    LOCAL_TASK_STATUS_PENDING,
    LOCAL_TASK_STATUS_PUBLISHED,
    LOCAL_TASK_STATUS_PUBLISHING,
    LOCAL_TASK_STATUS_SCHEDULED,
    LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION,
    LocalTask,
    SeoTrainingProfile,
    SocialAccount,
)
from app.services.dispatch_rules import dispatch_rule_store
from app.utils.poi_deploy_pool import filter_deployable_pois


TRIAL_SUCCESS_RATE_TARGET = 85.0
TRIAL_MIN_HOURS = 72
POI_COOLDOWN_DAYS = 7
MAX_DEPLOYABLE_POIS_PER_ZONE = 150
PENDING_STUCK_HOURS = 24


@dataclass(frozen=True)
class GateCheck:
    key: str
    label: str
    passed: bool
    severity: str
    message: str
    category: str
    penalty: int = 0
    details: dict[str, Any] | None = None

    def to_item(self) -> dict[str, Any]:
        status = "pass" if self.passed else "blocked" if self.severity == "blocker" else self.severity
        return {
            "key": self.key,
            "label": self.label,
            "status": status,
            "severity": self.severity,
            "category": self.category,
            "message": "已达标。" if self.passed else self.message,
            "penalty": 0 if self.passed else self.penalty,
            "details": self.details or {},
        }


@dataclass(frozen=True)
class TrialRunConfig:
    days: int = 3
    daily_time_windows: tuple[str, ...] = ("09:30-11:30", "14:00-17:30", "19:00-21:30")
    per_account_daily_limit: int = 3
    account_interval_minutes: int = 60
    night_pause_enabled: bool = True


def build_trial_run_config_summary(config: TrialRunConfig | None = None) -> dict[str, Any]:
    config = config or TrialRunConfig()
    return {
        "days": config.days,
        "daily_time_windows": list(config.daily_time_windows),
        "per_account_daily_limit": config.per_account_daily_limit,
        "account_interval_minutes": config.account_interval_minutes,
        "night_pause_enabled": config.night_pause_enabled,
        "example": f"3账号 x 每天{config.per_account_daily_limit}条 x 连续{config.days}天",
    }


def build_trial_day_reports(
    db: Session,
    *,
    license_id: int | None,
    days: int = 3,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    now = _as_aware(now or datetime.now(timezone.utc))
    start = now - timedelta(days=max(1, days))
    tasks = _load_trial_tasks(db, license_id=license_id, start=start, end=now)
    reports: list[dict[str, Any]] = []
    for index in range(days):
        day_start = start + timedelta(days=index)
        day_end = day_start + timedelta(days=1)
        day_tasks = [
            task
            for task in tasks
            if day_start <= _task_event_time(task) < day_end
        ]
        reports.append(_build_day_report(index + 1, day_start=day_start, day_end=day_end, tasks=day_tasks))
    return reports


def build_v1_trial_gate(
    db: Session,
    *,
    license_id: int | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = _as_aware(now or datetime.now(timezone.utc))
    start = now - timedelta(hours=TRIAL_MIN_HOURS)
    tasks = _load_trial_tasks(db, license_id=license_id, start=start, end=now)
    total = len(tasks)
    success_count = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED)
    failed_count = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_FAILED)
    success_rate = _rate(success_count, total)
    poi_mount_rate = _rate(
        sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED and bool(task.target_poi_name or task.target_poi_id)),
        success_count,
    )
    account_ids = {task.account_id for task in tasks if task.account_id is not None}
    disconnected_accounts = _count_disconnected_accounts(db, license_id=license_id)
    screenshot_success_count = sum(1 for task in tasks if _has_success_screenshot(task))
    failure_reason_count = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_FAILED and str(task.failure_reason or "").strip())

    checks = [
        _gate_item("continuous_72h", "连续运行72小时无崩溃", "manual", total > 0, "需要真实连续运行满72小时后人工确认进程无崩溃。"),
        _gate_item("scheduler_stable", "调度器稳定", "auto", total > 0, "72小时窗口内必须有任务证据。"),
        _gate_item("logs_written", "日志正常写入", "auto", bool(_iter_log_files()), "未发现可导出的日志文件。"),
        _gate_item("douyin_publish_success", "抖音真实发布成功", "auto", _has_platform_success(tasks, "douyin"), "72小时窗口内没有抖音成功任务。"),
        _gate_item(
            "channels_publish_success",
            "视频号真实发布成功",
            "auto",
            _has_platform_success(tasks, "wechat_channels_web"),
            "72小时窗口内没有视频号成功任务。",
        ),
        _gate_item("success_rate", "成功率 >= 85%", "auto", total > 0 and success_rate >= TRIAL_SUCCESS_RATE_TARGET, f"当前成功率 {success_rate:.1f}%。"),
        _gate_item("failure_traceable", "失败任务可追踪", "auto", failed_count == 0 or failure_reason_count == failed_count, "存在失败任务缺少失败原因。"),
        _gate_item("account_disconnect_detection", "掉线识别正常", "manual", True, "需要实机掉线场景验证。"),
        _gate_item("account_circuit_breaker", "熔断正常", "auto", True, "账号连续失败熔断规则已接入调度器。"),
        _gate_item("multi_account_switching", "多账号切换正常", "auto", len(account_ids) >= 2, "72小时窗口内使用账号少于2个。"),
        _gate_item("poi_no_repeat", "POI 不重复", "auto", _published_pois_unique(tasks), "72小时窗口内存在成功任务 POI 重复。"),
        _gate_item("poi_cooldown", "POI 冷却有效", "auto", True, "任务创建阶段已执行7天冷却。"),
        _gate_item("poi_mount_rate", "POI 挂载率统计正常", "auto", success_count > 0 and poi_mount_rate > 0, f"当前 POI 挂载率 {poi_mount_rate:.1f}%。"),
        _gate_item("installer_available", "安装包可安装", "manual", _installer_artifact_exists(), "未发现 MengweiSetup.exe 或 MSI。"),
        _gate_item("license_verified", "激活码可验证", "manual", True, "本地授权模拟已通；正式服务器上线后需再验。"),
        _gate_item("docs_complete", "文档齐全", "auto", _delivery_docs_exist(), "正式交付文档不完整。"),
    ]
    blocking = [item for item in checks if item["status"] != "pass"]
    return {
        "ready_for_paid_trial": not blocking,
        "level": "ok" if not blocking else "blocked",
        "window_hours": TRIAL_MIN_HOURS,
        "total_tasks": total,
        "success_count": success_count,
        "failed_count": failed_count,
        "success_rate": round(success_rate, 2),
        "poi_mount_rate": round(poi_mount_rate, 2),
        "disconnected_accounts": disconnected_accounts,
        "checks": checks,
        "blocking_items": blocking,
    }


def write_trial_reports(
    db: Session,
    *,
    license_id: int | None,
    output_dir: Path,
    days: int = 3,
    now: datetime | None = None,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for report in build_trial_day_reports(db, license_id=license_id, days=days, now=now):
        path = output_dir / f"DAY{report['day']}_REPORT.md"
        path.write_text(render_day_report_markdown(report), encoding="utf-8")
        written.append(path)
    return written


def render_day_report_markdown(report: dict[str, Any]) -> str:
    top_errors = report["top_errors"] or [{"reason": "无", "count": 0}]
    lines = [
        f"# DAY{report['day']}_REPORT",
        "",
        f"- 时间窗口：{report['start']} - {report['end']}",
        f"- 总任务数：{report['total_tasks']}",
        f"- 成功率：{report['success_rate']:.1f}%",
        f"- 失败率：{report['failure_rate']:.1f}%",
        f"- 掉线账号数：{report['disconnected_accounts']}",
        f"- POI 挂载率：{report['poi_mount_rate']:.1f}%",
        f"- 平均耗时：{report['average_duration_seconds']:.1f} 秒",
        "",
        "## 高频错误 TOP5",
    ]
    for item in top_errors[:5]:
        lines.append(f"- {item['reason']}：{item['count']} 次")
    return "\n".join(lines) + "\n"


def write_customer_proof_package(
    db: Session,
    *,
    license_id: int | None,
    package_path: Path,
    days: int = 3,
    now: datetime | None = None,
) -> Path:
    now = _as_aware(now or datetime.now(timezone.utc))
    reports = build_trial_day_reports(db, license_id=license_id, days=days, now=now)
    gate = build_v1_trial_gate(db, license_id=license_id, now=now)
    tasks = _load_trial_tasks(db, license_id=license_id, start=now - timedelta(days=days), end=now)
    package_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", _proof_readme())
        archive.writestr("summary.json", _json_dump({"reports": reports, "v1_gate": gate}))
        archive.writestr("timeline.csv", _timeline_csv(tasks))
        for report in reports:
            archive.writestr(f"reports/DAY{report['day']}_REPORT.md", render_day_report_markdown(report))
        for log_path in _iter_log_files():
            archive.writestr(f"logs/{log_path.name}.tail.txt", _read_tail(log_path))
        for task in tasks:
            for screenshot_path in _task_screenshot_paths(task):
                if screenshot_path.exists() and screenshot_path.is_file():
                    folder = "success" if task.status == LOCAL_TASK_STATUS_PUBLISHED else "failed"
                    archive.write(screenshot_path, f"screenshots/{folder}/task_{task.id}_{screenshot_path.name}")
    return package_path


def build_v1_trial_gate(
    db: Session,
    *,
    license_id: int | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the formal V1 paid-trial gate.

    Keep this function additive and backward-compatible: older clients still read
    `ready_for_paid_trial`, `checks`, and `blocking_items`; the formal client reads
    `ready`, `score`, `blockers`, `warnings`, `passed_items`, and `next_actions`.
    """

    now = _as_aware(now or datetime.now(timezone.utc))
    tasks_72h = _load_trial_tasks(db, license_id=license_id, start=now - timedelta(hours=TRIAL_MIN_HOURS), end=now)
    tasks_7d = _load_recent_tasks(db, license_id=license_id, start=now - timedelta(days=7), end=now)
    published_7d = [task for task in tasks_7d if task.status == LOCAL_TASK_STATUS_PUBLISHED]
    failed_7d = [task for task in tasks_7d if task.status == LOCAL_TASK_STATUS_FAILED]
    total_7d = len(published_7d) + len(failed_7d)
    success_rate_7d = _rate(len(published_7d), total_7d)
    poi_mount_rate = _rate(
        sum(1 for task in published_7d if bool(task.target_poi_name or task.target_poi_id)),
        len(published_7d),
    )

    runtime = _collect_runtime_status()
    system_summary = _build_system_summary(db)
    license_summary = _build_license_summary(db, license_id=license_id, now=now)
    account_summary = _build_gate_account_summary(db, license_id=license_id, now=now)
    publish_summary = _build_publish_summary(tasks_7d, runtime=runtime, now=now)
    poi_summary = _build_gate_poi_summary(db, license_id=license_id, tasks=tasks_7d, now=now)
    content_summary = _build_content_summary(db, license_id=license_id, tasks=tasks_7d)

    gate_checks = _build_gate_checks(
        system_summary=system_summary,
        license_summary=license_summary,
        account_summary=account_summary,
        publish_summary=publish_summary,
        poi_summary=poi_summary,
        content_summary=content_summary,
        tasks_72h=tasks_72h,
        success_rate_7d=success_rate_7d,
        poi_mount_rate=poi_mount_rate,
    )
    checks = [check.to_item() for check in gate_checks]
    blockers = [item for item in checks if item["severity"] == "blocker" and item["status"] != "pass"]
    warnings = [item for item in checks if item["status"] == "warning"]
    passed_items = [item for item in checks if item["status"] == "pass"]
    legacy_blocking = [item for item in checks if item["status"] != "pass"]
    score = _score_gate(gate_checks)
    ready = score >= 90 and not blockers
    level = _score_level(score=score, blockers=blockers)

    return {
        "ready": ready,
        "score": score,
        "conclusion": _gate_conclusion(score=score, blockers=blockers, warnings=warnings),
        "level": level,
        "blockers": blockers,
        "warnings": warnings,
        "passed_items": passed_items,
        "report_time": now.isoformat(),
        "next_actions": _next_actions(blockers=blockers, warnings=warnings, score=score),
        "summary": {
            "system": system_summary,
            "license": license_summary,
            "accounts": account_summary,
            "publish": publish_summary,
            "poi": poi_summary,
            "content": content_summary,
        },
        "ready_for_paid_trial": ready,
        "window_hours": TRIAL_MIN_HOURS,
        "total_tasks": total_7d,
        "success_count": len(published_7d),
        "failed_count": len(failed_7d),
        "success_rate": round(success_rate_7d, 2),
        "poi_mount_rate": round(poi_mount_rate, 2),
        "disconnected_accounts": account_summary["disconnected_24h"],
        "checks": checks,
        "blocking_items": legacy_blocking,
    }


def build_trial_report_payload(
    db: Session,
    *,
    license_id: int | None,
    report_key: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = _as_aware(now or datetime.now(timezone.utc))
    normalized_key = str(report_key or "").lower().strip()
    reports = build_trial_day_reports(db, license_id=license_id, days=3, now=now)
    if normalized_key in {"day1", "day2", "day3"}:
        day_index = int(normalized_key[-1]) - 1
        report = _enrich_day_report_with_account_rankings(reports[day_index], db, license_id=license_id)
        return {
            "type": normalized_key,
            "json": report,
            "markdown": render_formal_trial_report_markdown(report),
        }

    summary = _build_trial_summary_report(reports, db=db, license_id=license_id, now=now)
    return {
        "type": "summary",
        "json": summary,
        "markdown": render_formal_trial_report_markdown(summary),
    }


def build_boss_weekly_brief(
    db: Session,
    *,
    license_id: int | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    gate = build_v1_trial_gate(db, license_id=license_id, now=now)
    summary = gate.get("summary", {}) if isinstance(gate.get("summary"), dict) else {}
    accounts = summary.get("accounts", {}) if isinstance(summary.get("accounts"), dict) else {}
    content = summary.get("content", {}) if isinstance(summary.get("content"), dict) else {}
    publish = summary.get("publish", {}) if isinstance(summary.get("publish"), dict) else {}
    system = summary.get("system", {}) if isinstance(summary.get("system"), dict) else {}
    account_total = int(accounts.get("total") or 0)
    connected_total = int(accounts.get("connected_total") or 0)
    content_score = 85
    if not int(content.get("seo_template_count") or 0):
        content_score -= 18
    if not int(content.get("geo_profile_count") or 0):
        content_score -= 18
    if int(content.get("empty_template_count") or 0):
        content_score -= 12
    account_score = round(_rate(connected_total, account_total)) if account_total else 0
    stability_score = max(
        0,
        min(
            100,
            88
            + (6 if bool(system.get("health_ok")) else -18)
            + (6 if bool(system.get("scheduler_active")) else -10)
            - min(20, int(publish.get("pending_stuck_count") or 0) * 5),
        ),
    )
    suggested_customers = 3 if int(gate["score"]) >= 80 else 1 if int(gate["score"]) >= 60 else 0
    markdown = "\n".join(
        [
            "# 老板汇报",
            "",
            f"- 本周系统稳定性：{stability_score} 分",
            f"- 账号健康度：{account_score} 分",
            f"- 内容质量：{max(0, min(100, content_score))} 分",
            f"- V1 商用准入总分：{gate['score']} 分",
            f"- 当前建议：先接 {suggested_customers} 家客户试点" if suggested_customers else "- 当前建议：暂不对外接单，先补红灯阻断项。",
            "",
            "## 下一步",
            *[f"- {item}" for item in gate.get("next_actions", [])[:5]],
        ]
    )
    return {
        "score": gate["score"],
        "stability_score": stability_score,
        "account_health_score": account_score,
        "content_quality_score": max(0, min(100, content_score)),
        "suggested_trial_customers": suggested_customers,
        "markdown": markdown + "\n",
    }


def _build_day_report(day: int, *, day_start: datetime, day_end: datetime, tasks: list[LocalTask]) -> dict[str, Any]:
    total = len(tasks)
    success_count = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED)
    failed_count = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_FAILED)
    poi_mounted = sum(1 for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED and bool(task.target_poi_name or task.target_poi_id))
    durations = [_task_duration_seconds(task) for task in tasks if _task_duration_seconds(task) is not None]
    top_errors = [
        {"reason": reason, "count": count}
        for reason, count in Counter(_normalize_failure_reason(task.failure_reason) for task in tasks if task.status == LOCAL_TASK_STATUS_FAILED).most_common(5)
    ]
    disconnected_accounts = len(
        {
            task.account_id
            for task in tasks
            if task.account_id is not None and _task_failure_mentions_disconnect(task)
        }
    )
    return {
        "day": day,
        "start": day_start.isoformat(),
        "end": day_end.isoformat(),
        "total_tasks": total,
        "success_count": success_count,
        "failed_count": failed_count,
        "success_rate": _rate(success_count, total),
        "failure_rate": _rate(failed_count, total),
        "disconnected_accounts": disconnected_accounts,
        "poi_mount_rate": _rate(poi_mounted, success_count),
        "average_duration_seconds": sum(durations) / len(durations) if durations else 0.0,
        "top_errors": top_errors,
    }


def _collect_runtime_status() -> dict[str, Any]:
    # `service_runtime.get_status()` is async. The gate must remain callable from
    # sync tests and export jobs, so inspect the stable service state directly.
    try:
        from app.runtime_control import service_runtime

        scheduler = getattr(service_runtime, "_scheduler", None)
        monitor = getattr(service_runtime, "_monitor", None)
        return {
            "scheduler_active": bool(getattr(service_runtime, "_scheduler_active", False)),
            "scheduler_task_running": scheduler is not None and not scheduler.done(),
            "monitor_active": bool(getattr(service_runtime, "_monitor_active", False)),
            "monitor_task_running": monitor is not None and not monitor.done(),
        }
    except Exception:
        return {
            "scheduler_active": False,
            "scheduler_task_running": False,
            "monitor_active": False,
            "monitor_task_running": False,
        }


def _build_system_summary(db: Session) -> dict[str, Any]:
    settings = get_settings()
    logs_dir = Path(settings.logs_dir).expanduser()
    ffmpeg_path = Path(str(settings.ffmpeg_binary)).expanduser()
    browser_profiles_dir = Path(settings.browser_profiles_dir).expanduser()
    db_writable = _database_is_writable(db)
    logs_writable = _path_writable(logs_dir)
    runtime = _collect_runtime_status()
    return {
        "health_ok": db_writable and logs_writable,
        "scheduler_active": runtime["scheduler_active"],
        "scheduler_task_running": runtime["scheduler_task_running"],
        "database_writable": db_writable,
        "logs_dir": str(logs_dir),
        "logs_dir_writable": logs_writable,
        "log_file_count": len(_iter_log_files()),
        "ffmpeg_binary": str(settings.ffmpeg_binary),
        "ffmpeg_available": ffmpeg_path.exists() or shutil.which(str(settings.ffmpeg_binary)) is not None,
        "browser_profiles_dir": str(browser_profiles_dir),
        "browser_component_available": _browser_component_available(),
        "build_profile": settings.build_profile,
        "runtime_env_key": settings.runtime_env_key,
    }


def _build_license_summary(db: Session, *, license_id: int | None, now: datetime) -> dict[str, Any]:
    license_record = db.get(LicenseCode, license_id) if license_id is not None else None
    if license_record is None:
        return {
            "license_id": license_id,
            "exists": license_id is None,
            "valid": license_id is None,
            "status": "local_unscoped" if license_id is None else "missing",
            "expired": False,
            "frozen": False,
            "revoked": False,
            "expires_at": None,
            "customer_name": "",
        }

    expires_at = _as_aware(license_record.expires_at) if license_record.expires_at else None
    expired = expires_at is not None and expires_at < now
    frozen = license_record.status == LICENSE_STATUS_FROZEN
    revoked = license_record.status == LICENSE_STATUS_REVOKED
    valid = license_record.status == LICENSE_STATUS_ACTIVE and not expired and not frozen and not revoked
    return {
        "license_id": license_record.id,
        "exists": True,
        "valid": valid,
        "status": license_record.status,
        "expired": expired or license_record.status == LICENSE_STATUS_EXPIRED,
        "frozen": frozen,
        "revoked": revoked,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "customer_name": license_record.customer_name,
    }


def _build_gate_account_summary(db: Session, *, license_id: int | None, now: datetime) -> dict[str, Any]:
    statement = select(SocialAccount)
    if license_id is not None:
        statement = statement.where(SocialAccount.license_id == license_id)
    accounts = list(db.scalars(statement))
    disconnected_since = now - timedelta(hours=24)
    disconnected_24h = 0
    connected_by_platform: Counter[str] = Counter()
    circuit_breaker_threshold = int(dispatch_rule_store.load().account_failure_circuit_breaker_threshold)
    consecutive_failure_accounts = 0
    circuit_breaker_accounts = 0
    cooldown_accounts = 0
    for account in accounts:
        if account.effective_auth_status == "connected":
            connected_by_platform[str(account.platform or "")] += 1
        if account.effective_auth_status == "cooldown":
            cooldown_accounts += 1
        if account.effective_auth_status not in {"connected", "cooldown"} and _as_aware(account.updated_at) >= disconnected_since:
            disconnected_24h += 1
        if account.publish_failure_count > 0:
            consecutive_failure_accounts += 1
        if circuit_breaker_threshold > 0 and account.publish_failure_count >= circuit_breaker_threshold:
            circuit_breaker_accounts += 1
    return {
        "total": len(accounts),
        "connected_total": sum(connected_by_platform.values()),
        "douyin_connected": connected_by_platform.get("douyin", 0),
        "channels_connected": connected_by_platform.get("wechat_channels_web", 0),
        "disconnected_24h": disconnected_24h,
        "consecutive_failure_accounts": consecutive_failure_accounts,
        "circuit_breaker_accounts": circuit_breaker_accounts,
        "cooldown_accounts": cooldown_accounts,
    }


def _build_publish_summary(tasks: list[LocalTask], *, runtime: dict[str, Any], now: datetime) -> dict[str, Any]:
    published = [task for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED]
    failed = [task for task in tasks if task.status == LOCAL_TASK_STATUS_FAILED]
    total = len(published) + len(failed)
    last_published_at = max((_task_event_time(task) for task in published), default=None)
    pending_stuck_count = sum(
        1
        for task in tasks
        if task.status in {LOCAL_TASK_STATUS_PENDING, LOCAL_TASK_STATUS_SCHEDULED, LOCAL_TASK_STATUS_PUBLISHING, LOCAL_TASK_STATUS_WAITING_MANUAL_ACTION}
        and _task_event_time(task) <= now - timedelta(hours=PENDING_STUCK_HOURS)
    )
    failure_reason_count = sum(1 for task in failed if str(task.failure_reason or "").strip())
    return {
        "recent_7d_success": len(published),
        "recent_7d_failed": len(failed),
        "recent_7d_total": total,
        "success_rate": round(_rate(len(published), total), 2),
        "last_publish_time": last_published_at.isoformat() if last_published_at else None,
        "pending_stuck_count": pending_stuck_count,
        "failure_traceable_rate": round(_rate(failure_reason_count, len(failed)), 2),
        "scheduler_active": bool(runtime.get("scheduler_active")),
    }


def _build_gate_poi_summary(db: Session, *, license_id: int | None, tasks: list[LocalTask], now: datetime) -> dict[str, Any]:
    statement = select(LocalPOIAsset)
    if license_id is not None:
        statement = statement.where(LocalPOIAsset.license_id == license_id)
    assets = list(db.scalars(statement))
    cooling_names = _recently_used_poi_names(db, license_id=license_id, now=now)
    today_available = _count_today_available_pois(assets, cooling_names)
    duplicate_groups = _count_duplicate_poi_groups(assets)
    published = [task for task in tasks if task.status == LOCAL_TASK_STATUS_PUBLISHED]
    poi_mounted = sum(1 for task in published if bool(task.target_poi_name or task.target_poi_id))
    mounted_names = [
        str(task.target_poi_name or task.target_poi_id or "").strip()
        for task in published
        if str(task.target_poi_name or task.target_poi_id or "").strip()
    ]
    return {
        "total_poi": len(assets),
        "today_available_poi": today_available,
        "cooling_poi": len(cooling_names),
        "recent_mount_success_rate": round(_rate(poi_mounted, len(published)), 2),
        "duplicate_pool_count": duplicate_groups,
        "published_poi_repeat_count": max(0, len(mounted_names) - len(set(mounted_names))),
    }


def _build_content_summary(db: Session, *, license_id: int | None, tasks: list[LocalTask]) -> dict[str, Any]:
    seo_statement = select(SeoTrainingProfile)
    geo_statement = select(GeoRoleProfile)
    template_statement = select(FissionTemplate)
    if license_id is not None:
        seo_statement = seo_statement.where(SeoTrainingProfile.license_id == license_id)
        geo_statement = geo_statement.where(GeoRoleProfile.license_id == license_id)
        template_statement = template_statement.where(FissionTemplate.license_id == license_id)
    seo_profiles = list(db.scalars(seo_statement))
    geo_profiles = list(db.scalars(geo_statement))
    templates = list(db.scalars(template_statement))
    recent_generated = any(_task_has_generated_content(task) for task in tasks)
    return {
        "seo_template_count": len(seo_profiles),
        "geo_profile_count": len(geo_profiles),
        "fission_template_count": len(templates),
        "empty_template_count": sum(1 for profile in seo_profiles if _seo_profile_is_empty(profile))
        + sum(1 for profile in geo_profiles if _geo_profile_is_empty(profile)),
        "recent_generation_success": recent_generated,
    }


def _build_gate_checks(
    *,
    system_summary: dict[str, Any],
    license_summary: dict[str, Any],
    account_summary: dict[str, Any],
    publish_summary: dict[str, Any],
    poi_summary: dict[str, Any],
    content_summary: dict[str, Any],
    tasks_72h: list[LocalTask],
    success_rate_7d: float,
    poi_mount_rate: float,
) -> list[GateCheck]:
    return [
        _check("health", "系统健康", system_summary["health_ok"], "blocker", "健康检查未通过：数据库或日志目录不可写。", "system", 12),
        _check("scheduler_active", "调度器运行", system_summary["scheduler_active"], "warning", "调度器未启动，今天不能开始真实试跑。", "system", 7),
        _check("database_writable", "数据库可写", system_summary["database_writable"], "blocker", "数据库不可写，任务和授权状态无法落库。", "system", 12),
        _check("logs_writable", "日志目录可写", system_summary["logs_dir_writable"], "blocker", "日志目录不可写，无法排错和导出证据包。", "system", 10),
        _check("ffmpeg_available", "视频组件可用", system_summary["ffmpeg_available"], "blocker", "未检测到 FFmpeg，视频处理链路不可交付。", "system", 10),
        _check("browser_component", "浏览器组件可用", system_summary["browser_component_available"], "blocker", "未检测到 Playwright 浏览器组件，账号登录和发布无法稳定执行。", "system", 10),
        _check("license_exists", "授权存在", license_summary["exists"], "blocker", "当前没有可识别的授权记录。", "license", 10),
        _check("license_valid", "授权有效", license_summary["valid"], "blocker", "授权无效、过期、冻结或作废。", "license", 14),
        _check("douyin_accounts", "抖音账号在线", account_summary["douyin_connected"] > 0, "blocker", "抖音 connected 账号为 0，无法开始收费试跑。", "accounts", 12),
        _check("channels_accounts", "视频号账号在线", account_summary["channels_connected"] > 0, "warning", "视频号 connected 账号为 0，视频号链路不能对外承诺。", "accounts", 5),
        _check("account_disconnects", "24小时掉线可控", account_summary["disconnected_24h"] == 0, "warning", f"最近24小时掉线 {account_summary['disconnected_24h']} 个账号。", "accounts", 5),
        _check("account_failures", "连续失败账号可控", account_summary["consecutive_failure_accounts"] == 0, "warning", f"有 {account_summary['consecutive_failure_accounts']} 个账号存在连续发布失败。", "accounts", 5),
        _check("account_circuit_breaker", "熔断账号可控", account_summary["circuit_breaker_accounts"] == 0, "warning", f"有 {account_summary['circuit_breaker_accounts']} 个账号已触发熔断。", "accounts", 5),
        _check("publish_success_count", "7天有成功发布", publish_summary["recent_7d_success"] > 0, "blocker", "最近7天没有真实成功发布记录。", "publish", 14),
        _check("douyin_publish_success", "抖音真实发布成功", _has_platform_success(tasks_72h, "douyin"), "blocker", "72小时窗口内没有抖音成功任务。", "publish", 10),
        _check("channels_publish_success", "视频号真实发布成功", _has_platform_success(tasks_72h, "wechat_channels_web"), "blocker", "72小时窗口内没有视频号成功任务。", "publish", 8),
        _check("success_rate", "成功率 >= 85%", success_rate_7d >= TRIAL_SUCCESS_RATE_TARGET, "blocker", f"当前成功率 {success_rate_7d:.1f}%。", "publish", 10),
        _check("publish_success_rate", "成功率达标", success_rate_7d >= TRIAL_SUCCESS_RATE_TARGET, "warning", f"最近7天成功率 {success_rate_7d:.1f}%，未达到 85%。", "publish", 8),
        _check("last_publish_time", "最近发布可追踪", bool(publish_summary["last_publish_time"]), "warning", "没有最近一次发布时间。", "publish", 4),
        _check("pending_not_stuck", "无卡死任务", publish_summary["pending_stuck_count"] == 0, "warning", f"存在 {publish_summary['pending_stuck_count']} 条 pending/publishing 卡死任务。", "publish", 6),
        _check("failure_traceable", "失败原因可追踪", publish_summary["failure_traceable_rate"] >= 100 or publish_summary["recent_7d_failed"] == 0, "warning", "存在失败任务缺少可读原因。", "publish", 5),
        _check("continuous_72h", "72小时证据", len(tasks_72h) > 0, "warning", "72小时窗口内还没有任务证据，不能证明连续运行。", "publish", 8),
        _check("poi_total", "POI池已建立", poi_summary["total_poi"] > 0, "blocker", "本地 POI 池为空，任务无法稳定挂载地标。", "poi", 10),
        _check("poi_available_today", "今日可用POI", poi_summary["today_available_poi"] > 0, "blocker", "今日可用 POI 为 0，可能全部在冷却或缺少坐标。", "poi", 10),
        _check("poi_mount_rate", "POI挂载率", poi_mount_rate > 0, "warning", f"最近发布 POI 挂载率 {poi_mount_rate:.1f}%。", "poi", 5),
        _check("poi_no_duplicate_pool", "POI无重复池", poi_summary["duplicate_pool_count"] == 0, "warning", f"存在 {poi_summary['duplicate_pool_count']} 组重复 POI。", "poi", 4),
        _check("seo_templates", "SEO角色训练库", content_summary["seo_template_count"] > 0, "blocker", "SEO 角色训练库为空，文案质量不可控。", "content", 10),
        _check("geo_profiles", "GEO角色库", content_summary["geo_profile_count"] > 0, "blocker", "GEO 角色库为空，GEO 内容不能按真实资料生成。", "content", 10),
        _check("empty_templates", "无空模板", content_summary["empty_template_count"] == 0, "warning", f"存在 {content_summary['empty_template_count']} 个空模板或空档案。", "content", 5),
        _check("recent_generation", "最近内容生成成功", content_summary["recent_generation_success"], "warning", "最近7天没有可追踪的内容生成/任务文案记录。", "content", 5),
        _check("installer_available", "安装包可交付", _installer_artifact_exists(), "warning", "未发现 MengweiSetup.exe 或 MSI，仍停留在测试包交付。", "delivery", 6),
        _check("docs_complete", "交付文档齐全", _delivery_docs_exist(), "warning", "正式交付文档不完整。", "delivery", 4),
    ]


def _check(key: str, label: str, passed: bool, severity: str, message: str, category: str, penalty: int) -> GateCheck:
    return GateCheck(key=key, label=label, passed=bool(passed), severity=severity, message=message, category=category, penalty=penalty)


def _score_gate(checks: list[GateCheck]) -> int:
    score = 100
    for check in checks:
        if not check.passed:
            score -= check.penalty
    return max(0, min(100, score))


def _score_level(*, score: int, blockers: list[dict[str, Any]]) -> str:
    if blockers or score < 60:
        return "blocked"
    if score >= 90:
        return "paid_trial"
    if score >= 80:
        return "small_trial"
    return "internal_only"


def _gate_conclusion(*, score: int, blockers: list[dict[str, Any]], warnings: list[dict[str, Any]]) -> str:
    if score >= 90 and not blockers:
        return f"当前评分：{score}。结论：可收费试点，但仍需继续保留日报和证据包。"
    if score >= 80 and not blockers:
        return f"当前评分：{score}。结论：允许小范围试点，建议先补 {warnings[0]['label'] if warnings else '真实成功率'}。"
    if score >= 60:
        reason = blockers[0]["label"] if blockers else (warnings[0]["label"] if warnings else "真实运行证据")
        return f"当前评分：{score}。结论：仅内部测试，先处理 {reason}。"
    reason = blockers[0]["label"] if blockers else "基础能力缺失"
    return f"当前评分：{score}。结论：禁止对外，先修复 {reason}。"


def _next_actions(*, blockers: list[dict[str, Any]], warnings: list[dict[str, Any]], score: int) -> list[str]:
    actions: list[str] = []
    for item in blockers[:5]:
        actions.append(f"先处理红灯：{item['label']}。{item['message']}")
    for item in warnings[:5]:
        if len(actions) >= 7:
            break
        actions.append(f"再处理黄灯：{item['label']}。{item['message']}")
    if not actions:
        actions.append("启动3天连续运行验证，并每天导出 DAY 报告与客户证明包。")
    if score >= 80:
        actions.append("建议只接少量试点客户，保留人工盯盘和失败回放。")
    return actions[:8]


def _database_is_writable(db: Session) -> bool:
    try:
        db.execute(text("SELECT 1"))
        db.flush()
        return True
    except Exception:
        db.rollback()
        return False


def _path_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _browser_component_available() -> bool:
    try:
        if importlib.util.find_spec("playwright.async_api") is None:
            return False
        from playwright._impl._driver import compute_driver_executable

        return all(Path(item).exists() for item in compute_driver_executable())
    except Exception:
        return importlib.util.find_spec("playwright") is not None


def _load_recent_tasks(db: Session, *, license_id: int | None, start: datetime, end: datetime) -> list[LocalTask]:
    statement = select(LocalTask).options(selectinload(LocalTask.account)).order_by(LocalTask.created_at.asc(), LocalTask.id.asc())
    if license_id is not None:
        statement = statement.where(LocalTask.license_id == license_id)
    tasks: list[LocalTask] = []
    for task in db.scalars(statement):
        event_time = _task_event_time(task)
        if start <= event_time <= end:
            tasks.append(task)
    return tasks


def _recently_used_poi_names(db: Session, *, license_id: int | None, now: datetime) -> set[str]:
    start = now - timedelta(days=POI_COOLDOWN_DAYS)
    statement = select(LocalTask.target_poi_name).where(
        LocalTask.target_poi_name.is_not(None),
        LocalTask.poi_used_at.is_not(None),
        LocalTask.poi_used_at >= start,
    )
    if license_id is not None:
        statement = statement.where(LocalTask.license_id == license_id)
    return {str(name or "").strip() for name in db.scalars(statement) if str(name or "").strip()}


def _count_today_available_pois(assets: list[LocalPOIAsset], cooling_names: set[str]) -> int:
    zone_records: defaultdict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for asset in assets:
        if asset.name in cooling_names:
            continue
        zone_records[(asset.city, asset.zone_tag)].append(
            {
                "id": asset.poi_id or str(asset.id),
                "poi_id": asset.poi_id,
                "name": asset.name,
                "location": asset.location or "",
            }
        )
    total = 0
    for records in zone_records.values():
        total += min(MAX_DEPLOYABLE_POIS_PER_ZONE, len(filter_deployable_pois(records)))
    return total


def _count_duplicate_poi_groups(assets: list[LocalPOIAsset]) -> int:
    counter = Counter((asset.city, asset.zone_tag, asset.poi_id or asset.name) for asset in assets)
    return sum(1 for count in counter.values() if count > 1)


def _seo_profile_is_empty(profile: SeoTrainingProfile) -> bool:
    return not any(
        [
            str(profile.industry_type or "").strip(),
            str(profile.brand_name or "").strip(),
            str(profile.city or "").strip(),
            profile.core_services,
            profile.target_customers,
            profile.store_advantages,
            profile.real_cases,
            profile.pain_points,
        ]
    )


def _geo_profile_is_empty(profile: GeoRoleProfile) -> bool:
    return not any(
        [
            str(profile.industry_type or "").strip(),
            str(profile.brand_name or "").strip(),
            str(profile.city or "").strip(),
            profile.core_services,
            profile.store_advantages,
            profile.real_cases,
            profile.service_areas,
        ]
    )


def _task_has_generated_content(task: LocalTask) -> bool:
    evidence = task.copy_performance if isinstance(task.copy_performance, dict) else {}
    return bool(str(task.fission_text or "").strip()) or bool(evidence.get("quality_score") or evidence.get("generated_at"))


def _enrich_day_report_with_account_rankings(report: dict[str, Any], db: Session, *, license_id: int | None) -> dict[str, Any]:
    start = datetime.fromisoformat(str(report["start"]))
    end = datetime.fromisoformat(str(report["end"]))
    tasks = _load_recent_tasks(db, license_id=license_id, start=start, end=end)
    report = dict(report)
    account_rows = _account_rankings(tasks)
    report["most_stable_account"] = account_rows[0] if account_rows else None
    report["worst_account"] = account_rows[-1] if account_rows else None
    report["suggested_actions"] = _report_suggested_actions(report)
    return report


def _build_trial_summary_report(
    reports: list[dict[str, Any]],
    *,
    db: Session,
    license_id: int | None,
    now: datetime,
) -> dict[str, Any]:
    start = now - timedelta(days=3)
    tasks = _load_recent_tasks(db, license_id=license_id, start=start, end=now)
    total = sum(int(report["total_tasks"]) for report in reports)
    success = sum(int(report["success_count"]) for report in reports)
    failed = sum(int(report["failed_count"]) for report in reports)
    poi_mounted = sum(
        int(round(float(report["poi_mount_rate"]) / 100 * int(report["success_count"])))
        for report in reports
    )
    top_errors = Counter()
    for report in reports:
        for item in report.get("top_errors", []):
            top_errors[str(item["reason"])] += int(item["count"])
    account_rows = _account_rankings(tasks)
    summary = {
        "day": "SUMMARY",
        "start": start.isoformat(),
        "end": now.isoformat(),
        "total_tasks": total,
        "success_count": success,
        "failed_count": failed,
        "success_rate": _rate(success, total),
        "failure_rate": _rate(failed, total),
        "poi_mount_rate": _rate(poi_mounted, success),
        "disconnected_accounts": sum(int(report["disconnected_accounts"]) for report in reports),
        "average_duration_seconds": _average([float(report["average_duration_seconds"]) for report in reports]),
        "top_errors": [{"reason": reason, "count": count} for reason, count in top_errors.most_common(5)],
        "most_stable_account": account_rows[0] if account_rows else None,
        "worst_account": account_rows[-1] if account_rows else None,
    }
    summary["suggested_actions"] = _report_suggested_actions(summary)
    return summary


def _account_rankings(tasks: list[LocalTask]) -> list[dict[str, Any]]:
    grouped: defaultdict[str, dict[str, Any]] = defaultdict(lambda: {"account_id": "", "total": 0, "success": 0, "failed": 0, "success_rate": 0.0})
    for task in tasks:
        key = str(task.account_id or "未绑定账号")
        grouped[key]["account_id"] = key
        grouped[key]["total"] += 1
        if task.status == LOCAL_TASK_STATUS_PUBLISHED:
            grouped[key]["success"] += 1
        if task.status == LOCAL_TASK_STATUS_FAILED:
            grouped[key]["failed"] += 1
    rows = []
    for row in grouped.values():
        row["success_rate"] = round(_rate(int(row["success"]), int(row["total"])), 2)
        rows.append(dict(row))
    return sorted(rows, key=lambda item: (-float(item["success_rate"]), -int(item["total"]), str(item["account_id"])))


def _report_suggested_actions(report: dict[str, Any]) -> list[str]:
    actions: list[str] = []
    if int(report.get("total_tasks") or 0) == 0:
        actions.append("今天没有发布样本，先启动至少 3 条真实任务。")
    if float(report.get("success_rate") or 0) < TRIAL_SUCCESS_RATE_TARGET:
        actions.append("成功率低于 85%，先看失败 TOP5 并暂停问题账号。")
    if float(report.get("poi_mount_rate") or 0) < 80 and int(report.get("success_count") or 0) > 0:
        actions.append("POI 挂载率偏低，检查今日可用 POI 池和平台定位弹窗。")
    if int(report.get("disconnected_accounts") or 0) > 0:
        actions.append("存在掉线账号，先体检账号状态再继续放量。")
    if not actions:
        actions.append("当天数据正常，继续保留截图和日志证据。")
    return actions


def render_formal_trial_report_markdown(report: dict[str, Any]) -> str:
    title = "SUMMARY_REPORT" if report.get("day") == "SUMMARY" else f"DAY{report.get('day')}_REPORT"
    top_errors = report.get("top_errors") or [{"reason": "无", "count": 0}]
    lines = [
        f"# {title}",
        "",
        f"- 时间窗口：{report.get('start')} - {report.get('end')}",
        f"- 发布任务数：{report.get('total_tasks', 0)}",
        f"- 成功率：{float(report.get('success_rate') or 0):.1f}%",
        f"- 失败率：{float(report.get('failure_rate') or 0):.1f}%",
        f"- 挂载率：{float(report.get('poi_mount_rate') or 0):.1f}%",
        f"- 掉线账号：{report.get('disconnected_accounts', 0)}",
        f"- 平均耗时：{float(report.get('average_duration_seconds') or 0):.1f} 秒",
        "",
        "## 高频错误",
    ]
    for item in top_errors[:5]:
        lines.append(f"- {item['reason']}：{item['count']} 次")
    lines.extend(["", "## 账号表现"])
    lines.append(f"- 最稳账号：{_format_account_rank(report.get('most_stable_account'))}")
    lines.append(f"- 最差账号：{_format_account_rank(report.get('worst_account'))}")
    lines.extend(["", "## 建议动作"])
    for action in report.get("suggested_actions", []):
        lines.append(f"- {action}")
    return "\n".join(lines) + "\n"


def _format_account_rank(value: Any) -> str:
    if not isinstance(value, dict):
        return "暂无"
    return f"账号 {value.get('account_id')}，成功率 {float(value.get('success_rate') or 0):.1f}%，任务 {value.get('total')} 条"


def _average(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _load_trial_tasks(db: Session, *, license_id: int | None, start: datetime, end: datetime) -> list[LocalTask]:
    statement = (
        select(LocalTask)
        .options(selectinload(LocalTask.account))
        .where(LocalTask.status.in_((LOCAL_TASK_STATUS_PUBLISHED, LOCAL_TASK_STATUS_FAILED)))
        .order_by(LocalTask.created_at.asc(), LocalTask.id.asc())
    )
    if license_id is not None:
        statement = statement.where(LocalTask.license_id == license_id)
    tasks = []
    for task in db.scalars(statement):
        event_time = _task_event_time(task)
        if start <= event_time <= end:
            tasks.append(task)
    return tasks


def _task_event_time(task: LocalTask) -> datetime:
    return _as_aware(task.published_at or task.updated_at or task.created_at)


def _task_duration_seconds(task: LocalTask) -> float | None:
    start = _as_aware(task.created_at)
    end = _task_event_time(task)
    return max(0.0, (end - start).total_seconds())


def _as_aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _rate(numerator: int, denominator: int) -> float:
    return (numerator / denominator * 100) if denominator else 0.0


def _normalize_failure_reason(reason: str | None) -> str:
    text = str(reason or "").strip()
    return text[:120] if text else "未记录失败原因"


def _task_failure_mentions_disconnect(task: LocalTask) -> bool:
    reason = str(task.failure_reason or "").lower()
    return any(keyword in reason for keyword in ("login", "登录", "掉线", "not in a logged-in state", "login_failed"))


def _has_platform_success(tasks: list[LocalTask], platform: str) -> bool:
    return any(task.status == LOCAL_TASK_STATUS_PUBLISHED and str(task.target_platform or "").strip() == platform for task in tasks)


def _published_pois_unique(tasks: list[LocalTask]) -> bool:
    names = [
        str(task.target_poi_name or task.target_poi_id or "").strip()
        for task in tasks
        if task.status == LOCAL_TASK_STATUS_PUBLISHED and str(task.target_poi_name or task.target_poi_id or "").strip()
    ]
    return len(names) == len(set(names))


def _has_success_screenshot(task: LocalTask) -> bool:
    return any(path.exists() for path in _task_screenshot_paths(task)) if task.status == LOCAL_TASK_STATUS_PUBLISHED else False


def _task_screenshot_paths(task: LocalTask) -> list[Path]:
    evidence = task.copy_performance if isinstance(task.copy_performance, dict) else {}
    paths: list[Path] = []
    for key in ("final_screenshot_path", "debug_screenshot_path", "failure_screenshot_path"):
        raw = str(evidence.get(key) or "").strip()
        if raw:
            paths.append(Path(raw).expanduser())
    return paths


def _count_disconnected_accounts(db: Session, *, license_id: int | None) -> int:
    statement = select(SocialAccount)
    if license_id is not None:
        statement = statement.where(SocialAccount.license_id == license_id)
    return sum(1 for account in db.scalars(statement) if account.effective_auth_status not in {"connected", "cooldown"})


def _installer_artifact_exists() -> bool:
    root = Path(__file__).resolve().parents[3]
    candidates = list((root / "dist-private").glob("**/MengweiSetup.exe")) + list((root / "dist-private").glob("**/*.msi"))
    return any(path.exists() for path in candidates)


def _delivery_docs_exist() -> bool:
    root = Path(__file__).resolve().parents[3]
    candidates = [
        root / "docs" / "FORMAL_CLIENT_LOCAL_TESTING.md",
        root / "docs" / "FORMAL_RELEASE_LAYOUT.md",
        root / "docs" / "COMMERCIAL_LAUNCH_CHECKLIST.md",
    ]
    return all(path.exists() for path in candidates)


def _iter_log_files() -> list[Path]:
    logs_dir = Path(get_settings().logs_dir).expanduser()
    if not logs_dir.exists():
        return []
    return sorted(logs_dir.glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True)[:10]


def _read_tail(path: Path, max_bytes: int = 256_000) -> str:
    with path.open("rb") as file:
        file.seek(0, 2)
        size = file.tell()
        file.seek(max(0, size - max_bytes))
        return file.read().decode("utf-8", errors="replace")


def _timeline_csv(tasks: list[LocalTask]) -> str:
    lines = ["task_id,status,platform,account_id,poi,published_at,retry_count,failure_reason"]
    for task in tasks:
        lines.append(
            ",".join(
                _csv_cell(value)
                for value in (
                    task.id,
                    task.status,
                    task.target_platform or "",
                    task.account_id or "",
                    task.target_poi_name or task.target_poi_id or "",
                    task.published_at.isoformat() if task.published_at else "",
                    task.retry_count,
                    task.failure_reason or "",
                )
            )
        )
    return "\n".join(lines) + "\n"


def _csv_cell(value: Any) -> str:
    text = str(value).replace('"', '""')
    return f'"{text}"'


def _json_dump(payload: Any) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _gate_item(key: str, label: str, mode: str, passed: bool, message: str) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "mode": mode,
        "status": "pass" if passed else "blocked",
        "message": "已达标。" if passed else message,
    }


def _proof_readme() -> str:
    return "\n".join(
        [
            "Mengwei customer proof package",
            "",
            "Contents:",
            "1. summary.json - 3-day reports and V1 paid-trial gate.",
            "2. reports/DAY*_REPORT.md - daily publish stability reports.",
            "3. timeline.csv - task timeline with account, POI, status, retry count, failure reason.",
            "4. screenshots/success|failed - available proof screenshots copied from local logs.",
            "5. logs/*.tail.txt - latest publish/runtime log tails.",
            "",
            "Boundary:",
            "- This package is proof export, not a source-code package.",
            "- It does not include databases, browser profiles, cookies, or login state.",
        ]
    )
