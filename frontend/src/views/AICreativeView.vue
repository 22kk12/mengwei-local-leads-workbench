<template>
  <div class="space-y-6">
    <section class="rounded-lg bg-white p-6 shadow-sm">
      <h2 class="text-2xl font-semibold text-gray-900">AI 创意中心</h2>
      <p class="mt-2 text-sm leading-6 text-gray-600">
        这里接入的是同城私有化算力，可用于深度拓词、文案生成和后续内容创作。
      </p>
    </section>

    <section class="rounded-lg bg-white p-6 shadow-sm">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="AI 拓词" name="tuoci">
          <div class="space-y-5">
            <div class="flex flex-col gap-3 lg:flex-row">
              <el-input
                v-model="tuociKeyword"
                size="large"
                placeholder="请输入产品或核心词，例如：婚庆现场布置"
                @keyup.enter="startGeneration('tuoci')"
              />
              <el-button
                type="primary"
                size="large"
                class="!w-44"
                :loading="isLoading && currentTaskType === 'tuoci'"
                @click="startGeneration('tuoci')"
              >
                AI 拓词
              </el-button>
            </div>

            <el-alert
              v-if="isLoading && currentTaskType === 'tuoci'"
              type="info"
              :closable="false"
              show-icon
              title="AI 行业大模型正在为您深度拓词..."
            />

            <div v-if="tuociMatrixSections.length" class="grid gap-4 xl:grid-cols-5">
              <el-card
                v-for="section in tuociMatrixSections"
                :key="section.key"
                shadow="never"
                class="!border-gray-200"
              >
                <div class="mb-4 flex items-center justify-between gap-3">
                  <h3 class="text-base font-semibold text-gray-900">{{ section.label }}</h3>
                  <el-tag type="info" round>{{ section.items.length }} 条</el-tag>
                </div>
                <div class="flex flex-wrap gap-2">
                  <el-tag v-for="item in section.items" :key="item" effect="plain" round>{{ item }}</el-tag>
                </div>
              </el-card>
            </div>

            <el-card v-else shadow="never" class="!border-gray-200">
              <el-empty description="暂无拓词结果" :image-size="82" />
            </el-card>
          </div>
        </el-tab-pane>

        <el-tab-pane label="AI 文案" name="wenan">
          <div class="space-y-5">
            <div class="flex flex-col gap-3 lg:flex-row">
              <el-input
                v-model="copyKeyword"
                size="large"
                placeholder="请输入文案主题，例如：南京婚庆布置"
                @keyup.enter="startGeneration('wenan')"
              />
              <el-button
                type="primary"
                size="large"
                class="!w-44"
                :loading="isLoading && currentTaskType === 'wenan'"
                @click="startGeneration('wenan')"
              >
                生成文案
              </el-button>
            </div>

            <div class="rounded-lg border border-gray-200 bg-white p-4">
              <div class="mb-3 flex items-center justify-between">
                <h3 class="text-base font-semibold text-gray-900">文案流式输出</h3>
                <span class="text-sm text-gray-500">
                  {{ isLoading && currentTaskType === "wenan" ? "同城私有化算力正在生成业务文案..." : "等待生成" }}
                </span>
              </div>
              <el-input
                v-model="generatedText"
                type="textarea"
                :rows="18"
                resize="none"
                readonly
                placeholder="点击上方按钮后，这里会实时展示文案生成结果。"
              />
            </div>
          </div>
        </el-tab-pane>

        <el-tab-pane label="AI 配图" name="peitu">
          <div class="rounded-lg border border-dashed border-gray-200 bg-gray-50 p-8 text-sm leading-6 text-gray-500">
            这里预留给后续的封面图、活动图和同城视觉素材生成能力。
          </div>
        </el-tab-pane>
      </el-tabs>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";
import { ElMessage } from "element-plus";
import { apiFetch } from "../utils/api";

type TaskType = "tuoci" | "wenan";
type MatrixKey = "scene" | "subject" | "suffix" | "advantage" | "call_to_action";
type MatrixResult = Partial<Record<MatrixKey, string[]>>;

