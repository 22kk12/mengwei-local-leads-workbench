<template>
  <div v-if="shouldShow" class="fixed bottom-6 right-6 z-[9999] flex items-end gap-4">
    <transition name="copilot-panel">
      <section
        v-if="expanded"
        class="flex h-[520px] w-[360px] flex-col overflow-hidden rounded-2xl border border-white/60 bg-white/88 shadow-2xl shadow-slate-200/70 backdrop-blur-xl"
      >
        <header class="border-b border-gray-100 px-4 py-4">
          <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
              <h3 class="text-base font-semibold text-gray-900">梦未智能助手</h3>
              <p class="mt-1 text-xs text-gray-500">会按你当前所在页面，给出最短路径的下一步建议</p>
            </div>
            <el-button circle text @click="expanded = false">
              <el-icon><CloseBold /></el-icon>
            </el-button>
          </div>

          <div class="mt-3 flex flex-wrap gap-2">
            <span class="rounded-full bg-blue-50 px-3 py-1 text-xs text-blue-600">
              当前处于第 {{ currentStepIndex + 1 }} 步
            </span>
            <span class="rounded-full bg-gray-100 px-3 py-1 text-xs text-gray-600">
              {{ currentStep.title }}
            </span>
          </div>
        </header>

        <div class="border-b border-gray-100 px-4 py-3">
          <div class="flex flex-wrap gap-2">
            <el-button
              v-for="shortcut in shortcuts"
              :key="shortcut.label"
              size="small"
              round
              class="!border-blue-100 !bg-blue-50 !text-blue-600"
              @click="useShortcut(shortcut.prompt)"
            >
              <el-icon class="mr-1"><component :is="shortcut.icon" /></el-icon>
              {{ shortcut.label }}
            </el-button>
          </div>
        </div>

        <div ref="messageContainerRef" class="flex-1 space-y-3 overflow-y-auto bg-white/40 px-4 py-4">
          <div
            v-for="message in messages"
            :key="message.id"
            class="flex"
            :class="message.role === 'user' ? 'justify-end' : 'justify-start'"
          >
            <div
              class="max-w-[85%] rounded-2xl px-4 py-3 text-sm leading-7 shadow-sm"
              :class="
                message.role === 'user'
                  ? 'bg-blue-600 text-white'
                  : 'border border-white/70 bg-white/92 text-gray-700'
              "
            >
              <p class="mb-1 text-[11px] font-medium opacity-80">
                {{ message.role === "user" ? "我" : "梦未智能助手" }}
              </p>
              <div class="whitespace-pre-wrap break-words">{{ message.content }}</div>
            </div>
          </div>

          <div v-if="isLoading" class="flex justify-start">
            <div class="rounded-2xl border border-white/70 bg-white/92 px-4 py-3 text-sm text-gray-500 shadow-sm">
              <p class="mb-1 text-[11px] font-medium">梦未智能助手</p>
              <div class="flex items-center gap-1">
                <span class="h-2 w-2 animate-bounce rounded-full bg-blue-500 [animation-delay:-0.2s]" />
                <span class="h-2 w-2 animate-bounce rounded-full bg-blue-500 [animation-delay:-0.1s]" />
                <span class="h-2 w-2 animate-bounce rounded-full bg-blue-500" />
              </div>
            </div>
          </div>
        </div>

        <footer class="border-t border-gray-100 bg-white/75 px-4 py-4">
          <el-input
            v-model="draft"
            type="textarea"
            :rows="3"
            resize="none"
            placeholder="输入你的问题，例如：我现在下一步该做什么"
            @keydown.enter.exact.prevent="handleEnterSend"
          />

          <div class="mt-3 flex items-center justify-between gap-3">
            <span class="text-xs text-gray-500">{{ helperText }}</span>
            <el-button type="primary" :loading="isLoading" @click="sendMessage">
              发送
              <el-icon class="ml-1"><Promotion /></el-icon>
            </el-button>
          </div>
        </footer>
      </section>
    </transition>

    <button
      type="button"
      class="group relative flex h-16 w-16 items-center justify-center rounded-full bg-blue-600 text-white shadow-xl shadow-blue-200 transition hover:scale-[1.03] hover:bg-blue-500"
      @click="expanded = !expanded"
    >
      <span class="absolute inset-0 rounded-full bg-blue-400/35 animate-[copilotPulse_2.8s_ease-in-out_infinite]" />
      <span class="absolute inset-1 rounded-full border border-white/25" />
      <el-icon class="relative z-10 text-[28px]"><ChatDotRound /></el-icon>
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { ChatDotRound, CloseBold, DataAnalysis, MagicStick, Monitor, Promotion } from "@element-plus/icons-vue";

import { resolveWorkflowStepIndex, workflowSteps } from "../constants/workflow";
import { apiFetch } from "../utils/api";

type ChatRole = "user" | "assistant";

interface ChatMessage {
  id: number;
  role: ChatRole;
  content: string;
}

interface ShortcutAction {
  label: string;
  prompt: string;
  icon: object;
}

interface SSEPayload {
  content?: string;
  message?: string;
}

const route = useRoute();
const expanded = ref(false);
const draft = ref("");
const isLoading = ref(false);
const nextMessageId = ref(3);
const messageContainerRef = ref<HTMLElement | null>(null);
const abortController = ref<AbortController | null>(null);
const shouldShow = ref(route.path !== "/login");
const helperText = ref("Shift + Enter 可换行，Enter 直接发送");

