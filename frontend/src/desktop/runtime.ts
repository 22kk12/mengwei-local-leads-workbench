import { getCurrentWindow } from "@tauri-apps/api/window";
import { reactive } from "vue";
import { apiFetch } from "../utils/api";

const DESKTOP_BACKEND_ORIGIN = import.meta.env.VITE_BACKEND_ORIGIN || "http://127.0.0.1:8020";
const HEALTH_ENDPOINT = `${DESKTOP_BACKEND_ORIGIN}/api/v1/health`;
const HIGH_LEAD_ENDPOINT = `${DESKTOP_BACKEND_ORIGIN}/api/v1/local-leads?limit=30`;
const WAITING_MANUAL_TASK_ENDPOINT =
  `${DESKTOP_BACKEND_ORIGIN}/api/v1/local-tasks?status_filter=waiting_manual_action&limit=20`;
const SYSTEM_STATUS_ENDPOINT = `${DESKTOP_BACKEND_ORIGIN}/api/v1/system/status`;
const DEFAULT_POLL_INTERVAL_MS = 15000;
const BOOT_RETRY_INTERVAL_MS = 5000;
const BOOT_HEALTH_MAX_ATTEMPTS = 45;

type UnlistenFn = () => void | Promise<void>;
type ServiceName = "scheduler" | "monitor";

interface LeadRecord {
  id: number;
  lead_nickname: string;
  intent_level: string;
}

interface WaitingManualTaskRecord {
  id: number;
  account_id: number | null;
  target_city: string | null;
  target_zone_tag: string | null;
  target_poi_payload: Record<string, unknown>;
}

interface ServiceRuntimeStatus {
  active: boolean;
  task_running: boolean;
}

interface RuntimeStatusResponse {
  scheduler: ServiceRuntimeStatus;
  monitor: ServiceRuntimeStatus;
}

interface ServiceToggleResponse {
  service: ServiceName;
  active: boolean;
  task_running: boolean;
  message: string;
}

interface DesktopServiceToggleRequest {
  service: ServiceName;
  active: boolean;
}

export interface SystemEngineRepairReport {
  ready: boolean;
  restarted: boolean;
  port_occupied: boolean;
  port_owner_pid?: number | null;
  message: string;
  log_path: string;
}

let fetchPatched = false;
let listenersBound = false;
let bootPromise: Promise<void> | null = null;
let bootRetryTimer: number | null = null;
let leadPollTimer: number | null = null;
let leadCachePrimed = false;
let manualTaskCachePrimed = false;
const notifiedLeadIds = new Set<number>();
const notifiedManualTaskIds = new Set<number>();
const unlistenQueue: UnlistenFn[] = [];

export const desktopShellState = reactive({
  isDesktop: typeof window !== "undefined" && Boolean(window.__TAURI__),
  booting: false,
  ready: typeof window === "undefined" || !window.__TAURI__,
  backendOnline: typeof window === "undefined" || !window.__TAURI__,
  schedulerRunning: false,
  monitorRunning: false,
  statusMessage: "",
  startupError: "",
  repairing: false,
  lastRepairReport: null as SystemEngineRepairReport | null,
});

function normalizeUiText(value: string): string {
  return value
    .replace(/nodata/gi, "暂无数据")
    .replace(/no data/gi, "暂无数据")
    .replace(/未启动引擎/g, "本地服务未就绪")
    .replace(/系统引擎/g, "本地服务")
    .replace(/引擎/g, "服务");
}

export function installDesktopFetchProxy(): void {
  if (!desktopShellState.isDesktop || fetchPatched) {
    return;
  }

  const nativeFetch = window.fetch.bind(window);
  window.fetch = ((input: RequestInfo | URL, init?: RequestInit) => {
    if (typeof input === "string" && input.startsWith("/api")) {
      return nativeFetch(`${DESKTOP_BACKEND_ORIGIN}${input}`, init);
    }
    return nativeFetch(input, init);
  }) as typeof window.fetch;
  fetchPatched = true;
}

