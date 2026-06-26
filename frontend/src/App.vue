<template>
  <div class="flex h-screen flex-col overflow-hidden bg-transparent text-gray-900">
    <CustomTitleBar v-if="desktopShellState.isDesktop" />

    <RouterView v-slot="{ Component }">
      <div class="min-h-0 flex-1 overflow-hidden">
        <component :is="Component" />
      </div>
    </RouterView>

    <GlobalCopilot />

    <transition name="desktop-boot">
      <div
        v-if="desktopShellState.booting"
        class="fixed inset-0 z-[70] flex items-center justify-center bg-white/70 backdrop-blur-sm"
      >
        <div class="matrix-card w-[min(460px,calc(100vw-32px))] p-8 text-center">
          <div class="mx-auto mb-5 h-14 w-14 animate-spin rounded-full border-4 border-gray-200 border-t-blue-500" />
          <p class="mb-3 text-xs tracking-[0.28em] text-blue-600">本地服务</p>
          <h2 class="text-2xl font-semibold text-gray-900">正在启动本地服务</h2>
          <p class="mt-4 text-sm leading-7 text-gray-600">{{ desktopShellState.statusMessage }}</p>
        </div>
      </div>
    </transition>

    <div
      v-if="desktopShellState.startupError"
      class="fixed bottom-5 right-5 z-[71] max-w-md rounded-xl border border-red-200 bg-white px-5 py-4 text-sm text-red-600 shadow-lg"
    >
      <div class="font-semibold">本地服务需要修复</div>
      <p class="mt-2 leading-6">{{ desktopShellState.startupError }}</p>
      <div class="mt-3 flex items-center gap-2">
        <button
          type="button"
          class="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60"
          :disabled="desktopShellState.repairing"
          @click="handleRepairSystemEngine"
        >
          {{ desktopShellState.repairing ? "修复中..." : "一键修复" }}
        </button>
        <span v-if="desktopShellState.lastRepairReport?.log_path" class="text-xs text-red-400">
          日志已保留
        </span>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import CustomTitleBar from "./components/CustomTitleBar.vue";
import GlobalCopilot from "./components/GlobalCopilot.vue";
import { desktopShellState, repairSystemEngine } from "./desktop/runtime";

async function handleRepairSystemEngine(): Promise<void> {
  try {
    await repairSystemEngine();
  } catch (error) {
    desktopShellState.startupError = error instanceof Error ? error.message : "一键修复失败";
  }
}
</script>

<style scoped>
.desktop-boot-enter-active,
.desktop-boot-leave-active {
  transition: opacity 0.2s ease;
}

.desktop-boot-enter-from,
.desktop-boot-leave-to {
  opacity: 0;
}
</style>
