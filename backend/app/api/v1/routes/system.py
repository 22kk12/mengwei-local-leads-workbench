from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from fastapi import APIRouter, BackgroundTasks
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.deps import DBSession, OptionalCurrentLicense
from app.core.config import BACKEND_DIR, get_settings
from app.models import LocalPOIAsset, SocialAccount
from app.platform_capabilities import list_supported_account_platforms
from app.runtime_control import service_runtime
from app.schemas.system import (
    CommercialAccountPoolSummary,
    CommercialPoiPoolSummary,
    CommercialReadinessCheck,
    CommercialReadinessResponse,
    DispatchRulePayload,
    MapProviderConfigRead,
    MapProviderConfigSaveRequest,
    MapProviderTestRequest,
    MapProviderTestResponse,
    PlatformCapabilityItem,
    RuntimeStatusResponse,
    ServiceToggleRequest,
    ServiceToggleResponse,
)
from app.services import dispatch_rule_store
from app.services.local_provider_config import (
    MapProviderConfig,
    map_provider_config_status,
    save_map_provider_config,
)
from app.services.poi_service import AmapPOIService, POIServiceError
from app.services.commercial_trial import (
    build_boss_weekly_brief,
    build_trial_report_payload,
    build_trial_run_config_summary,
    build_v1_trial_gate,
    write_customer_proof_package,
    write_trial_reports,
)
from app.services.matrix_rules import (
    ACCOUNT_LEVEL_MAIN,
    ACCOUNT_LEVEL_NEW,
    ACCOUNT_LEVEL_NORMAL,
    ACCOUNT_LEVEL_RISK,
    get_account_level,
)
from app.utils.poi_deploy_pool import DEFAULT_MIN_POI_SPACING_METERS, mark_deployable_pois


router = APIRouter(prefix="/system", tags=["system"])
DIAGNOSTIC_LOG_TAIL_BYTES = 512_000
DIAGNOSTIC_ARTIFACT_LIMIT = 5


@router.get("/platform-capabilities", response_model=list[PlatformCapabilityItem], summary="Get commercial platform capabilities")
async def get_platform_capabilities() -> list[PlatformCapabilityItem]:
    return [
        PlatformCapabilityItem(
            key=item.key,
            label=item.label,
            supports_publish=item.supports_publish,
            commercial_ready=item.commercial_ready,
            experimental=item.experimental,
            geo_signal_only=item.geo_signal_only,
            auto_publish_supported=item.auto_publish_supported,
            manual_publish_recommended=item.manual_publish_recommended,
            publish_mode=item.publish_mode,
            commercial_note=item.commercial_note,
            supports_login_hijack=item.supports_login_hijack,
            supports_launch_environment=item.supports_launch_environment,
            supports_warmup=item.supports_warmup,
            supports_lead_monitoring=item.supports_lead_monitoring,
        )
        for item in list_supported_account_platforms()
    ]


@router.get("/status", response_model=RuntimeStatusResponse, summary="Get runtime service status")
async def get_runtime_status() -> RuntimeStatusResponse:
    status = await service_runtime.get_status()
    return RuntimeStatusResponse(**status)


