from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "http://127.0.0.1:8000/api"
CONNECTED_ACCOUNT_STATUSES = {"connected", "active"}
DEFAULT_PLATFORMS = ("wechat_channels_web", "xiaohongshu")
DEFAULT_KEYWORD = "本地城市同城探店"
REQUEST_TIMEOUT_SECONDS = 60


@dataclass(slots=True)
class Finding:
    level: str
    message: str
    suggestion: str = ""


class AcceptanceError(RuntimeError):
    def __init__(self, message: str, suggestion: str = "") -> None:
        super().__init__(message)
        self.suggestion = suggestion


def _api_path(base_url: str, path: str) -> str:
    normalized_path = "/" + str(path or "").lstrip("/")
    normalized_base = str(base_url or "").rstrip("/")
    if normalized_base.endswith("/api/v1") and normalized_path.startswith("/v1/"):
        return normalized_path.removeprefix("/v1")
    return normalized_path


def _request_json(
    base_url: str,
    path: str,
    *,
    method: str = "GET",
    params: dict[str, object] | None = None,
    body: dict[str, object] | None = None,
) -> object:
    query = f"?{urlencode(params)}" if params else ""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        f"{base_url}{_api_path(base_url, path)}{query}",
        data=data,
        method=method,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:  # pragma: no cover - live environment guard
        detail = exc.read().decode("utf-8", errors="ignore")
        raise AcceptanceError(
            f"{path} returned HTTP {exc.code}: {detail}",
            "Start the backend sidecar and confirm the base URL points to the formal /api/v1 routes.",
        ) from exc
    except URLError as exc:  # pragma: no cover - live environment guard
        raise AcceptanceError(
            f"Cannot connect to {path}: {exc.reason}",
            "Start backend: cd backend && .\\.venv\\Scripts\\python -m uvicorn app.main:app --reload",
        ) from exc
    except TimeoutError as exc:  # pragma: no cover - live environment guard
        raise AcceptanceError(
            f"{path} timed out after {REQUEST_TIMEOUT_SECONDS}s",
            "Check LLM latency, backend logs, or retry with local fallback available.",
        ) from exc


def _parse_platforms(raw_value: str | None) -> tuple[str, ...]:
    if not raw_value:
        return DEFAULT_PLATFORMS
    platforms = tuple(item.strip() for item in raw_value.split(",") if item.strip())
    return platforms or DEFAULT_PLATFORMS


def _check_health(base_url: str, findings: list[Finding]) -> None:
    payload = _request_json(base_url, "/v1/health")
    status = str(payload.get("status") if isinstance(payload, dict) else "").lower()
    if status not in {"ok", "healthy"}:
        raise AcceptanceError("Backend health check did not return ok/healthy", "Check /api/v1/health.")
    findings.append(Finding("pass", "Backend health route is reachable: /api/v1/health"))


def _check_platform_capabilities(base_url: str, platforms: tuple[str, ...], findings: list[Finding]) -> None:
    payload = _request_json(base_url, "/v1/system/platform-capabilities")
    if not isinstance(payload, list):
        raise AcceptanceError("Platform capability endpoint did not return a list", "Check /api/v1/system/platform-capabilities.")
    by_key = {str(item.get("key")): item for item in payload if isinstance(item, dict)}

    for platform in platforms:
        capability = by_key.get(platform)
        if capability is None:
            raise AcceptanceError(f"Missing platform capability: {platform}", "Update app.platform_capabilities.")
        if capability.get("supports_publish") is not True or capability.get("commercial_ready") is not True:
            raise AcceptanceError(
                f"{platform} is not marked as publishable commercial delivery",
                "supports_publish and commercial_ready must both be true for delivery acceptance.",
            )
        if capability.get("experimental") is True:
            raise AcceptanceError(
                f"{platform} is still marked experimental",
                "Delivery platforms must not be marked experimental in formal acceptance.",
            )
    findings.append(Finding("pass", "SEO delivery platform capabilities are ready: " + ", ".join(platforms)))


