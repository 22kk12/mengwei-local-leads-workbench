import { invoke } from "@tauri-apps/api/core";

export type AuthMode = "license";
export const CLIENT_APP_VERSION = import.meta.env.VITE_CLIENT_VERSION || "0.1.0";
export type RuntimeVersionType = "测试版" | "预发布版" | "正式版";

export interface RuntimeModeState {
  version_type: RuntimeVersionType;
  environment_type: string;
  environment_label: string;
  auth_mode: string;
  authorization_status: string;
  build_profile: string;
  server_role: string;
  admin_web_enabled: boolean;
  version_label: string;
}

export interface ActiveLicenseContext {
  license_id: number | null;
  masked_code: string;
  customer_name: string;
  role: string;
  has_context: boolean;
}

export interface LicenseActivationPayload {
  license_id: number;
  masked_code: string;
  customer_name: string;
  plan_name?: string | null;
  role: string;
  status: string;
  expires_at?: string | null;
  max_devices: number;
  bound_device_count: number;
  device_fingerprint: string;
  device_name?: string | null;
  activated_at: string;
  message?: string;
}

export interface ClientVersionPolicy {
  platform: string;
  current_version: string;
  minimum_supported_version: string;
  force_upgrade: boolean;
  download_url: string;
  release_notes: string;
}

export interface VersionGateResult {
  blocked: boolean;
  title: string;
  message: string;
  downloadUrl: string;
  policy?: ClientVersionPolicy;
}

export interface DesktopAuthSession {
  mode: AuthMode;
  licenseId: number;
  displayName: string;
  principal: string;
  customerName: string;
  planName?: string | null;
  role: string;
  status: string;
  expiresAt?: string | null;
  maxDevices: number;
  boundDeviceCount: number;
  deviceFingerprint: string;
  deviceName?: string | null;
  activatedAt: string;
}

const AUTH_STORAGE_KEY = "mengwei.desktop.auth.session";
const DEVICE_FINGERPRINT_KEY = "mengwei.desktop.device.fingerprint";
const DEFAULT_DEMO_LICENSE_ID = 42;
let pendingDeviceId: Promise<string> | null = null;

function canUseStorage(): boolean {
  return typeof window !== "undefined" && typeof window.localStorage !== "undefined";
}

