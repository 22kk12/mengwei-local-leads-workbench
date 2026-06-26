<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <p class="text-xs font-semibold tracking-[0.24em] text-blue-600">V1 PAID TRIAL GATE</p>
          <h2 class="mt-2 text-2xl font-semibold text-gray-900">{{ t.title }}</h2>
          <p class="mt-3 max-w-3xl text-sm leading-6 text-gray-600">{{ t.subtitle }}</p>
        </div>
        <div class="flex flex-wrap gap-3">
          <el-button :loading="loading" @click="loadGate">{{ t.reload }}</el-button>
          <el-button type="primary" :loading="briefLoading" @click="generateBossBrief">
            {{ t.generateBrief }}
          </el-button>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="grid gap-4 lg:grid-cols-[260px,1fr]">
        <div class="rounded-xl border p-5" :class="scoreCardClass">
          <p class="text-sm text-gray-600">{{ t.totalScore }}</p>
          <div class="mt-3 flex items-end gap-2">
            <span class="text-5xl font-semibold text-gray-900">{{ gate.score }}</span>
            <span class="pb-2 text-sm text-gray-500">/ 100</span>
          </div>
          <el-tag class="mt-4" :type="statusTagType" round>{{ statusLabel }}</el-tag>
        </div>
        <div class="rounded-xl border border-gray-100 bg-gray-50 p-5">
          <p class="text-sm font-semibold text-gray-900">{{ t.conclusion }}</p>
          <p class="mt-3 text-base leading-7 text-gray-700">
            {{ gate.conclusion || t.loadingGate }}
          </p>
          <div class="mt-4 grid gap-3 md:grid-cols-4">
            <MetricBox :label="t.blockers" :value="gate.blockers.length" tone="red" />
            <MetricBox :label="t.warnings" :value="gate.warnings.length" tone="amber" />
            <MetricBox :label="t.passed" :value="gate.passed_items.length" tone="green" />
            <MetricBox :label="t.actions" :value="gate.next_actions.length" tone="blue" />
          </div>
        </div>
      </div>
    </el-card>

    <div class="grid gap-6 xl:grid-cols-3">
      <CheckPanel :title="t.blockerTitle" :empty="t.noBlockers" :items="gate.blockers" />
      <CheckPanel :title="t.warningTitle" :empty="t.noWarnings" :items="gate.warnings" />
      <CheckPanel :title="t.passedTitle" :empty="t.noPassed" :items="gate.passed_items" />
    </div>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h3 class="text-lg font-semibold text-gray-900">{{ t.actionTitle }}</h3>
          <p class="mt-2 text-sm text-gray-500">{{ t.actionHint }}</p>
        </div>
        <el-tag type="info" round>{{ t.reportTime }}{{ formattedReportTime }}</el-tag>
      </div>
      <ol class="mt-4 space-y-2">
        <li
          v-for="(action, index) in gate.next_actions"
          :key="`${index}-${action}`"
          class="rounded-lg border border-gray-100 bg-gray-50 px-4 py-3 text-sm leading-6 text-gray-700"
        >
          {{ index + 1 }}. {{ action }}
        </li>
      </ol>
      <el-empty v-if="!gate.next_actions.length" :description="t.noActions" :image-size="72" />
    </el-card>

    <el-card v-if="bossBrief.markdown" shadow="never" class="!rounded-xl !border-blue-100 !bg-blue-50">
      <div class="mb-3 flex items-center justify-between gap-3">
        <h3 class="text-lg font-semibold text-gray-900">{{ t.bossBrief }}</h3>
        <el-tag type="primary" round>{{ t.suggestedTrial }}{{ bossBrief.suggested_trial_customers }}</el-tag>
      </div>
      <pre class="whitespace-pre-wrap rounded-lg bg-white p-4 text-sm leading-7 text-gray-700">{{ bossBrief.markdown }}</pre>
    </el-card>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 class="text-lg font-semibold text-gray-900">{{ t.reportPreview }}</h3>
          <p class="mt-2 text-sm text-gray-500">{{ t.reportHint }}</p>
        </div>
        <el-segmented v-model="selectedReport" :options="reportOptions" @change="loadReport" />
      </div>
      <pre class="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-lg bg-gray-950 p-4 text-sm leading-7 text-gray-100">{{ reportMarkdown || t.chooseReport }}</pre>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";

import { getJson } from "../utils/api";

type GateItem = {
  key: string;
  label: string;
  status: string;
  severity: string;
  category: string;
  message: string;
  penalty: number;
};

type V1GateResponse = {
  ready: boolean;
  score: number;
  conclusion: string;
  level: string;
  blockers: GateItem[];
  warnings: GateItem[];
  passed_items: GateItem[];
  report_time: string;
  next_actions: string[];
};