const matrixLabels: Array<{ key: MatrixKey; label: string }> = [
  { key: "scene", label: "开头-场景" },
  { key: "subject", label: "开头-主词" },
  { key: "suffix", label: "开头-尾词" },
  { key: "advantage", label: "中部-讲优势" },
  { key: "call_to_action", label: "尾部-互动语" },
];

const activeTab = ref<"tuoci" | "wenan" | "peitu">("tuoci");
const tuociKeyword = ref("");
const copyKeyword = ref("");
const generatedText = ref("");
const parsedTuociMatrix = ref<MatrixResult | null>(null);
const isLoading = ref(false);
const currentTaskType = ref<TaskType>("tuoci");

const tuociMatrixSections = computed(() =>
  parsedTuociMatrix.value
    ? matrixLabels.map((section) => ({
        ...section,
        items: parsedTuociMatrix.value?.[section.key] || [],
      }))
    : [],
);

function parseEventBlock(rawEvent: string): { event: string; data: string } | null {
  const normalized = rawEvent.trim();
  if (!normalized) return null;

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

function extractJsonText(rawText: string): string {
  const trimmed = rawText.trim();
  const fenced = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/i);
  if (fenced?.[1]) return fenced[1].trim();
  const start = trimmed.indexOf("{");
  const end = trimmed.lastIndexOf("}");
  if (start !== -1 && end !== -1 && end > start) {
    return trimmed.slice(start, end + 1);
  }
  return trimmed;
}

function parseMatrixResult(rawText: string): MatrixResult {
  const parsed = JSON.parse(extractJsonText(rawText)) as Record<string, unknown>;
  const result: MatrixResult = {};

  for (const { key } of matrixLabels) {
    const rawItems = parsed[key];
    if (!Array.isArray(rawItems)) {
      throw new Error("AI 生成格式异常，请重试");
    }
    result[key] = rawItems.map((item) => String(item).trim()).filter(Boolean);
  }

  return result;
}

function finalizeTuociResult(): void {
  try {
    parsedTuociMatrix.value = parseMatrixResult(generatedText.value);
  } catch {
    parsedTuociMatrix.value = null;
    ElMessage.warning("AI 生成格式异常，请重试");
  }
}

async function startGeneration(taskType: TaskType): Promise<void> {
  const keyword = taskType === "tuoci" ? tuociKeyword.value.trim() : copyKeyword.value.trim();
  if (!keyword) {
    ElMessage.warning(taskType === "tuoci" ? "请先输入拓词关键词" : "请先输入文案主题");
    return;
  }

  isLoading.value = true;
  currentTaskType.value = taskType;
  generatedText.value = "";
  parsedTuociMatrix.value = null;
  activeTab.value = taskType;

  try {
    const response = await apiFetch("/api/v1/ai/generate_stream", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify({
        keyword,
        task_type: taskType,
      }),
    });

    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(typeof payload.detail === "string" ? payload.detail : "同城算力节点繁忙，请重试");
    }

    if (!response.body) {
      throw new Error("当前运行环境不支持流式输出，请更换环境后重试。");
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
          let payload: { content?: string; message?: string } = {};

          try {
            payload = JSON.parse(parsed.data) as { content?: string; message?: string };
          } catch {
            payload = { content: parsed.data };
          }

          if (parsed.event === "error") {
            throw new Error(payload.message || "同城算力节点繁忙，请重试");
          }

          if (parsed.event === "done") {
            if (taskType === "tuoci") finalizeTuociResult();
            ElMessage.success(taskType === "tuoci" ? "行业拓词已完成" : "业务文案已生成");
            await reader.cancel();
            return;
          }

          if (payload.content) generatedText.value += payload.content;
        }

        boundary = buffer.indexOf("\n\n");
      }

      if (done) break;
    }

    if (taskType === "tuoci") finalizeTuociResult();
  } catch (error) {
    const message = error instanceof Error ? error.message : "同城算力节点繁忙，请重试";
    ElMessage.error(message || "同城算力节点繁忙，请重试");
  } finally {
    isLoading.value = false;
  }
}
</script>
