from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(slots=True)
class PreflightCheck:
    key: str
    level: str
    message: str
    fix: str = ""


def run_preflight(repo_root: Path = REPO_ROOT) -> dict[str, object]:
    checks: list[PreflightCheck] = []
    _check_required_files(repo_root, checks)
    _check_formal_launcher(repo_root, checks)
    _check_formal_package_script(repo_root, checks)
    _check_frontend_build(repo_root, checks)
    _check_runtime_assets(repo_root, checks)
    _check_backend_test_entrypoints(repo_root, checks)

    summary = {
        "ready": not any(item.level == "error" for item in checks),
        "error_count": sum(1 for item in checks if item.level == "error"),
        "warning_count": sum(1 for item in checks if item.level == "warning"),
        "checks": [asdict(item) for item in checks],
        "risk_boundary": [
            "This preflight only validates local release readiness.",
            "It does not prove remote server reachability, HTTPS, payment, or 3-day publishing stability.",
        ],
    }
    return summary


def _check_required_files(repo_root: Path, checks: list[PreflightCheck]) -> None:
    required = {
        "formal_package_script": repo_root / "scripts" / "build-formal-client-package.ps1",
        "local_formal_auth_server_script": repo_root / "scripts" / "start-local-formal-auth-server.ps1",
        "formal_launcher_template": repo_root / "scripts" / "package-assets" / "Start-Mengwei-Formal.cmd",
        "open_logs_script": repo_root / "scripts" / "package-assets" / "Open-Logs.cmd",
        "first_use_guide": repo_root / "scripts" / "package-assets" / "FIRST_USE_GUIDE.txt",
        "formal_client_readme": repo_root / "scripts" / "package-assets" / "FORMAL_CLIENT_START_HERE.txt",
        "auth_server_runbook": repo_root / "docs" / "FORMAL_AUTH_SERVER_RUNBOOK.md",
        "commercial_launch_checklist": repo_root / "docs" / "COMMERCIAL_LAUNCH_CHECKLIST.md",
        "backend_spec": repo_root / "backend" / "matrix-backend.spec",
    }
    for key, path in required.items():
        if path.exists():
            checks.append(PreflightCheck(key, "pass", f"Found {path.relative_to(repo_root).as_posix()}"))
        else:
            checks.append(
                PreflightCheck(
                    key,
                    "error",
                    f"Missing {path.relative_to(repo_root).as_posix()}",
                    "Restore the file before building a formal client package.",
                )
            )


def _check_formal_launcher(repo_root: Path, checks: list[PreflightCheck]) -> None:
    launcher_path = repo_root / "scripts" / "package-assets" / "Start-Mengwei-Formal.cmd"
    if not launcher_path.exists():
        return
    text = launcher_path.read_text(encoding="utf-8", errors="ignore")
    expectations = {
        "remote_license_mode": 'set "LICENSE_AUTH_MODE=remote"',
        "license_server_placeholder": "__LICENSE_SERVER_BASE_URL__",
        "admin_disabled": 'set "ADMIN_WEB_ENABLED=false"',
        "health_wait": "/api/v1/health",
        "formal_env_label": "正式环境",
        "friendly_startup_text": "正在启动梦未同城增长系统正式版",
        "friendly_port_error": "本地服务端口",
        "logs_entrypoint": "Open-Logs.cmd",
    }
    for key, needle in expectations.items():
        checks.append(
            PreflightCheck(
                key,
                "pass" if needle in text else "error",
                f"Formal launcher {'contains' if needle in text else 'misses'} {needle}",
                "Fix scripts/package-assets/Start-Mengwei-Formal.cmd." if needle not in text else "",
            )
        )

    mojibake_markers = ("姝", "杞", "涓", "鐜", "鍚", "鏃", "绯")
    has_mojibake = any(marker in text for marker in mojibake_markers)
    checks.append(
        PreflightCheck(
            "formal_launcher_chinese_encoding",
            "error" if has_mojibake else "pass",
            "Formal launcher Chinese text is readable." if not has_mojibake else "Formal launcher contains mojibake.",
            "Rewrite scripts/package-assets/Start-Mengwei-Formal.cmd as UTF-8 readable Chinese text."
            if has_mojibake
            else "",
        )
    )


