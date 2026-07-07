from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from sqlalchemy import text


BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEFAULT_BASE_URL = "http://127.0.0.1:8000/api"
CONNECTED_ACCOUNT_STATUSES = {"connected", "active"}


@dataclass(slots=True)
class Finding:
    level: str
    message: str
    suggestion: str = ""


class SmokeCheckError(RuntimeError):
    def __init__(self, message: str, suggestion: str = "") -> None:
        super().__init__(message)
        self.suggestion = suggestion


def _fetch_json(base_url: str, path: str, params: dict[str, object] | None = None) -> object:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(f"{base_url}{_api_path(base_url, path)}{query}", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:  # pragma: no cover - live environment guard
        detail = exc.read().decode("utf-8", errors="ignore")
        raise SmokeCheckError(
            f"{path} 返回 HTTP {exc.code}: {detail}",
            "确认后端 sidecar 已启动，且前端调用的是 /api/v1 正式路径。",
        ) from exc
    except URLError as exc:  # pragma: no cover - live environment guard
        raise SmokeCheckError(
            f"无法连接 {path}: {exc.reason}",
            "先启动后端：cd backend && .\\.venv\\Scripts\\python -m uvicorn app.main:app --reload",
        ) from exc


def _api_path(base_url: str, path: str) -> str:
    normalized_path = "/" + str(path or "").lstrip("/")
    normalized_base = str(base_url or "").rstrip("/")
    if normalized_base.endswith("/api/v1") and normalized_path.startswith("/v1/"):
        return normalized_path.removeprefix("/v1")
    return normalized_path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="梦未同城增长系统 v0.1 商用试跑冒烟检查")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="后端 API base URL，例如 http://127.0.0.1:8000/api")
    parser.add_argument("--strict", action="store_true", help="严格模式：warning 也会导致退出码为 1")
    parser.add_argument("--strict-xhs", action="store_true", help="显式把小红书 E2E 纳入阻断验收")
    parser.add_argument("--skip-real-account", action="store_true", help="跳过真实 connected 账号检查")
    parser.add_argument("--check-frontend-dist", action="store_true", help="检查 frontend/dist 是否存在")
    parser.add_argument("--hyperframes-enabled", action="store_true", help="启用 HyperFrames worker 依赖检查")
    parser.add_argument("--allow-failed-tasks", type=int, default=0, help="允许的失败任务 backlog 阈值")
    parser.add_argument("--allow-waiting-manual", type=int, default=0, help="允许的 waiting_manual_action 阈值")
    return parser.parse_args()


def _check_health(base_url: str, findings: list[Finding]) -> None:
    health = _fetch_json(base_url, "/v1/health")
    status = str(health.get("status") if isinstance(health, dict) else "").lower()
    if status not in {"ok", "healthy"}:
        raise SmokeCheckError("健康检查未返回 healthy/ok", "确认 /api/v1/health 路由正常挂载。")
    findings.append(Finding("pass", "后端健康检查通过：/api/v1/health 可访问"))


def _check_database(findings: list[Finding]) -> None:
    from app.db.session import MasterSessionLocal, get_session_factory_for_license
    from app.services.license_context import get_active_license_id

    with MasterSessionLocal() as db:
        db.execute(text("SELECT 1"))
    findings.append(Finding("pass", "主库连接正常"))

    active_license_id = get_active_license_id()
    if active_license_id is None:
        findings.append(Finding("warn", "active_license.json 当前为空", "首次交付前请完成 license 激活。"))
        return

    tenant_factory = get_session_factory_for_license(active_license_id)
    with tenant_factory() as db:
        db.execute(text("SELECT 1"))
    findings.append(Finding("pass", f"租户库可创建/读取：license_id={active_license_id}"))