type BossBrief = {
  score: number;
  stability_score: number;
  account_health_score: number;
  content_quality_score: number;
  suggested_trial_customers: number;
  markdown: string;
};

const t = {
  title: "\u0056\u0031 \u5546\u7528\u51c6\u5165\u4e2d\u5fc3",
  subtitle: "\u8fd9\u91cc\u4e0d\u505a\u82b1\u6d3b\uff0c\u53ea\u5224\u65ad\u4eca\u5929\u80fd\u4e0d\u80fd\u63a5\u5355\u3001\u54ea\u4e9b\u5730\u65b9\u4e0d\u8fbe\u6807\u3001\u662f\u5426\u53ef\u4ee5\u5f00\u59cb\u6536\u8d39\u8bd5\u8dd1\u3002",
  reload: "\u91cd\u65b0\u68c0\u67e5",
  generateBrief: "\u4e00\u952e\u751f\u6210\u8001\u677f\u6c47\u62a5",
  totalScore: "\u603b\u4f53\u8bc4\u5206",
  conclusion: "\u5f53\u524d\u7ed3\u8bba",
  loadingGate: "\u6b63\u5728\u8bfb\u53d6\u5546\u7528\u51c6\u5165\u7ed3\u679c...",
  blockers: "\u7ea2\u706f\u963b\u65ad",
  warnings: "\u9ec4\u706f\u63d0\u9192",
  passed: "\u7eff\u706f\u901a\u8fc7",
  actions: "\u4e0b\u4e00\u6b65\u52a8\u4f5c",
  blockerTitle: "\u7ea2\u706f\u963b\u65ad\u9879",
  warningTitle: "\u9ec4\u706f\u63d0\u9192",
  passedTitle: "\u7eff\u706f\u901a\u8fc7",
  noBlockers: "\u6682\u65e0\u7ea2\u706f\u963b\u65ad",
  noWarnings: "\u6682\u65e0\u9ec4\u706f\u63d0\u9192",
  noPassed: "\u6682\u65e0\u901a\u8fc7\u9879",
  actionTitle: "\u5efa\u8bae\u52a8\u4f5c",
  actionHint: "\u6309\u987a\u5e8f\u5904\u7406\uff0c\u5148\u7ea2\u706f\uff0c\u518d\u9ec4\u706f\uff0c\u518d\u8dd1 3 \u5929\u8bc1\u636e\u3002",
  reportTime: "\u62a5\u544a\u65f6\u95f4\uff1a",
  noActions: "\u6682\u65e0\u5efa\u8bae\u52a8\u4f5c",
  bossBrief: "\u8001\u677f\u6c47\u62a5",
  suggestedTrial: "\u5efa\u8bae\u8bd5\u70b9\u5ba2\u6237\u6570\uff1a",
  reportPreview: "\u65e5\u62a5\u9884\u89c8",
  reportHint: "\u0044\u0041\u0059\u0031 / \u0044\u0041\u0059\u0032 / \u0044\u0041\u0059\u0033 / \u6c47\u603b\u90fd\u7531\u540c\u4e00\u5957\u771f\u5b9e\u4efb\u52a1\u6570\u636e\u751f\u6210\u3002",
  chooseReport: "\u9009\u62e9\u65e5\u62a5\u540e\u81ea\u52a8\u52a0\u8f7d\u3002",
  paidTrial: "\u53ef\u6536\u8d39\u8bd5\u70b9",
  smallTrial: "\u53ef\u5c0f\u8303\u56f4\u6d4b\u8bd5",
  internalOnly: "\u4ec5\u5185\u90e8\u6d4b\u8bd5",
  blocked: "\u7981\u6b62\u5bf9\u5916",
  readGateFailed: "\u8bfb\u53d6 V1 \u5546\u7528\u51c6\u5165\u5931\u8d25",
  readReportFailed: "\u8bfb\u53d6\u65e5\u62a5\u5931\u8d25",
  briefFailed: "\u751f\u6210\u8001\u677f\u6c47\u62a5\u5931\u8d25",
};

const loading = ref(false);
const briefLoading = ref(false);
const selectedReport = ref("summary");
const reportMarkdown = ref("");

const gate = reactive<V1GateResponse>({
  ready: false,
  score: 0,
  conclusion: "",
  level: "blocked",
  blockers: [],
  warnings: [],
  passed_items: [],
  report_time: "",
  next_actions: [],
});

const bossBrief = reactive<BossBrief>({
  score: 0,
  stability_score: 0,
  account_health_score: 0,
  content_quality_score: 0,
  suggested_trial_customers: 0,
  markdown: "",
});