def _check_formal_package_script(repo_root: Path, checks: list[PreflightCheck]) -> None:
    script_path = repo_root / "scripts" / "build-formal-client-package.ps1"
    if not script_path.exists():
        return
    text = script_path.read_text(encoding="utf-8", errors="ignore")
    expectations = {
        "formal_launcher_crlf_write": r'-replace "`r?`n", "`r`n"',
        "formal_launcher_no_bom_write": "New-Object System.Text.UTF8Encoding($false)",
        "formal_frontend_8020_build": "VITE_BACKEND_ORIGIN = \"http://127.0.0.1:8020\"",
        "skip_build_prefers_formal_backend": "$formalBackendExe",
    }
    for key, needle in expectations.items():
        checks.append(
            PreflightCheck(
                key,
                "pass" if needle in text else "error",
                f"Formal package script {'contains' if needle in text else 'misses'} {needle}",
                "Fix scripts/build-formal-client-package.ps1." if needle not in text else "",
            )
        )


def _check_frontend_build(repo_root: Path, checks: list[PreflightCheck]) -> None:
    dist_index = repo_root / "frontend" / "dist" / "index.html"
    if dist_index.exists():
        checks.append(PreflightCheck("frontend_dist", "pass", "frontend/dist exists."))
    else:
        checks.append(
            PreflightCheck(
                "frontend_dist",
                "warning",
                "frontend/dist is missing.",
                "Run: npm --prefix frontend run build",
            )
        )


def _check_runtime_assets(repo_root: Path, checks: list[PreflightCheck]) -> None:
    backend_exe = repo_root / "backend" / "dist" / "matrix-backend.exe"
    desktop_exe = repo_root / "src-tauri" / "target" / "release" / "mengwei-local-workbench.exe"
    checks.append(
        PreflightCheck(
            "backend_exe",
            "pass" if backend_exe.exists() else "warning",
            "Backend executable exists." if backend_exe.exists() else "Backend executable has not been built.",
            "Run scripts/build-formal-client-package.ps1 after local tests pass." if not backend_exe.exists() else "",
        )
    )
    checks.append(
        PreflightCheck(
            "desktop_exe",
            "pass" if desktop_exe.exists() else "warning",
            "Desktop executable exists." if desktop_exe.exists() else "Desktop shell executable has not been built.",
            "Run: npm --prefix frontend exec tauri build -- --no-bundle" if not desktop_exe.exists() else "",
        )
    )


def _check_backend_test_entrypoints(repo_root: Path, checks: list[PreflightCheck]) -> None:
    tests = [
        repo_root / "backend" / "tests" / "test_content_quality_gate.py",
        repo_root / "backend" / "tests" / "test_auth_server_role.py",
        repo_root / "backend" / "tests" / "test_public_license_server_api.py",
        repo_root / "backend" / "tests" / "test_system_control.py",
    ]
    missing = [path.relative_to(repo_root).as_posix() for path in tests if not path.exists()]
    if missing:
        checks.append(
            PreflightCheck(
                "backend_quality_gates",
                "error",
                "Missing backend gate tests: " + ", ".join(missing),
                "Restore missing tests before commercial packaging.",
            )
        )
    else:
        checks.append(PreflightCheck("backend_quality_gates", "pass", "Backend gate tests are present."))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Commercial local release preflight")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures.")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    summary = run_preflight()
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print("Commercial preflight")
        for item in summary["checks"]:
            fix = f" Fix: {item['fix']}" if item.get("fix") else ""
            print(f"[{item['level']}] {item['key']}: {item['message']}{fix}")
        print(f"ready={summary['ready']} errors={summary['error_count']} warnings={summary['warning_count']}")
    if summary["error_count"]:
        return 1
    if args.strict and summary["warning_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