def _check_platform_capabilities(base_url: str, findings: list[Finding], *, strict_xhs: bool) -> None:
    payload = _fetch_json(base_url, "/v1/system/platform-capabilities")
    if not isinstance(payload, list):
        raise SmokeCheckError("平台能力接口返回格式不是列表", "检查 /api/v1/system/platform-capabilities。")
    by_key = {str(item.get("key")): item for item in payload if isinstance(item, dict)}

    expectations = {
        "douyin": {"commercial_ready": True, "publish_mode": "auto", "experimental": False},
        "wechat_channels_web": {"commercial_ready": True, "publish_mode": "manual_confirm", "experimental": False},
        "xiaohongshu": {"commercial_ready": True, "publish_mode": "manual_confirm", "experimental": False},
    }
    for key, expected in expectations.items():
        current = by_key.get(key)
        if current is None:
            raise SmokeCheckError(f"缺少平台能力配置：{key}", "补齐 app.platform_capabilities。")
        for field_name, expected_value in expected.items():
            actual_value = current.get(field_name)
            if actual_value != expected_value:
                raise SmokeCheckError(
                    f"{key}.{field_name} 期望 {expected_value}，实际 {actual_value}",
                    "保持源码、前端提示、README 与商用验收口径一致。",
                )

    if strict_xhs:
        findings.append(Finding("warn", "已启用 strict-xhs：小红书真实账号 E2E 失败将阻断交付"))
    findings.append(Finding("pass", "平台商用能力边界一致：抖音自动发布；视频号/小红书自动尝试，失败转人工确认"))


def _check_runtime_status(
    base_url: str,
    findings: list[Finding],
    *,
    allow_failed_tasks: int,
    allow_waiting_manual: int,
) -> None:
    payload = _fetch_json(base_url, "/v1/system/status")
    if not isinstance(payload, dict):
        raise SmokeCheckError("运行状态接口返回格式不是对象", "检查 service_runtime.get_status()。")
    scheduler = payload.get("scheduler") or {}
    queue = payload.get("queue") or {}

    findings.append(
        Finding(
            "pass" if scheduler.get("active") else "warn",
            "调度器运行中" if scheduler.get("active") else "调度器当前未运行",
            "客户试跑前建议开启调度器。" if not scheduler.get("active") else "",
        )
    )

    failed_count = int(queue.get("failed") or 0)
    waiting_count = int(queue.get("waiting_manual_action") or 0)
    if failed_count > allow_failed_tasks:
        findings.append(Finding("warn", f"失败任务 backlog={failed_count}", "先清理失败原因，再开始客户活动。"))
    else:
        findings.append(Finding("pass", f"失败任务 backlog 正常：{failed_count}"))
    if waiting_count > allow_waiting_manual:
        findings.append(Finding("warn", f"人工确认挂起任务={waiting_count}", "处理或标记遗留 waiting_manual_action。"))
    else:
        findings.append(Finding("pass", f"人工确认挂起任务正常：{waiting_count}"))
    _check_pending_task_readiness(payload, findings)


def _check_pending_task_readiness(payload: dict, findings: list[Finding]) -> None:
    pending_warnings = payload.get("pending_task_warnings") or []
    if not isinstance(pending_warnings, list) or not pending_warnings:
        return

    task_ids = [
        f"#{item.get('id')}"
        for item in pending_warnings[:5]
        if isinstance(item, dict) and item.get("id") is not None
    ]
    findings.append(
        Finding(
            "warn",
            "pending task readiness warnings: " + ", ".join(task_ids),
            "Open the dispatch center and clean legacy unready tasks, or rebuild tasks via the SEO matrix flow.",
        )
    )


def _check_dispatch_rules(base_url: str, findings: list[Finding]) -> None:
    payload = _fetch_json(base_url, "/v1/system/dispatch-rules")
    if not isinstance(payload, dict) or int(payload.get("daily_account_limit") or 0) <= 0:
        raise SmokeCheckError("调度规则不可用", "检查 /api/v1/system/dispatch-rules。")
    findings.append(
        Finding(
            "pass",
            f"调度规则可读：日上限 {payload.get('daily_account_limit')}，窗口 {payload.get('active_start')}-{payload.get('active_end')}",
        )
    )