def _collect_connected_accounts(base_url: str, platforms: tuple[str, ...]) -> dict[str, list[dict[str, object]]]:
    payload = _request_json(base_url, "/v1/social-accounts", params={"limit": 500})
    if not isinstance(payload, list):
        raise AcceptanceError("Social account endpoint did not return a list", "Check /api/v1/social-accounts.")

    accounts: dict[str, list[dict[str, object]]] = {platform: [] for platform in platforms}
    for item in payload:
        if not isinstance(item, dict):
            continue
        platform = str(item.get("platform") or "").strip()
        auth_status = str(item.get("auth_status") or "").strip()
        if platform in accounts and auth_status in CONNECTED_ACCOUNT_STATUSES:
            accounts[platform].append(item)
    return accounts


def _check_connected_accounts(base_url: str, platforms: tuple[str, ...], findings: list[Finding]) -> dict[str, dict[str, object]]:
    accounts = _collect_connected_accounts(base_url, platforms)
    missing = [platform for platform, items in accounts.items() if not items]
    if missing:
        raise AcceptanceError(
            "Missing connected delivery accounts: " + ", ".join(missing),
            "Use account login takeover to finish QR login, then run account health refresh before acceptance.",
        )

    selected = {platform: items[0] for platform, items in accounts.items()}
    counts = ", ".join(f"{platform}={len(items)}" for platform, items in accounts.items())
    findings.append(Finding("pass", "Connected delivery accounts are ready: " + counts))
    return selected


def _check_preview_contract(
    base_url: str,
    *,
    accounts: dict[str, dict[str, object]],
    platforms: tuple[str, ...],
    video_path: Path,
    city: str,
    zone_tag: str,
    poi_name: str,
    post_text: str | None = None,
    seo_tags: list[str] | None = None,
    auto_click_channels: bool,
    findings: list[Finding],
) -> list[dict[str, object]]:
    resolved_video_path = video_path.expanduser().resolve()
    if not resolved_video_path.exists():
        raise AcceptanceError(f"Video file does not exist: {resolved_video_path}", "Pass --video-path to an existing local MP4.")

    task_items: list[dict[str, object]] = []
    copy_text = (post_text or f"{city}{zone_tag}同城探店交付验收，评论区留词领取到店清单。").strip()
    tag_text = _build_tag_text(seo_tags) or f"#{city}同城 #{zone_tag}"
    for platform in platforms:
        account = accounts[platform]
        account_id = account.get("id")
        if account_id is None:
            raise AcceptanceError(f"Connected {platform} account has no id", "Check /api/v1/social-accounts response.")
        edit_settings = {"auto_click_publish": bool(auto_click_channels)} if platform == "wechat_channels_web" else {}
        task_items.append(
            {
                "account_id": account_id,
                "target_platform": platform,
                "original_video_path": str(resolved_video_path),
                "obfuscated_video_path": str(resolved_video_path),
                "fission_text": copy_text,
                "local_tags": tag_text,
                "target_poi_name": poi_name,
                "target_poi_payload": {"name": poi_name, "poi_source": "acceptance"},
                "city": city,
                "zone_tag": zone_tag,
                "edit_settings": edit_settings,
            }
        )

    payload = _request_json(
        base_url,
        "/v1/tasks/preview_batch",
        method="POST",
        body={
            "content_quality_mode": "off",
            "city": city,
            "zone_tag": zone_tag,
            "target_poi_name": poi_name,
            "task_items": task_items,
        },
    )
    if not isinstance(payload, dict):
        raise AcceptanceError("Task preview endpoint did not return an object", "Check /api/v1/tasks/preview_batch.")
    if int(payload.get("planned_count") or 0) != len(platforms):
        raise AcceptanceError(
            f"Task preview planned_count mismatch: expected {len(platforms)}, got {payload.get('planned_count')}",
            "Check target platform duplication and account-bound task item routing.",
        )
    if payload.get("ready") is not True:
        raise AcceptanceError(
            "Task preview is not ready: " + "; ".join(str(item) for item in payload.get("missing") or []),
            "Fix missing account, video, POI, or content-quality inputs before real publishing.",
        )
    findings.append(Finding("pass", "Task preview can build one delivery task per platform without creating tasks"))
    return task_items