export async function bootstrapDesktopRuntime(): Promise<void> {
  installDesktopFetchProxy();
  if (!desktopShellState.isDesktop || desktopShellState.ready) {
    return;
  }
  if (bootPromise) {
    return bootPromise;
  }

  bootPromise = (async () => {
    desktopShellState.booting = true;
      desktopShellState.statusMessage = normalizeUiText("正在检查系统引擎状态...");
    desktopShellState.startupError = "";

    try {
      bindTrayEvents();
      await ensureBackendReady();
      desktopShellState.ready = true;
      desktopShellState.backendOnline = true;
      desktopShellState.startupError = "";
      desktopShellState.statusMessage = normalizeUiText("系统引擎运行正常。");
      startHighLeadPolling();
    } catch (error) {
      desktopShellState.ready = false;
      desktopShellState.backendOnline = await pingBackendHealth();
      desktopShellState.startupError =
        error instanceof Error ? error.message : "桌面守护启动失败";
      desktopShellState.statusMessage = desktopShellState.backendOnline
        ? normalizeUiText("系统引擎已恢复响应，正在同步状态...")
        : normalizeUiText("系统引擎仍在启动，系统将自动重试。");

      if (desktopShellState.backendOnline) {
        desktopShellState.startupError = "";
        await refreshSystemStatus();
        desktopShellState.ready = true;
        startHighLeadPolling();
      } else {
        scheduleBootstrapRetry();
      }

      throw error;
    } finally {
      desktopShellState.booting = false;
      bootPromise = null;
    }
  })();

  return bootPromise;
}

export async function disposeDesktopRuntime(): Promise<void> {
  if (leadPollTimer !== null) {
    window.clearInterval(leadPollTimer);
    leadPollTimer = null;
  }
  if (bootRetryTimer !== null) {
    window.clearTimeout(bootRetryTimer);
    bootRetryTimer = null;
  }

  leadCachePrimed = false;
  manualTaskCachePrimed = false;
  notifiedLeadIds.clear();
  notifiedManualTaskIds.clear();

  listenersBound = false;
  while (unlistenQueue.length) {
    const unlisten = unlistenQueue.pop();
    await unlisten?.();
  }
}