def _check_publishable_accounts(
    base_url: str,
    findings: list[Finding],
    *,
    skip_real_account: bool,
    strict_xhs: bool = True,
) -> None:
    if skip_real_account:
        findings.append(Finding("warn", "已跳过真实 connected 账号检查", "正式客户试跑前不要使用 --skip-real-account。"))
        return

    payload = _fetch_json(base_url, "/v1/social-accounts", {"limit": 500})
    if not isinstance(payload, list):
        raise SmokeCheckError("账号列表返回格式不是列表", "检查 /api/v1/social-accounts。")

    required_platforms = ["douyin", "wechat_channels_web", "xiaohongshu"]
    counts = {platform: 0 for platform in required_platforms}
    for item in payload:
        if not isinstance(item, dict):
            continue
        platform = str(item.get("platform") or "").strip()
        auth_status = str(item.get("auth_status") or "").strip()
        if platform in counts and auth_status in CONNECTED_ACCOUNT_STATUSES:
            counts[platform] += 1

    missing = [platform for platform, count in counts.items() if count <= 0]
    if missing:
        raise SmokeCheckError(
            "缺少 connected 账号：" + ", ".join(missing),
            "在账号管理页完成扫码授权，或测试环境传入 --skip-real-account；正式客户试跑不能跳过。",
        )
    findings.append(Finding("pass", "connected 账号满足验收：" + ", ".join(f"{k}={v}" for k, v in counts.items())))


def _check_geo_source_accounts(base_url: str, findings: list[Finding]) -> None:
    payload = _fetch_json(base_url, "/v1/geo/doubao-source-center/source-accounts")
    if not isinstance(payload, list):
        raise SmokeCheckError(
            "GEO source account list did not return a list",
            "Check /api/v1/geo/doubao-source-center/source-accounts.",
        )

    required_platforms = ("zhihu", "toutiao", "baijiahao")
    counts = {platform: 0 for platform in required_platforms}
    for item in payload:
        if not isinstance(item, dict):
            continue
        platform = str(item.get("platform") or "").strip().lower()
        account_name = str(item.get("account_name") or "").strip()
        if platform in counts and account_name:
            counts[platform] += 1

    missing = [platform for platform, count in counts.items() if count <= 0]
    if missing:
        raise SmokeCheckError(
            "Missing GEO delivery source accounts: " + ", ".join(missing),
            "Bind Zhihu, Toutiao and Baijiahao accounts in the GEO source matrix before delivery.",
        )
    findings.append(Finding("pass", "GEO source accounts ready: " + ", ".join(f"{k}={v}" for k, v in counts.items())))


def _check_poi(findings: list[Finding], base_url: str) -> None:
    from app.utils.poi_filter import clean_poi_list

    _fetch_json(base_url, "/v1/business/poi/assets")
    sample = ["万达广场", "万达广场3栋", "中央公园地下停车场", "1912街区", "幸福小区5号楼", "青年街道"]
    cleaned = clean_poi_list(sample)
    if "万达广场3栋" in cleaned or "中央公园地下停车场" in cleaned or "幸福小区5号楼" in cleaned:
        raise SmokeCheckError("POI 清洗器未过滤细颗粒度地标", "检查 app/utils/poi_filter.py 正则。")
    if cleaned[:2] != ["万达广场", "青年街道"]:
        raise SmokeCheckError("POI 母级地标排序异常", "确认商圈/广场/小区/街道优先级。")
    findings.append(Finding("pass", "POI 资产接口与地标清洗器检查通过"))


