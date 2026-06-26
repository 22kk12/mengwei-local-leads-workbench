from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PlatformCapability:
    key: str
    label: str
    supports_publish: bool = False
    commercial_ready: bool = False
    experimental: bool = False
    geo_signal_only: bool = False
    auto_publish_supported: bool = False
    manual_publish_recommended: bool = False
    publish_mode: str = "unsupported"
    commercial_note: str = ""
    supports_login_hijack: bool = False
    supports_launch_environment: bool = False
    supports_warmup: bool = False
    supports_lead_monitoring: bool = False


_PLATFORM_ALIASES = {
    "wechat_channels": "wechat_channels_web",
}

_ACCOUNT_PLATFORMS: dict[str, PlatformCapability] = {
    "douyin": PlatformCapability(
        key="douyin",
        label="\u6296\u97f3",
        supports_publish=True,
        commercial_ready=True,
        experimental=False,
        geo_signal_only=False,
        auto_publish_supported=True,
        manual_publish_recommended=False,
        publish_mode="auto",
        commercial_note="\u652f\u6301\u672c\u5730\u5546\u4e1a\u8bd5\u8fd0\u884c",
        supports_login_hijack=True,
        supports_launch_environment=True,
        supports_warmup=True,
        supports_lead_monitoring=True,
    ),
    "wechat_channels_web": PlatformCapability(
        key="wechat_channels_web",
        label="\u89c6\u9891\u53f7\u7f51\u9875\u7248",
        supports_publish=True,
        commercial_ready=True,
        experimental=False,
        geo_signal_only=False,
        auto_publish_supported=True,
        manual_publish_recommended=True,
        publish_mode="auto_attempt_manual_fallback",
        commercial_note="\u652f\u6301\u81ea\u52a8\u5c1d\u8bd5\u53d1\u5e03\uff0c\u5931\u8d25\u540e\u624b\u52a8\u786e\u8ba4",
        supports_login_hijack=True,
        supports_launch_environment=True,
        supports_warmup=False,
        supports_lead_monitoring=False,
    ),
    "xiaohongshu": PlatformCapability(
        key="xiaohongshu",
        label="\u5c0f\u7ea2\u4e66",
        supports_publish=True,
        commercial_ready=True,
        experimental=False,
        geo_signal_only=False,
        auto_publish_supported=True,
        manual_publish_recommended=True,
        publish_mode="auto_attempt_manual_fallback",
        commercial_note="\u4ea4\u4ed8\u7248\u652f\u6301\u81ea\u52a8\u5c1d\u8bd5\u53d1\u5e03\uff0c\u9700\u8981\u4eba\u5de5\u5904\u7406\u767b\u5f55\u3001\u9a8c\u8bc1\u7801\u548c\u5e73\u53f0\u98ce\u63a7",
        supports_login_hijack=True,
        supports_launch_environment=True,
        supports_warmup=False,
        supports_lead_monitoring=False,
    ),
}

_LEGACY_PLATFORM_LABELS = {
    "xiaohongshu": "\u5c0f\u7ea2\u4e66",
}


def normalize_platform(platform: str | None) -> str:
    normalized = str(platform or "").strip().lower()
    return _PLATFORM_ALIASES.get(normalized, normalized)


def get_platform_capability(platform: str | None) -> PlatformCapability | None:
    return _ACCOUNT_PLATFORMS.get(normalize_platform(platform))


def list_supported_account_platforms() -> tuple[PlatformCapability, ...]:
    return tuple(_ACCOUNT_PLATFORMS.values())


def list_supported_platform_keys() -> tuple[str, ...]:
    return tuple(item.key for item in _ACCOUNT_PLATFORMS.values())


def is_supported_account_platform(platform: str | None) -> bool:
    return get_platform_capability(platform) is not None


def platform_supports(platform: str | None, capability: str) -> bool:
    platform_capability = get_platform_capability(platform)
    if platform_capability is None:
        return False
    if capability == "commercial_publish":
        return platform_capability.supports_publish and platform_capability.commercial_ready

    capability_flag = f"supports_{capability}"
    if not hasattr(platform_capability, capability_flag):
        raise ValueError(f"Unknown platform capability: {capability}")
    return bool(getattr(platform_capability, capability_flag))


def platform_is_commercial_ready(platform: str | None) -> bool:
    platform_capability = get_platform_capability(platform)
    return bool(platform_capability and platform_capability.commercial_ready)


def get_platform_label(platform: str | None) -> str:
    normalized = normalize_platform(platform)
    platform_capability = get_platform_capability(normalized)
    if platform_capability is not None:
        return platform_capability.label
    if normalized in _LEGACY_PLATFORM_LABELS:
        return _LEGACY_PLATFORM_LABELS[normalized]
    return normalized or "unknown"
