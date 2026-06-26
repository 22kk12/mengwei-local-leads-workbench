from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "http://127.0.0.1:8000/api"


class SnapshotError(RuntimeError):
    pass


def _fetch_json(base_url: str, path: str, params: dict[str, object] | None = None) -> object:
    query = f"?{urlencode(params)}" if params else ""
    request = Request(f"{base_url}{path}{query}", headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise SnapshotError(f"{path} returned HTTP {exc.code}: {detail}") from exc
    except URLError as exc:
        raise SnapshotError(f"Failed to reach {path}: {exc.reason}") from exc


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Capture launch-day runtime snapshot")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help="Backend API base URL")
    parser.add_argument(
        "--output-dir",
        default="run-logs/launch-snapshots",
        help="Directory used to store JSON snapshots",
    )
    return parser.parse_args()


def _build_snapshot(base_url: str) -> dict[str, object]:
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "base_url": base_url,
        "health": _fetch_json(base_url, "/v1/health"),
        "runtime_status": _fetch_json(base_url, "/v1/system/status"),
        "platform_capabilities": _fetch_json(base_url, "/v1/system/platform-capabilities"),
        "dispatch_rules": _fetch_json(base_url, "/v1/system/dispatch-rules"),
        "social_accounts": _fetch_json(base_url, "/v1/social-accounts", {"limit": 500}),
        "local_tasks": _fetch_json(base_url, "/v1/local-tasks", {"limit": 200}),
    }


def main() -> int:
    args = _parse_args()
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    try:
        payload = _build_snapshot(args.base_url)
    except SnapshotError as exc:
        print(f"[FAIL] {exc}")
        return 1

    filename = f"launch-snapshot-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    output_path = output_dir / filename
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] snapshot written to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
