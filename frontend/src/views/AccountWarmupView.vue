<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!border-gray-200">
      <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">账号组自动化养号策略</h2>
          <p class="mt-3 text-sm leading-6 text-gray-600">
            用页内分层把策略配置与运行反馈拆开，避免长表单和状态信息混在一起影响操作节奏。
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <el-tag :type="runningCount > 0 ? 'warning' : 'info'" round size="large">
            {{ runningCount > 0 ? `${runningCount} 个账号养号中` : "暂无养号任务" }}
          </el-tag>
          <el-button :loading="accountsLoading" @click="refreshAll">刷新状态</el-button>
        </div>
      </div>
    </el-card>

    <el-tabs v-model="activeTab" type="border-card">
      <el-tab-pane label="养号策略与调度" name="strategy">
        <div class="space-y-6 pt-2">
          <el-card shadow="never" class="!border-gray-200">
            <h3 class="text-lg font-semibold text-gray-900">创建高阶养号计划</h3>
            <p class="mt-2 text-sm text-gray-500">多条选择账号后统一下发策略，系统会按既定节奏在本地环境中逐个执行。</p>

            <el-form label-position="top" class="mt-5 space-y-5">
              <el-form-item label="选择账号">
                <el-select
                  v-model="selectedAccounts"
                  multiple
                  size="large"
                  placeholder="请选择要执行养号的账号"
                  :loading="accountsLoading"
                  class="w-full"
                >
                  <el-option v-for="item in accountOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
              </el-form-item>

              <el-card shadow="never" class="!border-gray-200 !bg-gray-50">
                <p class="text-sm font-semibold text-gray-900">基础控制</p>
                <div class="mt-4 grid gap-4 md:grid-cols-3">
                  <el-form-item label="刷视频数量">
                    <div class="w-full px-2">
                      <el-slider v-model="form.videoCount" :min="5" :max="100" :step="1" show-input />
                    </div>
                  </el-form-item>
                  <el-form-item label="最大并发账号数">
                    <div class="w-full space-y-2">
                      <el-input-number v-model="form.maxConcurrent" :min="1" :max="5" size="large" class="!w-full" />
                      <p class="text-xs text-gray-500">v0.1 默认 3 个并发，系统会强制限制在 1-5；新号和风险号建议保守执行。</p>
                    </div>
                  </el-form-item>
                  <el-form-item label="最短 / 最长观看秒数">
                    <div class="grid w-full grid-cols-2 gap-3">
                      <el-input-number v-model="form.watchSecondsMin" :min="1" :max="600" size="large" class="!w-full" />
                      <el-input-number v-model="form.watchSecondsMax" :min="1" :max="600" size="large" class="!w-full" />
                    </div>
                  </el-form-item>
                </div>
              </el-card>

              <el-card shadow="never" class="!border-gray-200 !bg-gray-50">
                <p class="text-sm font-semibold text-gray-900">洗标签控制</p>
                <div class="mt-4 grid gap-4 md:grid-cols-2">
                  <el-form-item label="搜索关键词">
                    <div class="w-full space-y-3">
                      <el-input
                        v-model="form.searchKeywords"
                        size="large"
                        placeholder="多个词用逗号分隔，例如：婚庆布置，探店，本地产品"
                        clearable
                      />
                      <el-checkbox v-model="form.autoAppendZone">
                        自动拼接账号防区
                      </el-checkbox>
                      <p class="text-xs leading-6 text-gray-500">
                        勾选后，系统将使用账号绑定的防区+关键词进行精准搜索（如：本地城市本地产品），实现深度同城洗标签。
                      </p>
                    </div>
                  </el-form-item>
                </div>
              </el-card>

              <el-card shadow="never" class="!border-gray-200 !bg-gray-50">
                <p class="text-sm font-semibold text-gray-900">高阶互动概率</p>
                <div class="mt-4 grid gap-5 md:grid-cols-3">
                  <el-form-item label="点赞概率">
                    <div class="w-full px-2">
                      <el-slider v-model="form.likeRate" :min="0" :max="100" :step="1" show-input />
                    </div>
                  </el-form-item>
                  <el-form-item label="评论概率">
                    <div class="w-full space-y-2 px-2">
                      <el-slider v-model="form.commentRate" :min="0" :max="100" :step="1" show-input />
                      <p class="text-xs text-rose-500">建议低于 10%，防风控。</p>
                    </div>
                  </el-form-item>
                  <el-form-item label="关注概率">
                    <div class="w-full space-y-2 px-2">
                      <el-slider v-model="form.followRate" :min="0" :max="100" :step="1" show-input />
                      <p class="text-xs text-rose-500">极高危动作，建议低于 3%。</p>
                    </div>
                  </el-form-item>
                </div>
              </el-card>

              <el-card shadow="never" class="!border-gray-200 !bg-gray-50">
                <p class="text-sm font-semibold text-gray-900">评论语料库</p>
                <el-input
                  v-model="form.commentCorpus"
                  class="mt-4"
                  type="textarea"
                  :rows="5"
                  resize="none"
                  placeholder="回车换行，例如：这质感真不错！&#10;学习了，同城支持一下"
                />
              </el-card>

              <div class="rounded-lg border border-blue-100 bg-blue-50 p-4 text-sm leading-7 text-blue-700">
                当前版本会通过网页搜索直接进入垂直视频流，再执行观看停留与低频互动。评论与关注动作会按低概率尝试，找不到 Web 端元素时会自动跳过，不会中断任务。
              </div>

              <div class="border-t border-gray-100 pt-4">
                <el-button type="primary" size="large" class="!h-11 !px-8" :loading="submitting" @click="startWarmup">
                  多条启动自动养号
                </el-button>
              </div>
            </el-form>
          </el-card>

          <el-card shadow="never" class="!border-gray-200">
            <div class="flex items-center justify-between gap-3">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">账号运行状态</h3>
                <p class="mt-2 text-sm text-gray-500">切换页面后也会保留系统记录的运行状态。</p>
              </div>
              <el-tag type="success" round>{{ accounts.length }} 个账号</el-tag>
            </div>

            <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
              <el-table :data="accounts" v-loading="accountsLoading" empty-text="暂无账号">
                <el-table-column label="账号" min-width="180">
                  <template #default="{ row }">
                    <div>
                      <p class="font-medium text-gray-900">{{ row.display_name || row.account_uid }}</p>
                      <p class="mt-1 text-xs text-gray-500">{{ platformLabel(row.platform) }} / {{ row.target_city || "未设城市" }}</p>
                    </div>
                  </template>
                </el-table-column>
                <el-table-column label="状态" width="130">
                  <template #default="{ row }">
                    <el-tag :type="statusTagType(row.auth_status)" round>{{ statusLabel(row.auth_status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="最近同步" min-width="170">
                  <template #default="{ row }">{{ formatDate(row.last_synced_at) }}</template>
                </el-table-column>
              </el-table>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <el-tab-pane label="实时运行日志" name="logs">
        <div class="space-y-6 pt-2">
          <el-card shadow="never" class="!border-gray-200">
            <div class="flex items-center justify-between gap-3">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">本地运行日志</h3>
                <p class="mt-2 text-sm text-gray-500">这里用于观察账号状态变化、策略启动和调度轮询记录。</p>
              </div>
              <el-button text type="danger" :disabled="!logEntries.length" @click="clearLogs">清空日志</el-button>
            </div>

            <div class="mt-5 rounded-xl bg-[#0b1220] p-4 shadow-inner">
              <div class="mb-3 flex items-center gap-2 text-xs text-emerald-300">
                <span class="inline-block h-2 w-2 rounded-full bg-emerald-400" />
                <span>本地守护终端</span>
              </div>
              <div class="max-h-[420px] overflow-auto rounded-lg border border-emerald-400/10 bg-black/40 p-4 font-mono text-sm text-emerald-300">
                <template v-if="logEntries.length">
                  <div v-for="entry in logEntries" :key="entry.id" class="mb-3 last:mb-0">
                    <span class="mr-3 text-emerald-500">[{{ entry.time }}]</span>
                    <span :class="entry.level === 'warning' ? 'text-amber-300' : entry.level === 'success' ? 'text-cyan-300' : 'text-emerald-300'">
                      {{ entry.message }}
                    </span>
                  </div>
                </template>
                <div v-else class="text-emerald-500">暂无运行日志，启动养号后会在这里持续写入状态变化。</div>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="!border-gray-200">
            <div class="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">实时动作日志</h3>
                <p class="mt-2 text-sm text-gray-500">
                  这里展示每个账号的执行动作，例如启动、搜索、点击、滑动、停留观看和风控中断。
                </p>
              </div>
              <div class="flex items-center gap-3">
                <el-tag :type="wsConnected ? 'success' : 'warning'" round>
                  {{ wsConnected ? "实时连接正常" : "正在重新连接" }}
                </el-tag>
                <el-button text size="small" type="danger" :disabled="!actionLogs.length" @click="clearActionLogs">
                  清空动作日志
                </el-button>
              </div>
            </div>

            <div class="mt-5 rounded-xl bg-slate-950 p-4 shadow-inner">
              <div class="mb-3 flex items-center gap-2 text-xs text-sky-300">
                <span :class="['inline-block h-2 w-2 rounded-full', wsConnected ? 'bg-emerald-400' : 'bg-amber-400']" />
                <span>养号引擎动作流</span>
              </div>
              <div ref="actionLogPanelRef" class="max-h-[420px] overflow-auto rounded-lg border border-slate-800 bg-black/30 p-4 font-mono text-xs">
                <template v-if="visibleActionLogs.length">
                  <div
                    v-for="entry in visibleActionLogs"
                    :key="entry.id"
                    class="mb-2 rounded-lg border border-slate-800 bg-slate-900/70 px-3 py-2 last:mb-0"
                  >
                    <div class="flex flex-wrap items-center gap-2">
                      <span class="text-slate-500">{{ formatActionTime(entry.timestamp) }}</span>
                      <span class="text-sky-300">#{{ entry.account_id }}</span>
                      <span :class="actionStatusClass(entry.status)">[{{ actionStatusLabel(entry.status) }}]</span>
                      <span class="text-blue-300">[动作] {{ actionTypeLabel(entry.action_type) }}</span>
                    </div>
                    <p class="mt-1 leading-5 text-slate-200">{{ actionMessageLabel(entry.message) }}</p>
                  </div>
                </template>
                <div v-else class="py-8 text-center text-slate-500">等待实时动作日志，启动养号后会自动写入。</div>
              </div>
            </div>
          </el-card>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { apiFetch } from "../utils/api";

interface WarmupStatusItem {
  account_id: number;
  platform: string;
  account_uid: string;
  display_name: string | null;
  target_city: string | null;
  auth_status: string;
  is_warming: boolean;
  last_synced_at: string | null;
}

interface WarmupStatusResponse {
  running_count: number;
  running_account_ids: number[];
  items: WarmupStatusItem[];
}

interface WarmupLogEntry {
  id: string;
  time: string;
  level: "info" | "success" | "warning";
  message: string;
}

interface WarmupActionLogEntry {
  id: string;
  timestamp: string;
  account_id: number;
  action_type: string;
  message: string;
  status: "SUCCESS" | "FAILED" | "RETRY";
}

const LOG_STORAGE_KEY = "matrix-local-warmup-logs";
const MAX_ACTION_LOGS = 300;
const VISIBLE_ACTION_LOGS = 120;

const activeTab = ref("strategy");
const selectedAccounts = ref<number[]>([]);
const accounts = ref<WarmupStatusItem[]>([]);
const accountsLoading = ref(false);
const submitting = ref(false);
const runningAccountIds = ref<number[]>([]);
const statusTimer = ref<number | undefined>();
const logEntries = ref<WarmupLogEntry[]>([]);
const actionLogs = ref<WarmupActionLogEntry[]>([]);
const actionLogPanelRef = ref<HTMLElement | null>(null);
const wsConnected = ref(false);
const lastStatusMap = ref<Record<number, string>>({});
let actionLogSocket: WebSocket | null = null;
let actionLogReconnectTimer: number | null = null;

const form = reactive({
  videoCount: 20,
  maxConcurrent: 3,
  watchSecondsMin: 10,
  watchSecondsMax: 60,
  autoAppendZone: true,
  searchKeywords: "",
  likeRate: 30,
  commentRate: 5,
  followRate: 1,
  commentCorpus: "",
});

const runningCount = computed(() => runningAccountIds.value.length);
const visibleActionLogs = computed(() => actionLogs.value.slice(-VISIBLE_ACTION_LOGS));
const actionTypeLabels: Record<string, string> = {
  BROWSER_START: "启动运行环境",
  BROWSER_CLOSE: "关闭运行环境",
  NAVIGATE: "打开视频流",
  SEARCH_FOCUS: "点击搜索框",
  SEARCH_FILL: "输入关键词",
  SEARCH_SUBMIT: "提交搜索",
  VIDEO_TAB: "切换视频页",
  OPEN_VIDEO: "打开视频",
  WATCH: "停留观看",
  VIDEO_FOCUS: "激活播放",
  FEED_FOCUS: "聚焦视频流",
  SWIPE: "滑动切换",
  SWIPE_KEY: "备用切换",
  LIKE: "点赞",
  COMMENT_OPEN: "打开评论",
  COMMENT_FOCUS: "定位评论框",
  COMMENT_FILL: "填写评论",
  COMMENT_SUBMIT: "提交评论",
  FOLLOW: "关注",
  RISK_CONTROL: "风控拦截",
  TIMEOUT: "等待超时",
  FAILED: "流程异常",
  COMPLETE: "任务完成",
};
const accountOptions = computed(() =>
  accounts.value
    .filter((item) => item.platform === "douyin")
    .map((item) => ({
    value: item.account_id,
    label: `${item.display_name || item.account_uid} / ${platformLabel(item.platform)} / ${item.target_city || "未设城市"} / ${statusLabel(item.auth_status)}`,
    })),
);

function platformLabel(platform: string): string {
  if (platform === "douyin") return "抖音";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "视频号网页版";
  if (platform === "xiaohongshu") return "小红书";
  return platform;
}

function statusLabel(status: string): string {
  if (status === "connected") return "已接管";
  if (status === "warming_up") return "养号中";
  if (status === "warmup_failed") return "养号失败";
  if (status === "login_failed") return "授权失败";
  return "待授权";
}

function statusTagType(status: string): "success" | "warning" | "danger" | "info" {
  if (status === "connected") return "success";
  if (status === "warming_up") return "warning";
  if (status === "warmup_failed" || status === "login_failed") return "danger";
  return "info";
}

function formatDate(value: string | null): string {
  if (!value) return "-";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function buildNowLabel(): string {
  return new Date().toLocaleTimeString("zh-CN", { hour12: false });
}

function persistLogs(): void {
  window.localStorage.setItem(LOG_STORAGE_KEY, JSON.stringify(logEntries.value.slice(-150)));
}

function pushLog(message: string, level: WarmupLogEntry["level"] = "info"): void {
  logEntries.value = [
    ...logEntries.value,
    {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      time: buildNowLabel(),
      level,
      message,
    },
  ].slice(-150);
  persistLogs();
}

function clearLogs(): void {
  logEntries.value = [];
  window.localStorage.removeItem(LOG_STORAGE_KEY);
}

function clearActionLogs(): void {
  actionLogs.value = [];
}

function formatActionTime(value: string): string {
  if (!value) return "--:--:--";
  return new Date(value).toLocaleTimeString("zh-CN", { hour12: false });
}

function actionStatusClass(status: WarmupActionLogEntry["status"]): string {
  if (status === "SUCCESS") return "text-emerald-300";
  if (status === "FAILED") return "text-rose-300";
  return "text-amber-300";
}

function actionStatusLabel(status: WarmupActionLogEntry["status"]): string {
  if (status === "SUCCESS") return "成功";
  if (status === "FAILED") return "失败";
  return "进行中";
}

function actionTypeLabel(actionType: string): string {
  return actionTypeLabels[actionType] || "账号动作";
}

function actionMessageLabel(message: string): string {
  return message
    .replace(/\s*selector=[^\s，。]+/g, "")
    .replace(/\s*offset=\d+/g, "")
    .replace(/\s*key=[^\s，。]+/g, "")
    .replace(/WebSocket/g, "实时连接")
    .replace(/Playwright/g, "自动化引擎")
    .replace(/SUCCESS/g, "成功")
    .replace(/FAILED/g, "失败")
    .replace(/RETRY/g, "进行中")
    .replace(/Action/g, "动作")
    .trim();
}

function buildActionLogWsUrl(): string {
  const backendOrigin = import.meta.env.VITE_BACKEND_ORIGIN || window.location.origin;
  const url = new URL("/api/v1/ws/logs/warmup-dashboard", backendOrigin);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.toString();
}

function connectActionLogSocket(): void {
  const activeSocketStates: number[] = [WebSocket.OPEN, WebSocket.CONNECTING];
  if (actionLogSocket && activeSocketStates.includes(actionLogSocket.readyState)) {
    return;
  }

  actionLogSocket = new WebSocket(buildActionLogWsUrl());
  actionLogSocket.onopen = () => {
    wsConnected.value = true;
    actionLogSocket?.send("ready");
  };
  actionLogSocket.onmessage = (event) => {
    const payload = parseActionLog(event.data);
    if (!payload) return;
    actionLogs.value = [...actionLogs.value, payload].slice(-MAX_ACTION_LOGS);
    void nextTick(() => {
      const panel = actionLogPanelRef.value;
      if (panel) panel.scrollTop = panel.scrollHeight;
    });
  };
  actionLogSocket.onclose = () => {
    wsConnected.value = false;
    scheduleActionLogReconnect();
  };
  actionLogSocket.onerror = () => {
    wsConnected.value = false;
    actionLogSocket?.close();
  };
}

function scheduleActionLogReconnect(): void {
  if (actionLogReconnectTimer !== null) return;
  actionLogReconnectTimer = window.setTimeout(() => {
    actionLogReconnectTimer = null;
    connectActionLogSocket();
  }, 2500);
}

function parseActionLog(rawPayload: unknown): WarmupActionLogEntry | null {
  try {
    const payload = JSON.parse(String(rawPayload)) as Omit<WarmupActionLogEntry, "id">;
    if (!payload.timestamp || !payload.action_type || typeof payload.account_id !== "number") return null;
    return {
      id: `${payload.timestamp}-${payload.account_id}-${payload.action_type}-${Math.random().toString(36).slice(2, 8)}`,
      timestamp: payload.timestamp,
      account_id: payload.account_id,
      action_type: payload.action_type,
      message: payload.message || "",
      status: payload.status || "SUCCESS",
    };
  } catch {
    return null;
  }
}

function syncStatusLogs(items: WarmupStatusItem[]): void {
  const nextStatusMap: Record<number, string> = {};
  for (const item of items) {
    nextStatusMap[item.account_id] = item.auth_status;
    const previous = lastStatusMap.value[item.account_id];
    if (previous && previous !== item.auth_status) {
      pushLog(`${item.display_name || item.account_uid} 状态变更为：${statusLabel(item.auth_status)}`, item.auth_status === "connected" ? "success" : "warning");
    }
  }
  lastStatusMap.value = nextStatusMap;
}

async function loadWarmupStatus(): Promise<void> {
  accountsLoading.value = true;
  try {
    const response = await apiFetch("/api/v1/warmup/status");
    const payload = (await response.json().catch(() => null)) as WarmupStatusResponse | null;
    if (!response.ok || !payload) throw new Error("加载养号状态失败");

    accounts.value = payload.items;
    runningAccountIds.value = payload.running_account_ids;
    syncStatusLogs(payload.items);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载养号状态失败");
  } finally {
    accountsLoading.value = false;
  }
}

async function refreshAll(): Promise<void> {
  await loadWarmupStatus();
  pushLog("已手动刷新养号状态面板");
}

async function startWarmup(): Promise<void> {
  if (!selectedAccounts.value.length) {
    ElMessage.warning("请先选择至少一个账号");
    return;
  }
  if (form.watchSecondsMin > form.watchSecondsMax) {
    ElMessage.warning("最短观看秒数不能大于最长观看秒数");
    return;
  }

  submitting.value = true;
  try {
    const requestBody = JSON.stringify({
      account_ids: selectedAccounts.value,
      video_count: form.videoCount,
      max_concurrent: form.maxConcurrent,
      watch_seconds_min: form.watchSecondsMin,
      watch_seconds_max: form.watchSecondsMax,
      auto_append_zone: form.autoAppendZone,
      search_keywords: form.searchKeywords
        .replace(/，/g, ",")
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      like_rate: form.likeRate,
      comment_rate: form.commentRate,
      follow_rate: form.followRate,
      comment_corpus: form.commentCorpus
        .split(/\r?\n/g)
        .map((item) => item.trim())
        .filter(Boolean),
    });

    const response = await apiFetch("/api/v1/warmup/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: requestBody,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "启动自动养号失败");

    pushLog(
      `已下发养号计划：${selectedAccounts.value.length} 个账号，最大并发 ${form.maxConcurrent}，刷 ${form.videoCount} 条，观看 ${form.watchSecondsMin}-${form.watchSecondsMax} 秒。`,
      "success",
    );
    if (form.searchKeywords.trim()) {
      pushLog(
        `${form.autoAppendZone ? "已启用账号防区自动拼接" : "已启用纯关键词搜索"}：${form.searchKeywords.trim()}`,
      );
    }
    ElMessage.success(payload.message || "自动养号已启动");
    activeTab.value = "logs";
    await loadWarmupStatus();
  } catch (error) {
    pushLog(error instanceof Error ? error.message : "启动自动养号失败", "warning");
    ElMessage.error(error instanceof Error ? error.message : "启动自动养号失败");
  } finally {
    submitting.value = false;
  }
}

onMounted(async () => {
  const cachedLogs = window.localStorage.getItem(LOG_STORAGE_KEY);
  if (cachedLogs) {
    try {
      logEntries.value = JSON.parse(cachedLogs) as WarmupLogEntry[];
    } catch {
      logEntries.value = [];
    }
  }

  await loadWarmupStatus();
  connectActionLogSocket();
  statusTimer.value = window.setInterval(() => {
    void loadWarmupStatus();
  }, 10000);
});

onUnmounted(() => {
  if (statusTimer.value) window.clearInterval(statusTimer.value);
  if (actionLogReconnectTimer !== null) window.clearTimeout(actionLogReconnectTimer);
  actionLogSocket?.close();
  actionLogSocket = null;
});
</script>

