<template>
  <div class="flex h-full min-h-0 overflow-hidden bg-gray-50">
    <aside class="w-64 shrink-0 border-r border-gray-200 bg-white">
      <div class="px-6 py-6">
        <h1 class="text-2xl font-bold text-gray-900">{{ t.appTitle }}</h1>
        <p class="mt-2 text-sm text-gray-500">{{ t.appSubtitle }}</p>
      </div>

      <div class="px-3">
        <el-menu :default-active="activeMenuPath" :default-openeds="defaultOpeneds" class="matrix-sidebar-menu" router>
          <el-sub-menu v-for="group in menuGroups" :key="group.index" :index="group.index">
            <template #title>
              <el-icon class="mr-3 text-base">
                <component :is="group.icon" />
              </el-icon>
              <span>{{ group.label }}</span>
            </template>

            <el-menu-item v-for="item in group.children" :key="item.path" :index="item.path" class="!h-11 !leading-[44px]">
              {{ item.label }}
            </el-menu-item>
          </el-sub-menu>
        </el-menu>
      </div>
    </aside>

    <div class="flex min-w-0 flex-1 flex-col">
      <header class="flex h-14 items-center justify-between border-b border-gray-200 bg-white px-6">
        <div class="flex min-w-0 flex-col">
          <div class="truncate text-sm font-medium text-gray-900">{{ currentTitle }}</div>
          <div v-if="runtimeDetailLabel" class="truncate text-xs text-gray-500">
            {{ runtimeDetailLabel }}
          </div>
        </div>
        <div class="flex items-center gap-3 text-sm text-gray-600">
          <span v-if="currentAuthLabel" class="rounded-full bg-gray-100 px-3 py-1 text-gray-600">
            {{ currentAuthLabel }}
          </span>
          <span class="rounded-full px-3 py-1" :class="systemStatusClass">
            {{ systemStatusText }}
          </span>
          <span class="rounded-full px-3 py-1" :class="backendStatusClass">
            {{ backendStatusText }}
          </span>
          <el-button text type="primary" :loading="checkingVersion" @click="openVersionDialog">检查更新</el-button>
          <el-button text type="primary" @click="openLogoutDialog">{{ t.logout }}</el-button>
        </div>
      </header>

      <main class="min-h-0 flex-1 overflow-auto bg-gray-50 p-6">
        <router-view v-slot="{ Component }">
          <keep-alive>
            <component :is="Component" />
          </keep-alive>
        </router-view>
      </main>
    </div>

    <el-dialog v-model="logoutDialogVisible" width="520px" class="logout-confirm-dialog" :show-close="!loggingOut">
      <template #header>
        <div>
          <p class="text-xs font-semibold tracking-[0.18em] text-gray-400">ACCOUNT SESSION</p>
          <h2 class="mt-2 text-xl font-semibold text-gray-900">退出当前授权</h2>
        </div>
      </template>

      <div class="space-y-4">
        <div class="rounded-2xl border border-amber-100 bg-amber-50 px-4 py-3 text-sm leading-6 text-amber-800">
          退出后会回到激活码页面，需要重新输入激活码才能进入系统。
        </div>
        <div class="rounded-2xl border border-gray-100 bg-gray-50 px-4 py-3 text-sm leading-6 text-gray-600">
          <p>不会删除本地账号、视频任务、POI、日志和客户数据。</p>
          <p class="mt-1">如果只是切换页面或重新扫码账号，不需要退出登录。</p>
        </div>
        <div v-if="currentAuthLabel" class="rounded-2xl border border-gray-100 px-4 py-3">
          <p class="text-xs text-gray-400">当前授权</p>
          <p class="mt-1 text-sm font-medium text-gray-800">{{ currentAuthLabel }}</p>
        </div>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button :disabled="loggingOut" @click="logoutDialogVisible = false">继续使用</el-button>
          <el-button type="danger" :loading="loggingOut" @click="logout">确认退出授权</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="versionDialogVisible" width="560px" class="version-check-dialog">
      <template #header>
        <div>
          <p class="text-xs font-semibold tracking-[0.18em] text-gray-400">VERSION UPDATE</p>
          <h2 class="mt-2 text-xl font-semibold text-gray-900">软件版本更新</h2>
        </div>
      </template>

      <div class="space-y-4">
        <el-alert
          v-if="versionCheckError"
          type="error"
          show-icon
          :closable="false"
          :title="versionCheckError"
        />
        <el-alert
          v-else-if="versionGate?.blocked"
          type="error"
          show-icon
          :closable="false"
          title="当前版本必须升级后使用"
          :description="versionGate.message"
        />
        <el-alert
          v-else-if="versionPolicy"
          type="success"
          show-icon
          :closable="false"
          title="当前版本可继续使用"
          description="如果后台配置了新版下载地址，可以在这里直接打开。"
        />
        <el-alert
          v-else
          type="info"
          show-icon
          :closable="false"
          title="点击下方按钮读取后台版本策略"
        />

        <div class="rounded-2xl border border-gray-100 bg-gray-50 px-4 py-4 text-sm leading-7 text-gray-700">
          <div class="flex justify-between gap-4">
            <span class="text-gray-500">当前客户端版本</span>
            <strong class="text-gray-900">{{ clientVersion }}</strong>
          </div>
          <div class="flex justify-between gap-4">
            <span class="text-gray-500">当前运行环境</span>
            <strong class="text-gray-900">{{ runtimeMode?.version_label || "未读取" }}</strong>
          </div>
          <div class="flex justify-between gap-4">
            <span class="text-gray-500">后台最新版本</span>
            <strong class="text-gray-900">{{ versionPolicy?.current_version || "-" }}</strong>
          </div>
          <div class="flex justify-between gap-4">
            <span class="text-gray-500">最低可用版本</span>
            <strong class="text-gray-900">{{ versionPolicy?.minimum_supported_version || "-" }}</strong>
          </div>
          <div class="flex justify-between gap-4">
            <span class="text-gray-500">强制升级</span>
            <strong :class="versionPolicy?.force_upgrade ? 'text-red-600' : 'text-emerald-600'">
              {{ versionPolicy ? (versionPolicy.force_upgrade ? "是" : "否") : "-" }}
            </strong>
          </div>
        </div>

        <div v-if="versionPolicy?.release_notes" class="rounded-2xl border border-gray-100 px-4 py-3 text-sm leading-6 text-gray-600">
          <p class="mb-1 font-medium text-gray-800">版本说明</p>
          <p class="whitespace-pre-wrap">{{ versionPolicy.release_notes }}</p>
        </div>

        <div v-if="versionPolicy?.download_url" class="rounded-2xl border border-blue-100 bg-blue-50 px-4 py-3 text-sm leading-6 text-blue-700">
          下载地址：{{ versionPolicy.download_url }}
        </div>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button :loading="checkingVersion" @click="checkForUpdates">重新检查</el-button>
          <el-button
            v-if="versionPolicy?.download_url"
            type="primary"
            @click="openDownloadUrl"
          >
            打开下载地址
          </el-button>
          <el-button @click="versionDialogVisible = false">关闭</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import { DataAnalysis, Setting, UserFilled } from "@element-plus/icons-vue";