@router.get("/commercial-readiness", response_model=CommercialReadinessResponse, summary="Get commercial trial readiness")
async def get_commercial_readiness(
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> CommercialReadinessResponse:
    runtime_status = RuntimeStatusResponse(**(await service_runtime.get_status()))
    license_id = current_license.id if current_license else None
    account_pool = _build_account_pool_summary(db, license_id=license_id)
    poi_pool = _build_poi_pool_summary(db, license_id=license_id)
    checks = _build_commercial_readiness_checks(
        account_pool=account_pool,
        poi_pool=poi_pool,
        runtime_status=runtime_status,
    )
    blocking = [item for item in checks if item.level == "error"]
    warnings = [item for item in checks if item.level == "warning"]
    level = "error" if blocking else "warning" if warnings else "ok"
    ready = not blocking
    message = (
        "当前不建议开始客户试跑，请先处理红色问题。"
        if blocking
        else "当前可以小多条试跑，但需要盯住黄色提醒。"
        if warnings
        else "当前满足小多条客户试跑条件。"
    )
    return CommercialReadinessResponse(
        ready=ready,
        level=level,
        message=message,
        checks=checks,
        account_pool=account_pool,
        poi_pool=poi_pool,
        queue=runtime_status.queue,
        recent_failures=runtime_status.recent_failures,
        pending_task_warnings=runtime_status.pending_task_warnings,
    )


@router.post("/diagnostics/export", summary="Export commercial runtime diagnostics")
async def export_runtime_diagnostics(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    background_tasks: BackgroundTasks,
) -> FileResponse:
    runtime_status = RuntimeStatusResponse(**(await service_runtime.get_status()))
    license_id = current_license.id if current_license else None
    account_pool = _build_account_pool_summary(db, license_id=license_id)
    poi_pool = _build_poi_pool_summary(db, license_id=license_id)
    checks = _build_commercial_readiness_checks(
        account_pool=account_pool,
        poi_pool=poi_pool,
        runtime_status=runtime_status,
    )
    diagnostic_payload = _build_diagnostic_payload(
        db,
        license_id=license_id,
        runtime_status=runtime_status,
        account_pool=account_pool,
        poi_pool=poi_pool,
        checks=checks,
    )
    package_path = _write_diagnostic_package(diagnostic_payload)
    background_tasks.add_task(_safe_unlink, package_path)
    return FileResponse(
        package_path,
        media_type="application/zip",
        filename=package_path.name,
    )


@router.post("/backup/export", summary="Export customer data backup")
async def export_customer_data_backup(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    background_tasks: BackgroundTasks,
) -> FileResponse:
    license_id = current_license.id if current_license else None
    package_path = _write_backup_package(database_url=str(db.get_bind().url), license_id=license_id)
    background_tasks.add_task(_safe_unlink, package_path)
    return FileResponse(
        package_path,
        media_type="application/zip",
        filename=package_path.name,
    )


@router.get("/trial-run/config", summary="Get 3-day commercial trial run configuration")
async def get_trial_run_config() -> dict[str, object]:
    return build_trial_run_config_summary()


@router.get("/map-provider/config", response_model=MapProviderConfigRead, summary="Get local map provider config status")
async def get_map_provider_config() -> MapProviderConfigRead:
    return MapProviderConfigRead(**map_provider_config_status())


@router.post("/map-provider/config", response_model=MapProviderConfigRead, summary="Save local map provider config")
async def save_local_map_provider_config(payload: MapProviderConfigSaveRequest) -> MapProviderConfigRead:
    config = MapProviderConfig(
        amap_api_key=payload.amap_api_key,
        amap_proxy_key=payload.amap_proxy_key,
        amap_proxy_base_url=payload.amap_proxy_base_url,
        amap_js_key=payload.amap_js_key,
    )
    save_map_provider_config(config)
    return MapProviderConfigRead(**map_provider_config_status())


@router.post("/map-provider/test", response_model=MapProviderTestResponse, summary="Test local map provider config")
async def test_local_map_provider_config(payload: MapProviderTestRequest) -> MapProviderTestResponse:
    config = MapProviderConfig(
        amap_api_key=payload.amap_api_key,
        amap_proxy_key=payload.amap_proxy_key,
        amap_proxy_base_url=payload.amap_proxy_base_url,
    )
    service = AmapPOIService()
    try:
        if config.amap_proxy_key.strip() and config.amap_proxy_base_url.strip():
            payload = service._request_proxy_json_with_retries(
                path="/v3/place/text",
                params={
                    "platform": "JS",
                    "s": "rsv3",
                    "logversion": "2.0",
                    "key": config.amap_proxy_key.strip(),
                    "sdkversion": "2.3.5.6",
                    "appname": service.PROXY_APPNAME,
                    "language": "zh_cn",
                    "csid": "map_config_test",
                    "callback": service.PROXY_CALLBACK,
                    "keywords": "本地城市市",
                    "city": "本地城市",
                    "citylimit": "true",
                    "offset": 1,
                    "page": 1,
                    "extensions": "base",
                },
                channel_name="AMap 配置测试",
            )
            if payload.get("status") != "1" or str(payload.get("infocode") or "") != "10000":
                raise service._map_upstream_error(str(payload.get("info") or "upstream error"))
            return MapProviderTestResponse(ok=True, mode="proxy", message="地图代理配置可用。")
        if config.amap_api_key.strip():
            payload = service._request_json_with_retries(
                url=service.OFFICIAL_TEXT_SEARCH_URL,
                params={
                    "key": config.amap_api_key.strip(),
                    "keywords": "本地城市市",
                    "city": "本地城市",
                    "citylimit": "true",
                    "offset": 1,
                    "page": 1,
                    "extensions": "base",
                },
                channel_name="AMap 官方配置测试",
            )
            if payload.get("status") != "1":
                raise service._map_upstream_error(str(payload.get("info") or "upstream error"))
            return MapProviderTestResponse(ok=True, mode="official", message="地图 Web 服务 Key 可用。")
        return MapProviderTestResponse(ok=False, mode="missing", message="请先填写高德 Web 服务 Key。")
    except POIServiceError as exc:
        return MapProviderTestResponse(ok=False, mode="error", message=str(exc))


@router.get("/trial-run/v1-gate", summary="Get V1 paid trial gate status")
async def get_v1_trial_gate(db: DBSession, current_license: OptionalCurrentLicense) -> dict[str, object]:
    return build_v1_trial_gate(db, license_id=current_license.id if current_license else None)


@router.get("/trial-run/report/{report_key}", summary="Get V1 trial daily or summary report")
async def get_trial_run_report(
    report_key: str,
    db: DBSession,
    current_license: OptionalCurrentLicense,
) -> dict[str, object]:
    normalized = report_key.lower().strip()
    if normalized not in {"day1", "day2", "day3", "summary"}:
        normalized = "summary"
    return build_trial_report_payload(
        db,
        license_id=current_license.id if current_license else None,
        report_key=normalized,
    )


@router.get("/trial-run/boss-brief", summary="Generate owner-facing V1 paid-trial brief")
async def get_trial_run_boss_brief(db: DBSession, current_license: OptionalCurrentLicense) -> dict[str, object]:
    return build_boss_weekly_brief(db, license_id=current_license.id if current_license else None)


@router.post("/trial-run/reports/export", summary="Export 3-day trial daily reports")
async def export_trial_run_reports(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    background_tasks: BackgroundTasks,
) -> FileResponse:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    package_path = Path(tempfile.gettempdir()) / f"mengwei-trial-reports-{timestamp}.zip"
    with tempfile.TemporaryDirectory(prefix="mengwei-trial-reports-") as temp_dir:
        temp_path = Path(temp_dir)
        write_trial_reports(
            db,
            license_id=current_license.id if current_license else None,
            output_dir=temp_path / "reports",
        )
        with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("README.txt", "DAY1/DAY2/DAY3 reports for Mengwei paid trial validation.\n")
            for item_path in temp_path.rglob("*"):
                if item_path.is_file():
                    archive.write(item_path, item_path.relative_to(temp_path).as_posix())
    background_tasks.add_task(_safe_unlink, package_path)
    return FileResponse(package_path, media_type="application/zip", filename=package_path.name)


@router.post("/trial-run/customer-proof/export", summary="Export customer proof package")
async def export_customer_proof_package(
    db: DBSession,
    current_license: OptionalCurrentLicense,
    background_tasks: BackgroundTasks,
) -> FileResponse:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    package_path = Path(tempfile.gettempdir()) / f"customer-proof-{timestamp}.zip"
    write_customer_proof_package(
        db,
        license_id=current_license.id if current_license else None,
        package_path=package_path,
    )
    background_tasks.add_task(_safe_unlink, package_path)
    return FileResponse(package_path, media_type="application/zip", filename="customer-proof.zip")


@router.get("/dispatch-rules", response_model=DispatchRulePayload, summary="Get global dispatch rules")
async def get_dispatch_rules() -> DispatchRulePayload:
    return dispatch_rule_store.load()


@router.post("/dispatch-rules", response_model=DispatchRulePayload, summary="Save global dispatch rules")
async def save_dispatch_rules(payload: DispatchRulePayload) -> DispatchRulePayload:
    return dispatch_rule_store.save(payload)


@router.post(
    "/scheduler/toggle",
    response_model=ServiceToggleResponse,
    summary="Toggle task scheduler runtime",
)
async def toggle_scheduler(payload: ServiceToggleRequest) -> ServiceToggleResponse:
    status = await service_runtime.toggle_scheduler(payload.active)
    action = "启动" if status["active"] else "暂停"
    return ServiceToggleResponse(
        service="scheduler",
        active=status["active"],
        task_running=status["task_running"],
        message=f"调度服务已成功{action}",
    )


@router.post(
    "/monitor/toggle",
    response_model=ServiceToggleResponse,
    summary="Toggle lead monitor runtime",
)
async def toggle_monitor(payload: ServiceToggleRequest) -> ServiceToggleResponse:
    status = await service_runtime.toggle_monitor(payload.active)
    action = "启动" if status["active"] else "暂停"
    return ServiceToggleResponse(
        service="monitor",
        active=status["active"],
        task_running=status["task_running"],
        message=f"线索监控已成功{action}",
    )


def _build_commercial_readiness_checks(
    *,
    account_pool: CommercialAccountPoolSummary,
    poi_pool: CommercialPoiPoolSummary,
    runtime_status: RuntimeStatusResponse,
) -> list[CommercialReadinessCheck]:
    checks: list[CommercialReadinessCheck] = []

    task_count = int(runtime_status.queue.total)

    checks.append(
        CommercialReadinessCheck(
            key="scheduler",
            label="发布调度",
            level="ok" if runtime_status.scheduler.active else "warning",
            message="调度器运行中。" if runtime_status.scheduler.active else "调度器未启动，自动发布队列不会继续执行。",
        )
    )
    checks.append(
        CommercialReadinessCheck(
            key="accounts",
            label="账号状态",
            level="ok" if account_pool.publishable else "error",
            message=(
                f"已有 {account_pool.publishable} 个可派发账号；在线 {account_pool.connected} 个，风险号 {account_pool.risk_account} 个，冷却 {account_pool.cooldown} 个。"
                if account_pool.publishable
                else "没有可派发账号。风险号、冷却号、掉线号都不会进入自动发布，请先体检账号或调整账号分层。"
            ),
        )
    )
    if account_pool.invalid:
        checks.append(
            CommercialReadinessCheck(
                key="account_invalid",
                label="账号异常",
                level="warning",
                message=f"有 {account_pool.invalid} 个账号未通过状态检查，发布前需要重新体检或暂停使用。",
            )
        )
    if account_pool.cooldown:
        checks.append(
            CommercialReadinessCheck(
                key="account_cooldown",
                label="账号冷却",
                level="warning",
                message=f"有 {account_pool.cooldown} 个账号处于冷却中，系统不会继续给这些账号派发任务。",
            )
        )
    if account_pool.risk_account:
        checks.append(
            CommercialReadinessCheck(
                key="account_risk",
                label="风险号托底",
                level="warning" if account_pool.publishable else "error",
                message=(
                    f"有 {account_pool.risk_account} 个账号标记为高风险号，系统会自动排除这些账号。"
                    if account_pool.publishable
                    else f"当前 {account_pool.risk_account} 个在线账号均不可派发，请先把可用账号调整为新号、普通号或主力号。"
                ),
            )
        )
    checks.append(
        CommercialReadinessCheck(
            key="poi_pool",
            label="POI 城市池",
            level="ok" if poi_pool.deployable_zone_count else "error",
            message=(
                f"已有 {poi_pool.deployable_zone_count} 个区域可投放，1 公里筛选后剩余 {poi_pool.deployable_poi_count} 个母级 POI。"
                if poi_pool.deployable_zone_count
                else "没有可投放 POI 城市池，请先扫描区县并保留 1 公里间隔后的母级 POI。"
            ),
        )
    )
    checks.append(
        CommercialReadinessCheck(
            key="task_closure",
            label="单条任务闭环",
            level="ok" if task_count and not runtime_status.pending_task_warnings else "warning",
            message=(
                "待发布任务已包含必要绑定。"
                if task_count and not runtime_status.pending_task_warnings
                else "仍有任务缺账号、视频、文案、POI 或人设快照，发布前请先修复。"
            ),
        )
    )
    checks.append(
        CommercialReadinessCheck(
            key="failure_queue",
            label="失败队列",
            level="ok" if runtime_status.queue.failed == 0 else "warning",
            message=(
                "失败队列为空。"
                if runtime_status.queue.failed == 0
                else f"当前有 {runtime_status.queue.failed} 条失败任务，请先查看失败原因再继续放量。"
            ),
        )
    )
    return checks


def _build_account_pool_summary(db: DBSession, *, license_id: int | None) -> CommercialAccountPoolSummary:
    statement = select(SocialAccount)
    if license_id is not None:
        statement = statement.where(SocialAccount.license_id == license_id)
    accounts = list(db.scalars(statement))
    summary = CommercialAccountPoolSummary(total=len(accounts))

    for account in accounts:
        effective_status = account.effective_auth_status
        account_level = get_account_level(account)
        if effective_status == "connected":
            summary.connected += 1
        elif effective_status == "cooldown":
            summary.cooldown += 1
        else:
            summary.invalid += 1

        if account_level == ACCOUNT_LEVEL_NEW:
            summary.new_account += 1
        elif account_level == ACCOUNT_LEVEL_MAIN:
            summary.main_account += 1
        elif account_level == ACCOUNT_LEVEL_RISK:
            summary.risk_account += 1
        else:
            summary.normal_account += 1

        if effective_status == "connected" and account_level != ACCOUNT_LEVEL_RISK:
            summary.publishable += 1

    return summary


def _build_poi_pool_summary(db: DBSession, *, license_id: int | None) -> CommercialPoiPoolSummary:
    statement = select(LocalPOIAsset).order_by(LocalPOIAsset.city.asc(), LocalPOIAsset.zone_tag.asc(), LocalPOIAsset.id.asc())
    if license_id is not None:
        statement = statement.where(LocalPOIAsset.license_id == license_id)
    records = list(db.scalars(statement))
    zones: dict[tuple[str, str], list[dict[str, str | int | None]]] = {}
    for record in records:
        zone_key = (record.city, record.zone_tag)
        zones.setdefault(zone_key, []).append(
            {
                "asset_id": record.id,
                "id": record.poi_id,
                "poi_id": record.poi_id,
                "name": record.name,
                "location": record.location or "",
            }
        )

    deployable_zone_count = 0
    deployable_poi_count = 0
    for zone_records in zones.values():
        _, zone_deployable_count = mark_deployable_pois(
            zone_records,
            min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
        )
        if zone_deployable_count > 0:
            deployable_zone_count += 1
            deployable_poi_count += zone_deployable_count

    return CommercialPoiPoolSummary(
        zone_count=len(zones),
        deployable_zone_count=deployable_zone_count,
        total_poi_count=len(records),
        deployable_poi_count=deployable_poi_count,
        min_spacing_meters=DEFAULT_MIN_POI_SPACING_METERS,
    )


def _build_diagnostic_payload(
    db: DBSession,
    *,
    license_id: int | None,
    runtime_status: RuntimeStatusResponse,
    account_pool: CommercialAccountPoolSummary,
    poi_pool: CommercialPoiPoolSummary,
    checks: list[CommercialReadinessCheck],
) -> dict[str, object]:
    account_statement = select(SocialAccount).order_by(SocialAccount.id.asc())
    poi_statement = select(LocalPOIAsset.city, LocalPOIAsset.zone_tag).group_by(LocalPOIAsset.city, LocalPOIAsset.zone_tag)
    if license_id is not None:
        account_statement = account_statement.where(SocialAccount.license_id == license_id)
        poi_statement = poi_statement.where(LocalPOIAsset.license_id == license_id)

    account_statuses = [
        {
            "id": account.id,
            "platform": account.platform,
            "display_name": account.display_name,
            "target_city": account.target_city,
            "area_keyword": account.area_keyword,
            "auth_status": account.auth_status,
            "effective_auth_status": account.effective_auth_status,
            "account_level": get_account_level(account),
            "last_synced_at": account.last_synced_at,
        }
        for account in db.scalars(account_statement)
    ]
    poi_zones = [
        {
            "city": row[0],
            "zone_tag": row[1],
        }
        for row in db.execute(poi_statement).all()
    ]
    return {
        "exported_at": datetime.now(timezone.utc),
        "license_id": license_id,
        "commercial_readiness": {
            "ready": not any(check.level == "error" for check in checks),
            "checks": [check.model_dump() for check in checks],
            "account_pool": account_pool.model_dump(),
            "poi_pool": poi_pool.model_dump(),
        },
        "runtime_status": runtime_status.model_dump(),
        "account_statuses": account_statuses,
        "poi_zones": poi_zones,
    }


def _write_diagnostic_package(payload: dict[str, object]) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    package_path = Path(tempfile.gettempdir()) / f"matrix-diagnostics-{timestamp}.zip"
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.txt", _diagnostic_readme())
        archive.writestr("diagnostics.json", _to_json(payload))
        archive.writestr("runtime_status.json", _to_json(payload["runtime_status"]))
        archive.writestr("commercial_readiness.json", _to_json(payload["commercial_readiness"]))
        for log_path in _iter_diagnostic_log_paths():
            archive.writestr(f"logs/{log_path.name}.tail.txt", _read_file_tail(log_path))
        for artifact_path in _iter_recent_debug_artifacts():
            archive.write(artifact_path, f"artifacts/{artifact_path.name}")
    return package_path


def _write_backup_package(*, database_url: str, license_id: int | None) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    package_path = Path(tempfile.gettempdir()) / f"matrix-data-backup-{timestamp}.zip"
    database_paths = _resolve_backup_database_paths(database_url, license_id=license_id)

    with tempfile.TemporaryDirectory(prefix="matrix-backup-") as temp_dir:
        temp_path = Path(temp_dir)
        manifest = {
            "exported_at": datetime.now(timezone.utc),
            "license_id": license_id,
            "database_files": [],
            "excluded": [
                "browser_profiles",
                "logs",
                "runtime",
                "source_code",
                "playwright_browser_cache",
            ],
        }

        data_dir = temp_path / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        for source_path in database_paths:
            if not source_path.exists() or not source_path.is_file():
                continue
            target_name = source_path.name
            target_path = data_dir / target_name
            shutil.copy2(source_path, target_path)
            manifest["database_files"].append(
                {
                    "name": target_name,
                    "size": target_path.stat().st_size,
                }
            )

        (temp_path / "README.txt").write_text(_backup_readme(), encoding="utf-8")
        (temp_path / "manifest.json").write_text(_to_json(manifest), encoding="utf-8")
        with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for item_path in temp_path.rglob("*"):
                if item_path.is_file():
                    archive.write(item_path, item_path.relative_to(temp_path).as_posix())
    return package_path


def _resolve_backup_database_paths(database_url: str, *, license_id: int | None) -> list[Path]:
    paths: list[Path] = []
    if database_url.startswith("sqlite:///"):
        raw_path = database_url.removeprefix("sqlite:///")
        paths.append(Path(raw_path).expanduser().resolve())

    from app.db.session import TENANT_DATA_DIR

    if license_id is None:
        if TENANT_DATA_DIR.exists():
            paths.extend(sorted(TENANT_DATA_DIR.glob("license_*.db")))
    else:
        paths.append((TENANT_DATA_DIR / f"license_{license_id}.db").resolve())

    seen: set[str] = set()
    unique_paths: list[Path] = []
    for path in paths:
        normalized = str(path)
        if normalized not in seen:
            seen.add(normalized)
            unique_paths.append(path)
    return unique_paths


def _iter_diagnostic_log_paths() -> list[Path]:
    settings = get_settings()
    candidates = [BACKEND_DIR / "tauri-backend.log"]
    logs_dir = Path(settings.logs_dir).expanduser()
    if logs_dir.exists():
        candidates.extend(sorted(logs_dir.glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True))
    return [path for path in candidates if path.exists() and path.is_file()]


def _iter_recent_debug_artifacts() -> list[Path]:
    logs_dir = Path(get_settings().logs_dir).expanduser()
    if not logs_dir.exists():
        return []
    candidates: list[Path] = []
    for pattern in ("*.png", "*.jpg", "*.jpeg", "*.json"):
        candidates.extend(logs_dir.glob(pattern))
    return sorted(candidates, key=lambda path: path.stat().st_mtime, reverse=True)[:DIAGNOSTIC_ARTIFACT_LIMIT]


def _read_file_tail(path: Path, max_bytes: int = DIAGNOSTIC_LOG_TAIL_BYTES) -> str:
    with path.open("rb") as file:
        file.seek(0, 2)
        size = file.tell()
        file.seek(max(0, size - max_bytes))
        data = file.read()
    return data.decode("utf-8", errors="replace")


def _to_json(payload: object) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, default=str)