export async function toggleService(
  serviceName: ServiceName,
  active: boolean,
): Promise<ServiceToggleResponse> {
  await ensureBackendReady();

  const response = await apiFetch(`${DESKTOP_BACKEND_ORIGIN}/api/v1/system/${serviceName}/toggle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ active }),
  });

  if (!response.ok) {
    const detail = await safeReadError(response);
    throw new Error(detail || `Failed to toggle ${serviceName}`);
  }

  const result = (await response.json()) as ServiceToggleResponse;
  applyServiceState(result.service, result.active);
  await syncDesktopTrayState(result.service, result.active);
  await notifyServiceToggle(result);
  return result;
}

function getTauriInvoke():
  | (<T = unknown>(command: string, args?: Record<string, unknown>) => Promise<T>)
  | null {
  const tauri = window.__TAURI__;
  return tauri?.invoke ?? tauri?.core?.invoke ?? null;
}

async function refreshSystemStatus(): Promise<void> {
  const response = await apiFetch(SYSTEM_STATUS_ENDPOINT);
  if (!response.ok) {
    throw new Error("读取系统运行状态失败");
  }

  const status = (await response.json()) as RuntimeStatusResponse;
  applyServiceState("scheduler", status.scheduler.active);
  applyServiceState("monitor", status.monitor.active);
  await Promise.all([
    syncDesktopTrayState("scheduler", status.scheduler.active),
    syncDesktopTrayState("monitor", status.monitor.active),
  ]);
}

function bindTrayEvents(): void {
  const tauri = window.__TAURI__;
  if (!tauri?.event || listenersBound) {
    return;
  }

  listenersBound = true;

  void tauri.event
    .listen<DesktopServiceToggleRequest>("desktop://service-toggle-request", (event) => {
      const payload = event.payload;
      if (!payload?.service) {
        return;
      }
      void handleTrayToggleRequest(payload);
    })
    .then((unlisten) => unlistenQueue.push(unlisten));

  void tauri.event
    .listen("desktop://backend-exited", () => {
      desktopShellState.backendOnline = false;
      desktopShellState.ready = false;
      desktopShellState.schedulerRunning = false;
      desktopShellState.monitorRunning = false;
      desktopShellState.statusMessage = normalizeUiText("系统引擎已退出，正在自动接管。");
      scheduleBootstrapRetry();
    })
    .then((unlisten) => unlistenQueue.push(unlisten));
}

async function handleTrayToggleRequest(payload: DesktopServiceToggleRequest): Promise<void> {
  try {
    await toggleService(payload.service, payload.active);
  } catch (error) {
    desktopShellState.startupError =
      error instanceof Error ? error.message : "托盘服务切换失败";
  }
}

async function ensureBackendReady(): Promise<void> {
  const backendRunning = await pingBackendHealth();
  if (!backendRunning) {
    desktopShellState.statusMessage = normalizeUiText("检测到系统引擎未启动，正在自动修复...");
    const invoke = getTauriInvoke();
    if (!invoke) {
      throw new Error(normalizeUiText("桌面外壳未就绪，无法唤起系统引擎"));
    }
    await invoke<boolean>("ensure_backend_started");
  }

  desktopShellState.statusMessage = normalizeUiText("正在等待系统引擎就绪...");
  await waitForBackendHealth();
  desktopShellState.backendOnline = true;
  desktopShellState.startupError = "";
  await refreshSystemStatus();
}

export async function repairSystemEngine(): Promise<SystemEngineRepairReport> {
  const invoke = getTauriInvoke();
  if (!invoke) {
    throw new Error(normalizeUiText("桌面外壳未就绪，无法执行一键修复"));
  }

  desktopShellState.repairing = true;
  desktopShellState.statusMessage = normalizeUiText("正在修复系统引擎...");
  try {
    const report = await invoke<SystemEngineRepairReport>("repair_system_engine");
    desktopShellState.lastRepairReport = report;
    desktopShellState.backendOnline = report.ready;
    desktopShellState.ready = report.ready;
    desktopShellState.startupError = report.ready ? "" : report.message;
    desktopShellState.statusMessage = report.message;
    if (report.ready) {
      await refreshSystemStatus();
      startHighLeadPolling();
    }
    return report;
  } finally {
    desktopShellState.repairing = false;
  }
}

function scheduleBootstrapRetry(): void {
  if (!desktopShellState.isDesktop || desktopShellState.ready || bootRetryTimer !== null) {
    return;
  }

  bootRetryTimer = window.setTimeout(() => {
    bootRetryTimer = null;
    void bootstrapDesktopRuntime().catch(() => undefined);
  }, BOOT_RETRY_INTERVAL_MS);
}

async function syncDesktopTrayState(service: ServiceName, active: boolean): Promise<void> {
  try {
    await getTauriInvoke()?.("sync_service_state", { service, active });
  } catch {
    // Browser mode or Rust shell not ready.
  }
}

function applyServiceState(service: ServiceName, active: boolean): void {
  if (service === "scheduler") {
    desktopShellState.schedulerRunning = active;
    return;
  }
  desktopShellState.monitorRunning = active;
}

async function notifyServiceToggle(result: ServiceToggleResponse): Promise<void> {
  const serviceLabel = result.service === "scheduler" ? "调度服务" : "线索监控";
  const stateLabel = result.active ? "启动" : "暂停";
  await sendDesktopNotification("同城获客工作台", `✅ ${serviceLabel}已成功${stateLabel}`);
}

async function waitForBackendHealth(): Promise<void> {
  for (let attempt = 0; attempt < BOOT_HEALTH_MAX_ATTEMPTS; attempt += 1) {
    if (await pingBackendHealth()) {
      return;
    }
    await sleep(1000);
  }
  throw new Error(normalizeUiText("系统引擎在预期时间内没有准备完成"));
}

async function pingBackendHealth(): Promise<boolean> {
  try {
    const response = await fetch(HEALTH_ENDPOINT);
    return response.ok;
  } catch {
    return false;
  }
}

function startHighLeadPolling(): void {
  if (leadPollTimer !== null) {
    return;
  }

  void pollHighValueLeads();
  leadPollTimer = window.setInterval(() => {
    void pollHighValueLeads();
  }, DEFAULT_POLL_INTERVAL_MS);
}

async function pollHighValueLeads(): Promise<void> {
  if (!desktopShellState.backendOnline) {
    return;
  }

  try {
      const response = await apiFetch(HIGH_LEAD_ENDPOINT);
    if (response.ok) {
      const leads = (await response.json()) as LeadRecord[];
      const highValueLeads = leads.filter((lead) => lead.intent_level === "high");

      if (!leadCachePrimed) {
        for (const lead of highValueLeads) {
          notifiedLeadIds.add(lead.id);
        }
        leadCachePrimed = true;
      } else {
        for (const lead of highValueLeads) {
          if (notifiedLeadIds.has(lead.id)) {
            continue;
          }
          notifiedLeadIds.add(lead.id);
          await notifyHighValueLead(lead);
        }
      }
    }
  } catch {
    // Ignore intermittent polling failures in desktop mode.
  }

  await pollWaitingManualTasks();
}

async function notifyHighValueLead(lead: LeadRecord): Promise<void> {
  await sendDesktopNotification(
    "同城获客工作台",
    `🚨 发现高价值同城客户：${lead.lead_nickname}`,
  );
}

async function pollWaitingManualTasks(): Promise<void> {
  try {
    const response = await apiFetch(WAITING_MANUAL_TASK_ENDPOINT);
    if (!response.ok) {
      return;
    }

    const tasks = (await response.json()) as WaitingManualTaskRecord[];
    const currentTaskIds = new Set(tasks.map((task) => task.id));
    for (const taskId of Array.from(notifiedManualTaskIds)) {
      if (!currentTaskIds.has(taskId)) {
        notifiedManualTaskIds.delete(taskId);
      }
    }

    if (!manualTaskCachePrimed) {
      for (const task of tasks) {
        notifiedManualTaskIds.add(task.id);
      }
      manualTaskCachePrimed = true;
      return;
    }

    for (const task of tasks) {
      if (notifiedManualTaskIds.has(task.id)) {
        continue;
      }
      notifiedManualTaskIds.add(task.id);
      await notifyWaitingManualTask(task);
    }
  } catch {
    // Ignore intermittent polling failures in desktop mode.
  }
}

async function notifyWaitingManualTask(task: WaitingManualTaskRecord): Promise<void> {
  const regionLabel =
    task.target_city && task.target_zone_tag
      ? `${task.target_city} / ${task.target_zone_tag}`
      : "未配置区域";
  const hint = extractManualHint(task.target_poi_payload);
  const accountLabel = task.account_id ? `账号 #${task.account_id}` : "未绑定账号";

  await sendDesktopNotification(
    "视频号半自动任务等待确认",
    `任务 #${task.id}，${accountLabel}，${regionLabel}\n${hint}`,
  );
}

function extractManualHint(payload: Record<string, unknown>): string {
  const hint = payload.manual_hint;
  if (typeof hint === "string" && hint.trim()) {
    return hint.trim();
  }
  return "视频、文案、POI 已装填完成，请在已打开的页面中手动点击发表。";
}

async function sendDesktopNotification(title: string, body: string): Promise<void> {
  const tauri = window.__TAURI__;
  const shouldUseSystemPopup = await shouldShowDesktopNotification();

  if (!shouldUseSystemPopup) {
    return;
  }

  try {
    if (tauri?.notification) {
      const permission = await tauri.notification.isPermissionGranted();
      if (permission !== "granted") {
        const result = await tauri.notification.requestPermission();
        if (result !== "granted") {
          return;
        }
      }
      await tauri.notification.sendNotification({ title, body });
      return;
    }
  } catch {
    // Fall through to browser notification fallback.
  }

  if ("Notification" in window) {
    if (Notification.permission === "granted") {
      new Notification(title, { body });
      return;
    }
    if (Notification.permission !== "denied") {
      const permission = await Notification.requestPermission();
      if (permission === "granted") {
        new Notification(title, { body });
      }
    }
  }
}

async function shouldShowDesktopNotification(): Promise<boolean> {
  if (!desktopShellState.isDesktop) {
    return document.visibilityState !== "visible";
  }

  try {
    const appWindow = getCurrentWindow();
    const [focused, minimized] = await Promise.all([
      appWindow.isFocused(),
      appWindow.isMinimized(),
    ]);
    return minimized || !focused;
  } catch {
    return true;
  }
}

async function safeReadError(response: Response): Promise<string> {
  try {
    const payload = (await response.json()) as { detail?: string; message?: string };
    return payload.detail || payload.message || "";
  } catch {
    return "";
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms);
  });
}