import { desktopShellState } from "../desktop/runtime";
import { apiFetch } from "../utils/api";
import {
  CLIENT_APP_VERSION,
  clearAuthSession,
  evaluateVersionGate,
  fetchRuntimeMode,
  loadAuthSession,
  type ClientVersionPolicy,
  type RuntimeModeState,
} from "../utils/auth";

const route = useRoute();
const router = useRouter();
const runtimeMode = ref<RuntimeModeState | null>(null);
const logoutDialogVisible = ref(false);
const loggingOut = ref(false);
const versionDialogVisible = ref(false);
const checkingVersion = ref(false);
const versionPolicy = ref<ClientVersionPolicy | null>(null);
const versionCheckError = ref("");

const t = {
  appTitle: "\u540c\u57ce\u589e\u957f\u5de5\u4f5c\u53f0",
  appSubtitle: "\u672c\u5730\u8fd0\u884c\u7684\u540c\u57ce\u77e9\u9635\u63a7\u5236\u53f0",
  growth: "\u540c\u57ce\u589e\u957f\u4e2d\u5fc3",
  seoWorkspace: "SEO \u4e0e\u88c2\u53d8\u5de5\u4f5c\u53f0",
  seoTraining: "SEO\u89d2\u8272\u8bad\u7ec3\u5e93",
  leads: "\u77e9\u9635\u5ba2\u670d\u4e0e\u5546\u673a\u76d1\u63a7",
  assets: "\u77e9\u9635\u8d44\u4ea7\u7ba1\u7406",
  accounts: "\u77e9\u9635\u8d26\u53f7\u7ba1\u7406",
  warmup: "\u81ea\u52a8\u5316\u517b\u53f7\u5f15\u64ce",
  system: "\u7cfb\u7edf\u4e0e\u8c03\u5ea6\u914d\u7f6e",
  config: "\u540c\u57ce\u533a\u57df\u4e0e\u5730\u6807\u5e93",
  settings: "\u7cfb\u7edf\u8bbe\u7f6e",
  dispatch: "\u53d1\u5e03\u8c03\u5ea6\u4e2d\u5fc3",
  v1Readiness: "V1 \u5546\u7528\u51c6\u5165\u4e2d\u5fc3",
  booting: "\u7cfb\u7edf\u542f\u52a8\u4e2d",
  systemOk: "\u7cfb\u7edf\u72b6\u6001\u6b63\u5e38",
  reconnecting: "\u7cfb\u7edf\u5f85\u91cd\u8fde",
  backendBooting: "\u7cfb\u7edf\u5f15\u64ce\u542f\u52a8\u4e2d",
  backendOk: "\u7cfb\u7edf\u5f15\u64ce\u6b63\u5e38",
  backendRepairing: "\u7cfb\u7edf\u5f15\u64ce\u4fee\u590d\u4e2d",
  activated: "\u5df2\u6fc0\u6d3b",
  logout: "\u9000\u51fa\u767b\u5f55",
  console: "\u63a7\u5236\u53f0",
};

