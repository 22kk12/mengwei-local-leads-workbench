from __future__ import annotations

import os

from app.core.config import Settings
from app.schemas.runtime_policy import (
    RuntimeFeatureFlags,
    RuntimePlatformPolicy,
    RuntimePOIPolicy,
    RuntimePolicyResponse,
    RuntimeProviderProxyPolicy,
    RuntimeVideoPolicy,
)
from app.services.local_provider_config import load_map_provider_config


def _env_bool(name: str, default: bool) -> bool:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        parsed = int(raw_value)
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _env_float(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        parsed = float(raw_value)
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _env_text(name: str, default: str) -> str:
    return (os.getenv(name, "") or "").strip().strip('"').strip("'") or default


def build_runtime_policy(settings: Settings) -> RuntimePolicyResponse:
    local_map_config = load_map_provider_config()
    feature_flags = RuntimeFeatureFlags(
        xhs_auto_submit_enabled=_env_bool("RUNTIME_XHS_AUTO_SUBMIT_ENABLED", True),
        wechat_channels_auto_submit_enabled=_env_bool("RUNTIME_WECHAT_CHANNELS_AUTO_SUBMIT_ENABLED", False),
        geo_auto_submit_enabled=_env_bool("RUNTIME_GEO_AUTO_SUBMIT_ENABLED", False),
    )
    poi_policy = RuntimePOIPolicy(
        default_scan_rounds=_env_int("RUNTIME_POI_DEFAULT_SCAN_ROUNDS", 9, minimum=1, maximum=25),
        max_scan_rounds=_env_int("RUNTIME_POI_MAX_SCAN_ROUNDS", 25, minimum=1, maximum=25),
        min_spacing_meters=_env_int("RUNTIME_POI_MIN_SPACING_METERS", 1000, minimum=100, maximum=10000),
        deployable_only_default=_env_bool("RUNTIME_POI_DEPLOYABLE_ONLY_DEFAULT", True),
    )
    video_policy = RuntimeVideoPolicy(
        subtitle_style=_env_text("RUNTIME_VIDEO_SUBTITLE_STYLE", "clean"),
        music_selection_mode=_env_text("RUNTIME_VIDEO_MUSIC_SELECTION_MODE", "random"),
        music_volume=_env_float("RUNTIME_VIDEO_MUSIC_VOLUME", 0.18, minimum=0, maximum=1),
        original_audio_volume=_env_float("RUNTIME_VIDEO_ORIGINAL_AUDIO_VOLUME", 1.0, minimum=0, maximum=1),
        voice_mode=_env_text("RUNTIME_VIDEO_VOICE_MODE", "original"),
        editing_execution="local_client",
    )
    provider_policy = RuntimeProviderProxyPolicy(
        amap_provider_mode=_env_text("RUNTIME_AMAP_PROVIDER_MODE", "local_client" if local_map_config.amap_api_key else "server_proxy"),
        amap_js_key=local_map_config.amap_js_key or _env_text("RUNTIME_AMAP_JS_KEY", ""),
        llm_provider_mode=_env_text("RUNTIME_LLM_PROVIDER_MODE", "server_proxy"),
        client_secrets_allowed=_env_bool("RUNTIME_CLIENT_SECRETS_ALLOWED", bool(local_map_config.amap_api_key or local_map_config.amap_js_key)),
    )
    return RuntimePolicyResponse(
        config_version=_env_text("RUNTIME_POLICY_VERSION", "local-default-v1"),
        environment=settings.runtime_env_key,
        feature_flags=feature_flags,
        poi_policy=poi_policy,
        video_policy=video_policy,
        provider_proxy_policy=provider_policy,
        platform_policies=[
            RuntimePlatformPolicy(
                platform="douyin",
                auto_submit_enabled=True,
            ),
            RuntimePlatformPolicy(
                platform="xiaohongshu",
                auto_submit_enabled=feature_flags.xhs_auto_submit_enabled,
            ),
            RuntimePlatformPolicy(
                platform="wechat_channels_web",
                auto_submit_enabled=feature_flags.wechat_channels_auto_submit_enabled,
            ),
            RuntimePlatformPolicy(
                platform="zhihu",
                auto_submit_enabled=feature_flags.geo_auto_submit_enabled,
            ),
            RuntimePlatformPolicy(
                platform="toutiao",
                auto_submit_enabled=feature_flags.geo_auto_submit_enabled,
            ),
            RuntimePlatformPolicy(
                platform="baijiahao",
                auto_submit_enabled=feature_flags.geo_auto_submit_enabled,
            ),
        ],
    )
