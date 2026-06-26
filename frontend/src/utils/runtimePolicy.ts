import { getJson } from "./api";

const CACHE_KEY = "mengwei.runtimePolicy.v1";
const LOCAL_OVERRIDES_KEY = "mengwei.runtimePolicy.localOverrides.v1";

export interface RuntimeFeatureFlags {
  xhs_auto_submit_enabled: boolean;
  wechat_channels_auto_submit_enabled: boolean;
  geo_auto_submit_enabled: boolean;
}

export interface RuntimePOIPolicy {
  default_scan_rounds: number;
  max_scan_rounds: number;
  min_spacing_meters: number;
  deployable_only_default: boolean;
}

export interface RuntimeVideoPolicy {
  subtitle_style: string;
  music_selection_mode: string;
  music_volume: number;
  original_audio_volume: number;
  voice_mode: string;
  editing_execution: "local_client" | string;
}

export interface RuntimeProviderProxyPolicy {
  amap_provider_mode: string;
  amap_js_key: string;
  llm_provider_mode: string;
  client_secrets_allowed: boolean;
}

export interface RuntimePlatformPolicy {
  platform: string;
  enabled: boolean;
  auto_submit_enabled: boolean;
  requires_login: boolean;
  stop_on_risk_control: boolean;
}

export interface RuntimePolicy {
  config_version: string;
  environment: string;
  feature_flags: RuntimeFeatureFlags;
  poi_policy: RuntimePOIPolicy;
  video_policy: RuntimeVideoPolicy;
  provider_proxy_policy: RuntimeProviderProxyPolicy;
  platform_policies: RuntimePlatformPolicy[];
}

export interface RuntimeLocalOverrides {
  poi_policy?: Partial<Pick<RuntimePOIPolicy, "default_scan_rounds">>;
  video_policy?: Partial<
    Pick<
      RuntimeVideoPolicy,
      "subtitle_style" | "music_selection_mode" | "music_volume" | "original_audio_volume" | "voice_mode"
    >
  >;
}

export function getDefaultRuntimePolicy(): RuntimePolicy {
  return {
    config_version: "client-default-v1",
    environment: "local",
    feature_flags: {
      xhs_auto_submit_enabled: true,
      wechat_channels_auto_submit_enabled: false,
      geo_auto_submit_enabled: false,
    },
    poi_policy: {
      default_scan_rounds: 9,
      max_scan_rounds: 25,
      min_spacing_meters: 1000,
      deployable_only_default: true,
    },
    video_policy: {
      subtitle_style: "clean",
      music_selection_mode: "random",
      music_volume: 0.18,
      original_audio_volume: 1,
      voice_mode: "original",
      editing_execution: "local_client",
    },
    provider_proxy_policy: {
      amap_provider_mode: "server_proxy",
      amap_js_key: "",
      llm_provider_mode: "server_proxy",
      client_secrets_allowed: false,
    },
    platform_policies: [],
  };
}

function normalizePolicy(policy: Partial<RuntimePolicy>): RuntimePolicy {
  const fallback = getDefaultRuntimePolicy();
  return {
    ...fallback,
    ...policy,
    feature_flags: { ...fallback.feature_flags, ...(policy.feature_flags || {}) },
    poi_policy: { ...fallback.poi_policy, ...(policy.poi_policy || {}) },
    video_policy: { ...fallback.video_policy, ...(policy.video_policy || {}) },
    provider_proxy_policy: { ...fallback.provider_proxy_policy, ...(policy.provider_proxy_policy || {}) },
    platform_policies: Array.isArray(policy.platform_policies) ? policy.platform_policies : [],
  };
}

export function loadCachedRuntimePolicy(): RuntimePolicy | null {
  if (typeof window === "undefined") return null;
  const rawValue = window.localStorage.getItem(CACHE_KEY);
  if (!rawValue) return null;
  try {
    return normalizePolicy(JSON.parse(rawValue) as Partial<RuntimePolicy>);
  } catch {
    return null;
  }
}

export function saveRuntimePolicy(policy: RuntimePolicy): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(CACHE_KEY, JSON.stringify(policy));
}

export function loadRuntimeLocalOverrides(): RuntimeLocalOverrides {
  if (typeof window === "undefined") return {};
  const rawValue = window.localStorage.getItem(LOCAL_OVERRIDES_KEY);
  if (!rawValue) return {};
  try {
    return JSON.parse(rawValue) as RuntimeLocalOverrides;
  } catch {
    return {};
  }
}

export function saveRuntimeLocalOverrides(overrides: RuntimeLocalOverrides): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(LOCAL_OVERRIDES_KEY, JSON.stringify(overrides));
}

export function updateRuntimeLocalOverrides(patch: RuntimeLocalOverrides): RuntimeLocalOverrides {
  const current = loadRuntimeLocalOverrides();
  const next: RuntimeLocalOverrides = {
    ...current,
    ...patch,
    poi_policy: { ...(current.poi_policy || {}), ...(patch.poi_policy || {}) },
    video_policy: { ...(current.video_policy || {}), ...(patch.video_policy || {}) },
  };
  saveRuntimeLocalOverrides(next);
  return next;
}

function clamp(value: number, minimum: number, maximum: number): number {
  if (!Number.isFinite(value)) return minimum;
  return Math.min(maximum, Math.max(minimum, value));
}

export function applyLocalOverridesToRuntimePolicy(policy: RuntimePolicy, overrides = loadRuntimeLocalOverrides()): RuntimePolicy {
  const poiDefault = overrides.poi_policy?.default_scan_rounds;
  const videoOverrides = overrides.video_policy || {};
  return {
    ...policy,
    poi_policy: {
      ...policy.poi_policy,
      default_scan_rounds:
        typeof poiDefault === "number"
          ? Math.round(clamp(poiDefault, 1, policy.poi_policy.max_scan_rounds))
          : policy.poi_policy.default_scan_rounds,
    },
    video_policy: {
      ...policy.video_policy,
      ...videoOverrides,
      music_volume:
        typeof videoOverrides.music_volume === "number"
          ? clamp(videoOverrides.music_volume, 0, 0.6)
          : policy.video_policy.music_volume,
      original_audio_volume:
        typeof videoOverrides.original_audio_volume === "number"
          ? clamp(videoOverrides.original_audio_volume, 0, 1)
          : policy.video_policy.original_audio_volume,
    },
  };
}

export async function refreshRuntimePolicy(): Promise<RuntimePolicy> {
  try {
    const policy = normalizePolicy(await getJson<RuntimePolicy>("/api/v1/public/runtime-policy", 8000));
    saveRuntimePolicy(policy);
    return applyLocalOverridesToRuntimePolicy(policy);
  } catch {
    return applyLocalOverridesToRuntimePolicy(loadCachedRuntimePolicy() || getDefaultRuntimePolicy());
  }
}

export async function getRuntimePolicy(): Promise<RuntimePolicy> {
  const cached = loadCachedRuntimePolicy();
  return cached ? applyLocalOverridesToRuntimePolicy(cached) : refreshRuntimePolicy();
}