const currentSession = computed(() => loadAuthSession());
const menuGroups = computed(() => [
  {
    index: "growth",
    label: t.growth,
    icon: DataAnalysis,
    children: [
      { label: t.seoWorkspace, path: "/fission" },
      { label: t.seoTraining, path: "/seo-training" },
      { label: t.leads, path: "/leads" },
    ],
  },
  {
    index: "assets",
    label: t.assets,
    icon: UserFilled,
    children: [
      { label: t.accounts, path: "/accounts" },
      { label: t.warmup, path: "/warmup" },
    ],
  },
  {
    index: "system",
    label: t.system,
    icon: Setting,
    children: [
      { label: t.config, path: "/config" },
      { label: t.settings, path: "/settings" },
      { label: t.dispatch, path: "/dispatch" },
      { label: t.v1Readiness, path: "/v1-readiness" },
    ],
  },
]);

const defaultOpeneds = computed(() => menuGroups.value.map((group) => group.index));

const currentTitle = computed(() => {
  return String(route.meta.title || t.console);
});
const activeMenuPath = computed(() => String(route.meta.activeMenu || route.path));
const systemStatusText = computed(() => {
  if (desktopShellState.booting) return t.booting;
  return desktopShellState.ready ? t.systemOk : t.reconnecting;
});
const backendStatusText = computed(() => {
  if (desktopShellState.booting && !desktopShellState.backendOnline) return t.backendBooting;
  return desktopShellState.backendOnline ? t.backendOk : t.backendRepairing;
});
const systemStatusClass = computed(() => (desktopShellState.ready ? "bg-blue-50 text-blue-600" : "bg-amber-50 text-amber-600"));
const backendStatusClass = computed(() => (desktopShellState.backendOnline ? "bg-emerald-50 text-emerald-600" : "bg-red-50 text-red-600"));
const currentAuthLabel = computed(() => {
  const mode = runtimeMode.value;
  if (mode) {
    return `${mode.version_type} / ${mode.environment_label} / ${mode.authorization_status}`;
  }
  const session = currentSession.value;
  return session ? `${t.activated}: ${session.principal}` : "";
});
const runtimeDetailLabel = computed(() => runtimeMode.value?.version_label ?? "");
const clientVersion = computed(() => CLIENT_APP_VERSION);
const versionGate = computed(() => (versionPolicy.value ? evaluateVersionGate(versionPolicy.value) : null));

function openLogoutDialog(): void {
  logoutDialogVisible.value = true;
}

async function openVersionDialog(): Promise<void> {
  versionDialogVisible.value = true;
  await checkForUpdates();
}

async function checkForUpdates(): Promise<void> {
  checkingVersion.value = true;
  versionCheckError.value = "";
  try {
    const response = await apiFetch("/api/v1/auth/version-policy?platform=desktop", undefined, 10000);
    const data = (await response.json().catch(() => ({}))) as ClientVersionPolicy;
    if (!response.ok) {
      throw new Error("读取版本策略失败，请稍后重试。");
    }
    versionPolicy.value = data;
    const gate = evaluateVersionGate(data);
    if (gate.blocked) {
      ElMessage.error("当前版本需要升级后使用。");
    } else {
      ElMessage.success("当前版本可继续使用。");
    }
  } catch (error) {
    versionCheckError.value = error instanceof Error ? error.message : "检查更新失败，请稍后重试。";
  } finally {
    checkingVersion.value = false;
  }
}

function openDownloadUrl(): void {
  const url = versionPolicy.value?.download_url;
  if (!url) return;
  window.open(url, "_blank", "noopener,noreferrer");
}

async function logout(): Promise<void> {
  loggingOut.value = true;
  try {
    await apiFetch("/api/v1/auth/logout-local", { method: "POST" }).catch(() => undefined);
    clearAuthSession();
    logoutDialogVisible.value = false;
    await router.push("/login");
  } finally {
    loggingOut.value = false;
  }
}

onMounted(async () => {
  try {
    runtimeMode.value = await fetchRuntimeMode();
  } catch {
    runtimeMode.value = null;
  }
});
</script>