def _check_fission_assist_contract(
    base_url: str,
    *,
    keyword: str,
    findings: list[Finding],
) -> dict[str, list[str]]:
    payload = _request_json(base_url, "/v1/fission/assist", method="POST", body={"keyword": keyword})
    if not isinstance(payload, dict):
        raise AcceptanceError("Fission assist endpoint did not return an object", "Check /api/v1/fission/assist.")

    matrix: dict[str, list[str]] = {}
    for key in ("scene", "subject", "suffix", "advantage", "call_to_action"):
        values = payload.get(key)
        if not isinstance(values, list) or not any(str(item).strip() for item in values):
            raise AcceptanceError(f"Fission assist missing matrix field: {key}", "Fix SEO matrix generation fallback or LLM response parsing.")
        matrix[key] = [str(item).strip() for item in values if str(item).strip()]
    findings.append(Finding("pass", "SEO matrix keyword expansion is ready"))
    return matrix


def _check_director_script_contract(
    base_url: str,
    *,
    keyword: str,
    matrix: dict[str, list[str]],
    accounts: dict[str, dict[str, object]],
    city: str,
    zone_tag: str,
    findings: list[Finding],
) -> dict[str, object]:
    account_ids = [int(account["id"]) for account in accounts.values() if account.get("id") is not None]
    payload = _request_json(
        base_url,
        "/v1/fission/director-script",
        method="POST",
        body={
            "keyword": keyword,
            "city": city,
            "zone_tag": zone_tag,
            "account_ids": account_ids,
            "target_platform": "short_video_matrix",
            "video_duration_hint": 15,
            **matrix,
        },
    )
    if not isinstance(payload, dict):
        raise AcceptanceError("Director script endpoint did not return an object", "Check /api/v1/fission/director-script.")

    variants = payload.get("script_variants")
    if not isinstance(variants, list) or not variants:
        raise AcceptanceError("Director script returned no script_variants", "Fix director-script generation or local fallback.")
    first = variants[0]
    if not isinstance(first, dict):
        raise AcceptanceError("Director script variant format is invalid", "Each script variant must be an object.")
    if not str(first.get("post_text") or "").strip():
        raise AcceptanceError("Director script variant has empty post_text", "SEO publishing requires non-empty post text.")
    if not isinstance(first.get("seo_tags"), list) or not first.get("seo_tags"):
        raise AcceptanceError("Director script variant has no seo_tags", "SEO publishing requires platform tags.")
    if not isinstance(first.get("timeline_script"), list) or not first.get("timeline_script"):
        raise AcceptanceError("Director script variant has no timeline_script", "Video rendering needs a timeline plan.")
    findings.append(Finding("pass", "SEO director script is ready"))
    return first


def _check_video_obfuscation_contract(
    base_url: str,
    *,
    source_video_path: Path,
    script_variant: dict[str, object],
    findings: list[Finding],
) -> Path:
    resolved_source = source_video_path.expanduser().resolve()
    if not resolved_source.exists():
        raise AcceptanceError(f"Source video file does not exist: {resolved_source}", "Pass --source-video-path to an existing local MP4.")

    payload = _request_json(
        base_url,
        "/v1/video/obfuscate",
        method="POST",
        body={
            "video_paths": [str(resolved_source)],
            "total_variants": 1,
            "burn_subtitles": True,
            "subtitle_text": str(script_variant.get("subtitle_text") or ""),
            "auto_edit_enabled": True,
            "normalize_portrait": True,
            "timeline_script": script_variant.get("timeline_script") or [],
        },
    )
    if not isinstance(payload, dict):
        raise AcceptanceError("Video obfuscation endpoint did not return an object", "Check /api/v1/video/obfuscate.")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise AcceptanceError("Video obfuscation returned no output items", "Check FFmpeg and video output directory.")
    output_path = Path(str(items[0].get("output_path") if isinstance(items[0], dict) else ""))
    if not output_path.exists():
        raise AcceptanceError(f"Obfuscated video output does not exist: {output_path}", "Check video renderer output path.")
    findings.append(Finding("pass", f"SEO video processing is ready: {output_path}"))
    return output_path


