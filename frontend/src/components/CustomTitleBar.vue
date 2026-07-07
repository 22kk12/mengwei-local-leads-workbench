<template>
  <header class="desktop-titlebar flex h-12 items-stretch border-b border-gray-200 bg-white/92 backdrop-blur-sm">
    <div data-tauri-drag-region class="flex min-w-0 flex-1 items-center gap-3 px-4">
      <div
        class="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-blue-600 to-cyan-500 text-sm font-semibold text-white shadow-sm"
      >
        梦
      </div>
      <div data-tauri-drag-region class="min-w-0">
        <p class="truncate text-sm font-semibold text-gray-900">梦未同城增长工作台</p>
        <p class="truncate text-xs text-gray-500">{{ subtitle }}</p>
      </div>
      <span
        data-tauri-drag-region
        class="hidden rounded-full bg-blue-50 px-3 py-1 text-xs text-blue-600 md:inline-flex"
      >
        {{ desktopShellState.backendOnline ? "本地服务运行中" : "本地服务启动中" }}
      </span>
    </div>

    <div class="flex items-stretch">
      <button
        type="button"
        class="titlebar-action"
        aria-label="最小化窗口"
        title="最小化"
        @click="minimizeWindow"
      >
        <el-icon><Minus /></el-icon>
      </button>
      <button
        type="button"
        class="titlebar-action"
        :aria-label="isMaximized ? '还原窗口' : '最大化窗口'"
        :title="isMaximized ? '还原' : '最大化'"
        @click="toggleWindowSize"
      >
        <el-icon><component :is="isMaximized ? CopyDocument : FullScreen" /></el-icon>
      </button>
      <button
        type="button"
        class="titlebar-action titlebar-action-danger"
        aria-label="关闭窗口"
        title="关闭"
        @click="closeWindow"
      >
        <el-icon><Close /></el-icon>
      </button>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { useRoute } from "vue-router";
import { Close, CopyDocument, FullScreen, Minus } from "@element-plus/icons-vue";
import { getCurrentWindow } from "@tauri-apps/api/window";

import { desktopShellState } from "../desktop/runtime";

const route = useRoute();
const appWindow = getCurrentWindow();
const isMaximized = ref(false);
let unlistenResize: (() => void | Promise<void>) | null = null;

const subtitle = computed(() => String(route.meta.title || "RPA 内容分发与 SEO 优化工作台"));

async function refreshWindowState(): Promise<void> {
  try {
    isMaximized.value = await appWindow.isMaximized();
  } catch {
    isMaximized.value = false;
  }
}

async function minimizeWindow(): Promise<void> {
  try {
    await appWindow.minimize();
  } catch {
    // Ignore desktop shell errors to keep the UI responsive in browser mode.
  }
}

async function toggleWindowSize(): Promise<void> {
  try {
    await appWindow.toggleMaximize();
    await refreshWindowState();
  } catch {
    // Ignore desktop shell errors to keep the UI responsive in browser mode.
  }
}

async function closeWindow(): Promise<void> {
  try {
    await appWindow.close();
  } catch {
    // Ignore desktop shell errors to keep the UI responsive in browser mode.
  }
}

onMounted(() => {
  void refreshWindowState();
  void appWindow.onResized(() => {
    void refreshWindowState();
  }).then((unlisten) => {
    unlistenResize = unlisten;
  });
});

onUnmounted(() => {
  void unlistenResize?.();
  unlistenResize = null;
});
</script>

<style scoped>
.desktop-titlebar {
  box-shadow: 0 6px 16px rgba(15, 23, 42, 0.04);
}

.titlebar-action {
  display: inline-flex;
  width: 46px;
  align-items: center;
  justify-content: center;
  color: #475569;
  transition:
    background-color 0.18s ease,
    color 0.18s ease;
}

.titlebar-action:hover {
  background: rgba(59, 130, 246, 0.08);
  color: #1d4ed8;
}

.titlebar-action-danger:hover {
  background: #ef4444;
  color: #ffffff;
}
</style>
