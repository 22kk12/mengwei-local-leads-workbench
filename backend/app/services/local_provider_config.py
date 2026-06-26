from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.core.config import APP_RUNTIME_DIR, get_settings


CONFIG_PATH = APP_RUNTIME_DIR / "local_provider_config.json"


@dataclass(slots=True)
class MapProviderConfig:
    provider: str = "amap"
    amap_api_key: str = ""
    amap_proxy_key: str = ""
    amap_proxy_base_url: str = ""
    amap_js_key: str = ""


def load_map_provider_config() -> MapProviderConfig:
    settings = get_settings()
    data = _read_config()
    maps = data.get("maps") if isinstance(data.get("maps"), dict) else {}
    amap = maps.get("amap") if isinstance(maps.get("amap"), dict) else {}
    return MapProviderConfig(
        provider=str(maps.get("provider") or "amap").strip() or "amap",
        amap_api_key=str(amap.get("api_key") or settings.amap_api_key or "").strip(),
        amap_proxy_key=str(amap.get("proxy_key") or settings.amap_proxy_key or "").strip(),
        amap_proxy_base_url=str(amap.get("proxy_base_url") or settings.amap_proxy_base_url or "").strip(),
        amap_js_key=str(amap.get("js_key") or "").strip(),
    )


def save_map_provider_config(config: MapProviderConfig) -> MapProviderConfig:
    data = _read_config()
    data["maps"] = {
        "provider": "amap",
        "amap": {
            "api_key": config.amap_api_key.strip(),
            "proxy_key": config.amap_proxy_key.strip(),
            "proxy_base_url": config.amap_proxy_base_url.strip(),
            "js_key": config.amap_js_key.strip(),
        },
    }
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return load_map_provider_config()


def map_provider_config_status() -> dict[str, Any]:
    config = load_map_provider_config()
    backend_configured = bool(config.amap_api_key or (config.amap_proxy_key and config.amap_proxy_base_url))
    frontend_configured = bool(config.amap_js_key)
    return {
        "provider": config.provider,
        "backend_configured": backend_configured,
        "frontend_configured": frontend_configured,
        "api_key_masked": _mask_secret(config.amap_api_key),
        "proxy_key_masked": _mask_secret(config.amap_proxy_key),
        "proxy_base_url": config.amap_proxy_base_url,
        "js_key_masked": _mask_secret(config.amap_js_key),
        "config_path": str(CONFIG_PATH),
    }


def _read_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _mask_secret(value: str) -> str:
    secret = str(value or "").strip()
    if not secret:
        return ""
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}****{secret[-4:]}"