const reportOptions = [
  { label: "DAY1", value: "day1" },
  { label: "DAY2", value: "day2" },
  { label: "DAY3", value: "day3" },
  { label: "\u6c47\u603b", value: "summary" },
];

const statusLabel = computed(() => {
  if (gate.ready) return t.paidTrial;
  if (gate.score >= 80 && !gate.blockers.length) return t.smallTrial;
  if (gate.score >= 60) return t.internalOnly;
  return t.blocked;
});

const statusTagType = computed((): "success" | "warning" | "danger" => {
  if (gate.ready) return "success";
  if (gate.score >= 60) return "warning";
  return "danger";
});

const scoreCardClass = computed(() => {
  if (gate.ready) return "border-emerald-200 bg-emerald-50";
  if (gate.score >= 60) return "border-amber-200 bg-amber-50";
  return "border-red-200 bg-red-50";
});

const formattedReportTime = computed(() => gate.report_time || "-");

async function loadGate(): Promise<void> {
  loading.value = true;
  try {
    const data = await getJson<V1GateResponse>("/api/v1/system/trial-run/v1-gate", 60000);
    Object.assign(gate, {
      ready: Boolean(data.ready),
      score: Number(data.score || 0),
      conclusion: data.conclusion || "",
      level: data.level || "blocked",
      blockers: data.blockers || [],
      warnings: data.warnings || [],
      passed_items: data.passed_items || [],
      report_time: data.report_time || "",
      next_actions: data.next_actions || [],
    });
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t.readGateFailed);
  } finally {
    loading.value = false;
  }
}

async function loadReport(): Promise<void> {
  try {
    const data = await getJson<{ markdown: string }>(`/api/v1/system/trial-run/report/${selectedReport.value}`, 60000);
    reportMarkdown.value = data.markdown || "";
  } catch (error) {
    reportMarkdown.value = "";
    ElMessage.error(error instanceof Error ? error.message : t.readReportFailed);
  }
}

async function generateBossBrief(): Promise<void> {
  briefLoading.value = true;
  try {
    const data = await getJson<BossBrief>("/api/v1/system/trial-run/boss-brief", 60000);
    Object.assign(bossBrief, data);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : t.briefFailed);
  } finally {
    briefLoading.value = false;
  }
}

const MetricBox = defineComponent({
  props: {
    label: { type: String, required: true },
    value: { type: Number, required: true },
    tone: { type: String, required: true },
  },
  setup(props) {
    const className = computed(() => {
      const map: Record<string, string> = {
        red: "border-red-100 bg-red-50 text-red-700",
        amber: "border-amber-100 bg-amber-50 text-amber-700",
        green: "border-emerald-100 bg-emerald-50 text-emerald-700",
        blue: "border-blue-100 bg-blue-50 text-blue-700",
      };
      return map[props.tone] || map.blue;
    });
    return () =>
      h("div", { class: ["rounded-lg border p-3", className.value] }, [
        h("p", { class: "text-xs opacity-80" }, props.label),
        h("p", { class: "mt-2 text-2xl font-semibold" }, String(props.value)),
      ]);
  },
});

const CheckPanel = defineComponent({
  props: {
    title: { type: String, required: true },
    empty: { type: String, required: true },
    items: { type: Array as () => GateItem[], required: true },
  },
  setup(props) {
    return () =>
      h("div", { class: "rounded-xl border border-gray-200 bg-white p-5" }, [
        h("div", { class: "mb-4 flex items-center justify-between gap-3" }, [
          h("h3", { class: "text-lg font-semibold text-gray-900" }, props.title),
          h("span", { class: "rounded-full bg-gray-100 px-3 py-1 text-xs text-gray-600" }, `${props.items.length}`),
        ]),
        props.items.length
          ? h(
              "div",
              { class: "space-y-3" },
              props.items.map((item) =>
                h("div", { class: "rounded-lg border border-gray-100 bg-gray-50 p-3", key: item.key }, [
                  h("div", { class: "flex items-center justify-between gap-3" }, [
                    h("strong", { class: "text-sm text-gray-900" }, item.label),
                    h("span", { class: "text-xs text-gray-500" }, `-${item.penalty || 0}`),
                  ]),
                  h("p", { class: "mt-2 text-xs leading-5 text-gray-600" }, item.message),
                ]),
              ),
            )
          : h("div", { class: "rounded-lg bg-gray-50 p-6 text-center text-sm text-gray-500" }, props.empty),
      ]);
  },
});

onMounted(async () => {
  await loadGate();
  await loadReport();
});
</script>