const currentStepIndex = computed(() => resolveWorkflowStepIndex(route.path));
const currentStep = computed(() => workflowSteps[currentStepIndex.value]);
const currentRouteTitle = computed(() => String(route.meta.title || currentStep.value.title));

const messages = ref<ChatMessage[]>([
  {
    id: 1,
    role: "assistant",
    content: "我是梦未智能助手。我会结合你当前所在步骤，告诉你最该做的下一步。",
  },
  {
    id: 2,
    role: "assistant",
    content: "你也可以直接问我：现在进行到哪一步、下一步怎么做、当前页面重点看什么。",
  },
]);

const shortcuts = computed<ShortcutAction[]>(() => [
  { label: "下一步干嘛", prompt: `我现在处于${currentStep.value.title}，下一步该怎么做？`, icon: Monitor },
  { label: "帮我拓词", prompt: "帮我围绕当前主营业务生成一批适合同城增长的长尾词。", icon: MagicStick },
  { label: "分析今日线索", prompt: "帮我分析今天新增线索的质量，并告诉我先联系谁。", icon: DataAnalysis },
]);

watch(
  () => route.path,
  (path) => {
    shouldShow.value = path !== "/login";
    helperText.value = `当前处于第 ${currentStepIndex.value + 1} 步，可直接问我下一步怎么做`;
  },
  { immediate: true },
);

watch(
  () => messages.value.length,
  async () => {
    await nextTick();
    if (messageContainerRef.value) {
      messageContainerRef.value.scrollTop = messageContainerRef.value.scrollHeight;
    }
  },
);

onBeforeUnmount(() => {
  abortController.value?.abort();
});

function parseEventBlock(rawEvent: string): { event: string; data: string } | null {
  const normalized = rawEvent.trim();
  if (!normalized) {
    return null;
  }

  let eventName = "message";
  const dataLines: string[] = [];

  for (const line of normalized.split(/\r?\n/g)) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
      continue;
    }
    if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }

  return { event: eventName, data: dataLines.join("\n") };
}

function useShortcut(prompt: string): void {
  draft.value = prompt;
  if (!expanded.value) {
    expanded.value = true;
  }
}

function handleEnterSend(): void {
  if (!isLoading.value) {
    void sendMessage();
  }
}

async function sendMessage(): Promise<void> {
  const prompt = draft.value.trim();
  if (!prompt || isLoading.value) {
    return;
  }

  expanded.value = true;
  helperText.value = "正在连接同城私有化算力...";
  draft.value = "";
  isLoading.value = true;

  const userMessage: ChatMessage = {
    id: nextMessageId.value++,
    role: "user",
    content: prompt,
  };
  const assistantMessage: ChatMessage = {
    id: nextMessageId.value++,
    role: "assistant",
    content: "",
  };

  messages.value.push(userMessage, assistantMessage);

  abortController.value?.abort();
  abortController.value = new AbortController();

  try {
    const response = await apiFetch("/api/v1/copilot/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify({
        prompt,
        messages: messages.value
          .filter((message) => message.id !== assistantMessage.id)
          .slice(-10)
          .map((message) => ({
            role: message.role,
            content: message.content,
          })),
        current_step_title: currentStep.value.title,
        current_step_index: currentStepIndex.value,
        current_route_title: currentRouteTitle.value,
      }),
      signal: abortController.value.signal,
    });

    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(
        typeof payload.detail === "string" ? payload.detail : "同城算力节点繁忙，请重试。",
      );
    }

    if (!response.body) {
      throw new Error("当前环境暂不支持智能副驾流式输出。");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();

      if (value) {
        buffer += decoder.decode(value, { stream: !done });
      } else if (done) {
        buffer += decoder.decode();
      }

      buffer = buffer.replace(/\r\n/g, "\n");

      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const rawEvent = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);

        const parsed = parseEventBlock(rawEvent);
        if (parsed) {
          let payload: SSEPayload = {};

          try {
            payload = JSON.parse(parsed.data) as SSEPayload;
          } catch {
            payload = { content: parsed.data };
          }

          if (parsed.event === "error") {
            throw new Error(payload.message || "同城算力节点繁忙，请重试。");
          }

          if (parsed.event === "done") {
            helperText.value = `当前处于第 ${currentStepIndex.value + 1} 步，随时可以继续追问`;
            await reader.cancel();
            return;
          }

          if (payload.content) {
            assistantMessage.content += payload.content;
          }
        }

        boundary = buffer.indexOf("\n\n");
      }

      if (done) {
        break;
      }
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "同城算力节点繁忙，请重试。";
    assistantMessage.content = message || "同城算力节点繁忙，请重试。";
    helperText.value = "本轮建议未完成，可继续追问";
  } finally {
    isLoading.value = false;
    abortController.value = null;
  }
}
</script>

<style scoped>
.copilot-panel-enter-active,
.copilot-panel-leave-active {
  transition:
    opacity 0.2s ease,
    transform 0.2s ease;
}

.copilot-panel-enter-from,
.copilot-panel-leave-to {
  opacity: 0;
  transform: translateY(12px) translateX(12px);
}

@keyframes copilotPulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 0.24;
  }

  50% {
    transform: scale(1.12);
    opacity: 0.42;
  }
}
</style>