def _create_delivery_tasks(
    base_url: str,
    *,
    task_items: list[dict[str, object]],
    city: str,
    zone_tag: str,
    poi_name: str,
    findings: list[Finding],
) -> list[int]:
    payload = _request_json(
        base_url,
        "/v1/tasks/create_batch",
        method="POST",
        body={
            "content_quality_mode": "off",
            "city": city,
            "zone_tag": zone_tag,
            "target_poi_name": poi_name,
            "task_items": task_items,
        },
    )
    if not isinstance(payload, dict):
        raise AcceptanceError("Task create endpoint did not return an object", "Check /api/v1/tasks/create_batch.")
    if int(payload.get("created_count") or 0) != len(task_items):
        raise AcceptanceError(
            f"Task create count mismatch: expected {len(task_items)}, got {payload.get('created_count')}",
            "Check task creation response and platform/account routing.",
        )
    task_ids = [int(item) for item in payload.get("task_ids") or []]
    if len(task_ids) != len(task_items):
        raise AcceptanceError(
            f"Task create ids mismatch: expected {len(task_items)}, got {len(task_ids)}",
            "Check create_batch task_ids response.",
        )
    findings.append(Finding("pass", "SEO matrix created pending delivery tasks: " + ", ".join(str(item) for item in task_ids)))
    return task_ids


def _check_created_tasks_publish_ready(base_url: str, *, task_ids: list[int], findings: list[Finding]) -> None:
    not_ready: list[str] = []
    warnings: list[str] = []
    for task_id in task_ids:
        payload = _request_json(base_url, f"/v1/local-tasks/{task_id}/publish-check")
        if not isinstance(payload, dict):
            raise AcceptanceError(f"Publish check for task {task_id} did not return an object", "Check /api/v1/local-tasks/{id}/publish-check.")
        if payload.get("ready") is not True:
            codes = [
                str(item.get("code") or "")
                for item in payload.get("errors") or []
                if isinstance(item, dict) and item.get("code")
            ]
            not_ready.append(f"#{task_id}: {', '.join(codes) or 'unknown'}")
        warning_codes = [
            str(item.get("code") or "")
            for item in payload.get("warnings") or []
            if isinstance(item, dict) and item.get("code")
        ]
        if warning_codes:
            warnings.append(f"#{task_id}: {', '.join(warning_codes)}")

    if not_ready:
        raise AcceptanceError(
            "Created tasks are not publish-ready: " + "; ".join(not_ready),
            "Open task queue, repair publish inputs, or rerun with connected accounts and rendered video output.",
        )
    if warnings:
        findings.append(Finding("warn", "Publish checks have warnings: " + "; ".join(warnings), "Review copy/video preview before starting scheduler."))
    findings.append(Finding("pass", "Created SEO delivery tasks passed publish-check"))


def _start_scheduler(base_url: str, findings: list[Finding]) -> None:
    payload = _request_json(
        base_url,
        "/v1/system/scheduler/toggle",
        method="POST",
        body={"active": True},
    )
    if not isinstance(payload, dict):
        raise AcceptanceError("Scheduler toggle endpoint did not return an object", "Check /api/v1/system/scheduler/toggle.")
    if payload.get("active") is not True:
        raise AcceptanceError(
            "Scheduler did not become active",
            "Check runtime logs and service_runtime controller.",
        )
    findings.append(Finding("pass", f"Scheduler started: task_running={bool(payload.get('task_running'))}"))