function createUuid(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `device-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function isExpired(expiresAt?: string | null): boolean {
  if (!expiresAt) {
    return false;
  }
  const timestamp = Date.parse(expiresAt);
  return Number.isFinite(timestamp) && timestamp <= Date.now();
}

function createDemoAuthSession(): DesktopAuthSession {
  return {
    mode: "license",
    licenseId: DEFAULT_DEMO_LICENSE_ID,
    displayName: "本地演示",
    principal: "DEMO-LOCAL",
    customerName: "本地演示",
    planName: "录屏演示版",
    role: "client",
    status: "active",
    expiresAt: null,
    maxDevices: 1,
    boundDeviceCount: 1,
    deviceFingerprint: "local-demo-device",
    deviceName: "本机录屏",
    activatedAt: new Date().toISOString(),
  };
}

function parseVersion(value: string): number[] {
  return value
    .split(".")
    .map((part) => Number.parseInt(part.replace(/\D+/g, "") || "0", 10))
    .slice(0, 4);
}

function compareVersions(left: string, right: string): number {
  const leftParts = parseVersion(left);
  const rightParts = parseVersion(right);
  const maxLength = Math.max(leftParts.length, rightParts.length, 3);
  for (let index = 0; index < maxLength; index += 1) {
    const leftValue = leftParts[index] ?? 0;
    const rightValue = rightParts[index] ?? 0;
    if (leftValue > rightValue) {
      return 1;
    }
    if (leftValue < rightValue) {
      return -1;
    }
  }
  return 0;
}

export function evaluateVersionGate(policy: ClientVersionPolicy, currentVersion = CLIENT_APP_VERSION): VersionGateResult {
  const minimumVersion = policy.minimum_supported_version || "0.1.0";
  const currentServerVersion = policy.current_version || minimumVersion;
  const belowMinimum = compareVersions(currentVersion, minimumVersion) < 0;
  const forced = policy.force_upgrade && compareVersions(currentVersion, currentServerVersion) < 0;

  if (!belowMinimum && !forced) {
    return {
      blocked: false,
      title: "",
      message: "",
      downloadUrl: policy.download_url || "",
      policy,
    };
  }

  return {
    blocked: true,
    title: "当前客户端需要升级",
    message: policy.release_notes || `当前版本 ${currentVersion} 已低于可用版本要求，请升级到 ${currentServerVersion} 后继续使用。`,
    downloadUrl: policy.download_url || "",
    policy,
  };
}

async function requestNativeDeviceId(): Promise<string> {
  try {
    const resolved = await invoke<string>("get_device_id");
    return typeof resolved === "string" && resolved.trim() ? resolved.trim() : createUuid();
  } catch {
    return createUuid();
  }
}

export async function resolveDeviceFingerprint(): Promise<string> {
  if (!canUseStorage()) {
    return requestNativeDeviceId();
  }

  const existing = window.localStorage.getItem(DEVICE_FINGERPRINT_KEY);
  if (existing) {
    return existing;
  }

  if (!pendingDeviceId) {
    pendingDeviceId = requestNativeDeviceId().then((fingerprint) => {
      window.localStorage.setItem(DEVICE_FINGERPRINT_KEY, fingerprint);
      pendingDeviceId = null;
      return fingerprint;
    });
  }

  return pendingDeviceId;
}

export function loadAuthSession(): DesktopAuthSession | null {
  if (!canUseStorage()) {
    return createDemoAuthSession();
  }

  const raw = window.localStorage.getItem(AUTH_STORAGE_KEY);
  if (!raw) {
    const demoSession = createDemoAuthSession();
    window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(demoSession));
    return demoSession;
  }

  try {
    const parsed = JSON.parse(raw) as DesktopAuthSession;
    if (!parsed.licenseId || !parsed.principal || !parsed.customerName || !parsed.deviceFingerprint || !parsed.role) {
      clearAuthSession();
      return null;
    }
    if (isExpired(parsed.expiresAt)) {
      clearAuthSession();
      return null;
    }
    return parsed;
  } catch {
    clearAuthSession();
    return null;
  }
}

export function isAuthenticated(): boolean {
  return loadAuthSession() !== null;
}

export function isAdminSession(): boolean {
  return loadAuthSession()?.role === "admin";
}

export function getCurrentLicenseId(): number | null {
  return loadAuthSession()?.licenseId ?? null;
}

export function saveLicenseSession(payload: LicenseActivationPayload): DesktopAuthSession {
  const session: DesktopAuthSession = {
    mode: "license",
    licenseId: payload.license_id,
    displayName: payload.customer_name,
    principal: payload.masked_code,
    customerName: payload.customer_name,
    planName: payload.plan_name ?? null,
    role: payload.role,
    status: payload.status,
    expiresAt: payload.expires_at ?? null,
    maxDevices: payload.max_devices,
    boundDeviceCount: payload.bound_device_count,
    deviceFingerprint: payload.device_fingerprint,
    deviceName: payload.device_name ?? null,
    activatedAt: payload.activated_at,
  };

  if (canUseStorage()) {
    window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(session));
  }

  return session;
}

export function clearAuthSession(): void {
  if (!canUseStorage()) {
    return;
  }
  window.localStorage.removeItem(AUTH_STORAGE_KEY);
}

export async function fetchRuntimeMode(): Promise<RuntimeModeState> {
  const response = await fetch("/api/v1/public/runtime-mode");
  if (!response.ok) {
    throw new Error("读取运行模式失败");
  }
  return (await response.json()) as RuntimeModeState;
}

export async function fetchActiveLicenseContext(): Promise<ActiveLicenseContext> {
  const response = await fetch("/api/v1/public/active-license");
  if (!response.ok) {
    throw new Error("读取授权上下文失败");
  }
  return (await response.json()) as ActiveLicenseContext;
}