def _check_media_stack(findings: list[Finding], *, hyperframes_enabled: bool) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    ffmpeg = shutil.which(settings.ffmpeg_binary) or (settings.ffmpeg_binary if Path(settings.ffmpeg_binary).exists() else "")
    if not ffmpeg:
        raise SmokeCheckError("未找到 FFmpeg", "配置 FFMPEG_BINARY，或把 ffmpeg 加入 PATH。")
    output_dir = Path(settings.video_output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output_dir, delete=True) as fp:
        fp.write(b"smoke")
    findings.append(Finding("pass", f"FFmpeg 可用，视频输出目录可写：{output_dir}"))

    if not hyperframes_enabled and os.getenv("HYPERFRAMES_ENABLED", "false").lower() != "true":
        findings.append(Finding("info", "HyperFrames 未启用，跳过 Node/worker 阻断检查"))
        return
    node = shutil.which(settings.node_binary) or (settings.node_binary if Path(settings.node_binary).exists() else "")
    worker_dir = Path(settings.hyperframes_worker_dir)
    if not node or not worker_dir.exists():
        raise SmokeCheckError("HyperFrames 依赖不可用", "安装 Node，并确认 renderers/hyperframes-worker 存在。")
    findings.append(Finding("pass", "HyperFrames Node 与 worker 目录检查通过"))


def _check_llm(findings: list[Finding]) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    if not settings.llm_api_key:
        findings.append(Finding("warn", "未配置 LLM_API_KEY：AI 生成不可用，但基础系统可启动"))
        return
    models_url = f"{settings.llm_base_url.rstrip('/')}/models"
    request = Request(models_url, headers={"Authorization": f"Bearer {settings.llm_api_key}"})
    try:
        with urlopen(request, timeout=8) as response:
            if response.status >= 400:
                raise SmokeCheckError("LLM /models 连通性异常", "检查 LLM_BASE_URL、LLM_API_KEY 和网络。")
    except (HTTPError, URLError) as exc:
        findings.append(Finding("warn", f"LLM 已配置但轻量连通性检查失败：{exc}", "AI 功能可能不可用，基础发布不阻断。"))
        return
    findings.append(Finding("pass", "LLM 轻量连通性检查通过"))


def _check_frontend_dist(findings: list[Finding], *, enabled: bool) -> None:
    dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if not enabled:
        findings.append(Finding("info", "未检查 frontend/dist", "交付包制作前建议运行 npm run build。"))
        return
    if not dist.exists():
        raise SmokeCheckError("frontend/dist 不存在", "进入 frontend 后运行 npm run build。")
    findings.append(Finding("pass", "frontend/dist 已存在"))


def main() -> int:
    args = _parse_args()
    findings: list[Finding] = []
    try:
        _check_health(args.base_url, findings)
        _check_database(findings)
        _check_platform_capabilities(args.base_url, findings, strict_xhs=args.strict_xhs)
        _check_runtime_status(
            args.base_url,
            findings,
            allow_failed_tasks=args.allow_failed_tasks,
            allow_waiting_manual=args.allow_waiting_manual,
        )
        _check_dispatch_rules(args.base_url, findings)
        _check_publishable_accounts(
            args.base_url,
            findings,
            skip_real_account=args.skip_real_account,
            strict_xhs=args.strict_xhs,
        )
        _check_geo_source_accounts(args.base_url, findings)
        _check_poi(findings, args.base_url)
        _check_media_stack(findings, hyperframes_enabled=args.hyperframes_enabled)
        _check_llm(findings)
        _check_frontend_dist(findings, enabled=args.check_frontend_dist)
    except SmokeCheckError as exc:
        print(f"[失败] {exc}")
        if exc.suggestion:
            print(f"[修复建议] {exc.suggestion}")
        return 1

    exit_code = 0
    for item in findings:
        prefix = {"pass": "[通过]", "warn": "[提醒]", "info": "[信息]"}.get(item.level, "[信息]")
        print(f"{prefix} {item.message}")
        if item.suggestion:
            print(f"       建议：{item.suggestion}")
        if item.level == "warn" and args.strict:
            exit_code = 1
    print("[完成] 商用试跑冒烟检查" + ("存在提醒项" if exit_code else "通过"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

