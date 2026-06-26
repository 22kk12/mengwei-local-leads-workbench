from __future__ import annotations

from pydantic import BaseModel, Field


class RuntimeFeatureFlags(BaseModel):
    xhs_auto_submit_enabled: bool = True
    wechat_channels_auto_submit_enabled: bool = False
    geo_auto_submit_enabled: bool = False


class RuntimePOIPolicy(BaseModel):
    default_scan_rounds: int = Field(default=9, ge=1, le=25)
    max_scan_rounds: int = Field(default=25, ge=1, le=25)
    min_spacing_meters: int = Field(default=1000, ge=100, le=10000)
    deployable_only_default: bool = True


class RuntimeVideoPolicy(BaseModel):
    subtitle_style: str = Field(default="clean", max_length=32)
    music_selection_mode: str = Field(default="random", max_length=32)
    music_volume: float = Field(default=0.18, ge=0, le=1)
    original_audio_volume: float = Field(default=1.0, ge=0, le=1)
    voice_mode: str = Field(default="original", max_length=32)
    editing_execution: str = Field(default="local_client", max_length=32)


class RuntimeProviderProxyPolicy(BaseModel):
    amap_provider_mode: str = Field(default="server_proxy", max_length=32)
    amap_js_key: str = Field(default="", max_length=128)
    llm_provider_mode: str = Field(default="server_proxy", max_length=32)
    client_secrets_allowed: bool = False


class RuntimePlatformPolicy(BaseModel):
    platform: str
    enabled: bool = True
    auto_submit_enabled: bool = False
    requires_login: bool = True
    stop_on_risk_control: bool = True


class RuntimePolicyResponse(BaseModel):
    config_version: str
    environment: str
    feature_flags: RuntimeFeatureFlags = Field(default_factory=RuntimeFeatureFlags)
    poi_policy: RuntimePOIPolicy = Field(default_factory=RuntimePOIPolicy)
    video_policy: RuntimeVideoPolicy = Field(default_factory=RuntimeVideoPolicy)
    provider_proxy_policy: RuntimeProviderProxyPolicy = Field(default_factory=RuntimeProviderProxyPolicy)
    platform_policies: list[RuntimePlatformPolicy] = Field(default_factory=list)