def _build_tag_text(tags: list[str] | None) -> str:
    cleaned = [str(tag).strip().lstrip("#") for tag in tags or [] if str(tag).strip()]
    return " ".join(f"#{tag}" for tag in cleaned)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SEO short-video delivery acceptance check for XHS and Channels.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Backend API base URL, for example http://127.0.0.1:8000/api")
    parser.add_argument("--platforms", default=",".join(DEFAULT_PLATFORMS), help="Comma-separated platform keys.")
    parser.add_argument("--skip-real-account", action="store_true", help="Skip connected account checks. Not valid for formal acceptance.")
    parser.add_argument("--video-path", default="", help="Existing local MP4 path used for task preview contract check.")
    parser.add_argument("--source-video-path", default="", help="Existing raw MP4 path used to run SEO video processing first.")
    parser.add_argument("--keyword", default=DEFAULT_KEYWORD, help="SEO seed keyword for matrix generation.")
    parser.add_argument("--city", default="本地城市")
    parser.add_argument("--zone-tag", default="云龙区")
    parser.add_argument("--poi-name", default="万达广场")
    parser.add_argument("--auto-click-channels", action="store_true", help="Include auto_click_publish=true for Channels preview payload.")
    parser.add_argument("--create-tasks", action="store_true", help="Create pending tasks after preview. This does not publish.")
    parser.add_argument("--start-scheduler", action="store_true", help="Start scheduler after created tasks pass publish-check.")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures.")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    platforms = _parse_platforms(args.platforms)
    findings: list[Finding] = []
    try:
        _check_health(args.base_url, findings)
        _check_platform_capabilities(args.base_url, platforms, findings)
        accounts: dict[str, dict[str, object]] = {}
        if args.skip_real_account:
            findings.append(Finding("warn", "Skipped connected real-account check", "Formal delivery acceptance must not skip this."))
        else:
            accounts = _check_connected_accounts(args.base_url, platforms, findings)
        script_variant: dict[str, object] = {}
        if accounts:
            matrix = _check_fission_assist_contract(args.base_url, keyword=args.keyword, findings=findings)
            script_variant = _check_director_script_contract(
                args.base_url,
                keyword=args.keyword,
                matrix=matrix,
                accounts=accounts,
                city=args.city,
                zone_tag=args.zone_tag,
                findings=findings,
            )
        effective_video_path = args.video_path
        if args.source_video_path and script_variant:
            effective_video_path = str(
                _check_video_obfuscation_contract(
                    args.base_url,
                    source_video_path=Path(args.source_video_path),
                    script_variant=script_variant,
                    findings=findings,
                )
            )
        if effective_video_path and accounts:
            task_items = _check_preview_contract(
                args.base_url,
                accounts=accounts,
                platforms=platforms,
                video_path=Path(effective_video_path),
                city=args.city,
                zone_tag=args.zone_tag,
                poi_name=args.poi_name,
                post_text=str(script_variant.get("post_text") or "") if script_variant else None,
                seo_tags=script_variant.get("seo_tags") if isinstance(script_variant.get("seo_tags"), list) else None,
                auto_click_channels=args.auto_click_channels,
                findings=findings,
            )
            if args.create_tasks:
                task_ids = _create_delivery_tasks(
                    args.base_url,
                    task_items=task_items,
                    city=args.city,
                    zone_tag=args.zone_tag,
                    poi_name=args.poi_name,
                    findings=findings,
                )
                _check_created_tasks_publish_ready(args.base_url, task_ids=task_ids, findings=findings)
                if args.start_scheduler:
                    _start_scheduler(args.base_url, findings)
            elif args.start_scheduler:
                findings.append(Finding("warn", "Skipped scheduler start because --create-tasks was not set", "Use --create-tasks --start-scheduler together."))
        elif not effective_video_path:
            findings.append(Finding("warn", "Skipped task preview contract check", "Pass --video-path or --source-video-path with an existing MP4 before operator delivery."))
    except AcceptanceError as exc:
        print(f"[FAILED] {exc}")
        if exc.suggestion:
            print(f"[FIX] {exc.suggestion}")
        return 1

    exit_code = 0
    for finding in findings:
        prefix = {"pass": "[PASS]", "warn": "[WARN]", "info": "[INFO]"}.get(finding.level, "[INFO]")
        print(f"{prefix} {finding.message}")
        if finding.suggestion:
            print(f"       Suggestion: {finding.suggestion}")
        if finding.level == "warn" and args.strict:
            exit_code = 1
    print("[DONE] SEO delivery acceptance check " + ("has warnings" if exit_code else "passed"))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())

