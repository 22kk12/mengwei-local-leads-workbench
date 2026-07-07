from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "commercial_preflight.py"
_SPEC = importlib.util.spec_from_file_location("commercial_preflight", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
commercial_preflight = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = commercial_preflight
_SPEC.loader.exec_module(commercial_preflight)


def test_commercial_preflight_passes_core_release_contracts() -> None:
    summary = commercial_preflight.run_preflight()

    checks = {item["key"]: item for item in summary["checks"]}
    assert checks["formal_package_script"]["level"] == "pass"
    assert checks["local_formal_auth_server_script"]["level"] == "pass"
    assert checks["formal_launcher_template"]["level"] == "pass"
    assert checks["open_logs_script"]["level"] == "pass"
    assert checks["first_use_guide"]["level"] == "pass"
    assert checks["auth_server_runbook"]["level"] == "pass"
    assert checks["remote_license_mode"]["level"] == "pass"
    assert checks["license_server_placeholder"]["level"] == "pass"
    assert checks["admin_disabled"]["level"] == "pass"
    assert checks["formal_env_label"]["level"] == "pass"
    assert checks["friendly_startup_text"]["level"] == "pass"
    assert checks["friendly_port_error"]["level"] == "pass"
    assert checks["logs_entrypoint"]["level"] == "pass"
    assert checks["formal_launcher_chinese_encoding"]["level"] == "pass"
    assert checks["formal_launcher_crlf_write"]["level"] == "pass"
    assert checks["formal_launcher_no_bom_write"]["level"] == "pass"
    assert checks["formal_frontend_8020_build"]["level"] == "pass"
    assert checks["skip_build_prefers_formal_backend"]["level"] == "pass"
    assert checks["backend_quality_gates"]["level"] == "pass"
    assert summary["error_count"] == 0


def test_commercial_preflight_reports_missing_required_file(tmp_path) -> None:
    repo_root = tmp_path
    (repo_root / "scripts" / "package-assets").mkdir(parents=True)
    (repo_root / "backend" / "tests").mkdir(parents=True)
    (repo_root / "docs").mkdir()

    (repo_root / "scripts" / "package-assets" / "Start-Mengwei-Formal.cmd").write_text(
        'set "LICENSE_AUTH_MODE=remote"\n'
        'set "LICENSE_SERVER_BASE_URL=__LICENSE_SERVER_BASE_URL__"\n'
        'set "ADMIN_WEB_ENABLED=false"\n'
        "http://127.0.0.1:8000/api/v1/health\n"
        "正式环境\n"
        "正在启动梦未同城增长系统正式版\n"
        "本地服务端口\n"
        "Open-Logs.cmd\n",
        encoding="utf-8",
    )

    summary = commercial_preflight.run_preflight(repo_root)
    checks = {item["key"]: item for item in summary["checks"]}

    assert summary["ready"] is False
    assert summary["error_count"] > 0
    assert checks["formal_package_script"]["level"] == "error"