def _diagnostic_readme() -> str:
    return "\n".join(
        [
            "Mengwei diagnostics package",
            "",
            "Read these files first:",
            "1. commercial_readiness.json - commercial blockers, account pool, POI pool, queue warnings.",
            "2. runtime_status.json - scheduler, monitor, queue, recent failures.",
            "3. diagnostics.json - combined support snapshot.",
            "4. logs/*.tail.txt - latest backend logs only.",
            "5. artifacts/* - recent debug screenshots or JSON artifacts if available.",
            "",
            "Privacy boundary:",
            "- This package must not include database files, source code, browser profiles, cookies, or QR login state.",
            "- Use /api/v1/system/backup/export only when a customer data backup is explicitly needed.",
            "",
            "Known boundary:",
            "- This package can explain current local runtime state.",
            "- It does not prove remote server reachability or 3-day publishing stability.",
        ]
    )


def _backup_readme() -> str:
    return "\n".join(
        [
            "Mengwei customer data backup",
            "",
            "Contents:",
            "1. manifest.json - export time, license id, database file list, excluded runtime folders.",
            "2. data/*.db - SQLite customer/business data files.",
            "",
            "Excluded on purpose:",
            "- browser_profiles, logs, runtime, source_code, playwright_browser_cache.",
            "- These exclusions reduce the risk of leaking QR login state, debug logs, or source code.",
            "",
            "Restore boundary:",
            "- This is a file-level backup for controlled support and migration.",
            "- Stop the local app before restoring database files.",
            "- A backup does not replace remote authorization or production disaster recovery.",
        ]
    )


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass

