import { getCurrentLicenseId } from "./auth";

const DESKTOP_BACKEND_ORIGIN = import.meta.env.VITE_BACKEND_ORIGIN || "http://127.0.0.1:8020";
const DEFAULT_TIMEOUT_MS = 45000;

function isAbsoluteUrl(input: string): boolean {
  return /^https?:\/\//i.test(input);
}

export function isDesktopShell(): boolean {
  return typeof window !== "undefined" && Boolean(window.__TAURI__);
}

export function withApiBase(path: string): string {
  if (isAbsoluteUrl(path)) {
    return path;
  }

  const normalized = path.startsWith("/api") ? path : `/api${path.startsWith("/") ? "" : "/"}${path}`;
  return isDesktopShell() ? `${DESKTOP_BACKEND_ORIGIN}${normalized}` : normalized;
}

function resolveErrorMessage(response: Response, data: unknown): string {
  const detail = typeof (data as { detail?: unknown })?.detail === "string" ? String((data as { detail: string }).detail) : "";
  if (response.status === 404 && (!detail || detail === "Not Found")) {
    return "本地服务暂不可用，请点击修复或重新启动软件。";
  }
  return detail || "请求失败";
}

function shouldAttachLicenseHeader(input: string): boolean {
  const path = isAbsoluteUrl(input) ? new URL(input).pathname : input;
  const normalized = path.startsWith("/api") ? path : `/api${path.startsWith("/") ? "" : "/"}${path}`;
  const excludedPrefixes = ["/api/v1/auth", "/api/v1/licenses", "/api/v1/health", "/api/v1/public"];
  return !excludedPrefixes.some((prefix) => normalized.startsWith(prefix));
}

function buildRequestHeaders(input: string, init?: RequestInit): Headers {
  const headers = new Headers(init?.headers);
  const licenseId = getCurrentLicenseId();

  if (licenseId && shouldAttachLicenseHeader(input) && !headers.has("X-License-Id")) {
    headers.set("X-License-Id", String(licenseId));
  }

  return headers;
}

export async function apiFetch(input: string, init?: RequestInit, timeoutMs: number = DEFAULT_TIMEOUT_MS): Promise<Response> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    return await fetch(withApiBase(input), {
      ...init,
      headers: buildRequestHeaders(input, init),
      signal: init?.signal ?? controller.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new Error("请求超时，请稍后重试。");
    }
    throw new Error("本地服务暂未就绪，请稍后重试。");
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function getJson<T>(input: string, timeoutMs?: number): Promise<T> {
  const response = await apiFetch(input, undefined, timeoutMs);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(resolveErrorMessage(response, data));
  }
  return data as T;
}

export async function postJson<T>(input: string, payload: unknown, timeoutMs?: number): Promise<T> {
  const response = await apiFetch(
    input,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    timeoutMs,
  );
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(resolveErrorMessage(response, data));
  }
  return data as T;
}
