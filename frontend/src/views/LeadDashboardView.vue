<template>
  <div class="space-y-6">
    <section class="rounded-lg bg-white p-6 shadow-sm">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">内容组客服与商机监控</h2>
          <p class="mt-3 text-sm leading-6 text-gray-600">
            仅展示系统判定为中意向与高意向的有效私域线索。桌面版原生报警由后台守护负责，
            当前页面专注于商机筛选、查看与跟进。
          </p>
        </div>
        <el-button :loading="loading" @click="loadLeads">刷新商机</el-button>
      </div>
    </section>

    <section class="grid gap-6 md:grid-cols-3">
      <div class="rounded-lg bg-white p-6 shadow-sm">
        <p class="text-sm text-gray-500">有效私域商机</p>
        <p class="mt-4 text-3xl font-semibold text-gray-900">{{ validLeads.length }}</p>
      </div>
      <div class="rounded-lg bg-white p-6 shadow-sm">
        <p class="text-sm text-gray-500">高意向询价</p>
        <p class="mt-4 text-3xl font-semibold text-blue-600">{{ highIntentCount }}</p>
      </div>
      <div class="rounded-lg bg-white p-6 shadow-sm">
        <p class="text-sm text-gray-500">待跟进商机</p>
        <p class="mt-4 text-3xl font-semibold text-gray-900">{{ unfollowedCount }}</p>
      </div>
    </section>

    <section class="rounded-lg bg-white p-6 shadow-sm">
      <div class="flex flex-wrap gap-3">
        <el-select v-model="filters.intentLevel" clearable placeholder="筛选意向等级" class="!w-48">
          <el-option label="高意向" value="high" />
          <el-option label="中意向" value="medium" />
        </el-select>
        <el-select v-model="filters.followStatus" clearable placeholder="筛选跟进状态" class="!w-48">
          <el-option label="待跟进" value="unfollowed" />
          <el-option label="已跟进" value="followed" />
        </el-select>
      </div>

      <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
        <el-table
          :data="filteredLeads"
          v-loading="loading"
          empty-text="当前还没有可跟进的私域商机"
          :row-class-name="handleRowClassName"
        >
          <el-table-column prop="lead_nickname" label="客户昵称" min-width="180">
            <template #default="{ row }">
              <div class="flex items-center gap-2">
                <span v-if="row.intent_level === 'high'" class="text-base">🚨</span>
                <span class="font-medium text-gray-900">{{ row.lead_nickname }}</span>
              </div>
            </template>
          </el-table-column>

          <el-table-column prop="owner_name" label="归属账号" min-width="140">
            <template #default="{ row }">
              {{ row.owner_name || `账号${row.account_id}` }}
            </template>
          </el-table-column>

          <el-table-column prop="source_platform" label="来源平台" width="120">
            <template #default="{ row }">
              {{ platformLabel(row.source_platform) }}
            </template>
          </el-table-column>

          <el-table-column prop="message_content" label="咨询内容" min-width="320">
            <template #default="{ row }">
              <div class="whitespace-pre-wrap leading-7 text-gray-700">{{ row.message_content }}</div>
            </template>
          </el-table-column>

          <el-table-column prop="intent_level" label="意向等级" width="120">
            <template #default="{ row }">
              <el-tag :type="intentTagType(row.intent_level)" round>{{ intentLabel(row.intent_level) }}</el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="intent_score" label="AI 评分" width="110">
            <template #default="{ row }">
              <span class="font-medium text-gray-700">{{ row.intent_score }}</span>
            </template>
          </el-table-column>

          <el-table-column prop="intent_summary" label="意图摘要" min-width="180" />

          <el-table-column prop="is_followed" label="跟进状态" width="120">
            <template #default="{ row }">
              <el-tag :type="row.is_followed ? 'success' : 'warning'" round>
                {{ row.is_followed ? "已跟进" : "待跟进" }}
              </el-tag>
            </template>
          </el-table-column>

          <el-table-column prop="created_at" label="捕获时间" min-width="180">
            <template #default="{ row }">
              {{ formatDate(row.created_at) }}
            </template>
          </el-table-column>

          <el-table-column label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button
                size="small"
                type="primary"
                :loading="actionLeadId === row.id"
                @click="toggleFollow(row)"
              >
                {{ row.is_followed ? "取消跟进" : "标记跟进" }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";

import { desktopShellState } from "../desktop/runtime";
import { apiFetch } from "../utils/api";

interface LeadRecord {
  id: number;
  account_id: number;
  owner_name: string | null;
  lead_nickname: string;
  source_platform: string;
  message_content: string;
  intent_level: "high" | "medium" | "low";
  intent_score: number;
  intent_summary: string | null;
  is_followed: boolean;
  created_at: string;
}

const loading = ref(false);
const actionLeadId = ref<number | null>(null);
const leads = ref<LeadRecord[]>([]);
const latestSeenId = ref(0);
const notifiedLeadIds = new Set<number>();
let pollTimer: number | null = null;

const filters = reactive({
  intentLevel: "",
  followStatus: "",
});

const validLeads = computed(() => leads.value.filter((lead) => ["high", "medium"].includes(lead.intent_level)));
const highIntentCount = computed(() => validLeads.value.filter((lead) => lead.intent_level === "high").length);
const unfollowedCount = computed(() => validLeads.value.filter((lead) => !lead.is_followed).length);

const filteredLeads = computed(() =>
  validLeads.value.filter((lead) => {
    if (filters.intentLevel && lead.intent_level !== filters.intentLevel) {
      return false;
    }
    if (filters.followStatus === "followed" && !lead.is_followed) {
      return false;
    }
    if (filters.followStatus === "unfollowed" && lead.is_followed) {
      return false;
    }
    return true;
  }),
);

function intentLabel(level: LeadRecord["intent_level"]): string {
  if (level === "high") return "高意向";
  if (level === "medium") return "中意向";
  return "低意向";
}

function intentTagType(level: LeadRecord["intent_level"]): "danger" | "warning" | "info" {
  if (level === "high") return "danger";
  if (level === "medium") return "warning";
  return "info";
}

function platformLabel(platform: string): string {
  if (platform === "douyin") return "抖音";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "视频号网页版";
  if (platform === "xiaohongshu") return "小红书";
  return platform || "未知平台";
}

function formatDate(value: string): string {
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function handleRowClassName({ row }: { row: LeadRecord }): string {
  if (row.intent_level === "high") {
    return "lead-row-high";
  }
  if (row.intent_level === "medium") {
    return "lead-row-medium";
  }
  return "";
}

function mergeLeads(nextLeads: LeadRecord[]): void {
  const leadMap = new Map<number, LeadRecord>();
  for (const lead of leads.value) {
    leadMap.set(lead.id, lead);
  }
  for (const lead of nextLeads) {
    leadMap.set(lead.id, lead);
  }
  leads.value = [...leadMap.values()].sort(
    (left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
  );
  latestSeenId.value = leads.value.reduce((currentMax, lead) => Math.max(currentMax, lead.id), latestSeenId.value);
}

async function loadLeads(): Promise<void> {
  loading.value = true;
  try {
    const response = await apiFetch("/api/v1/leads?limit=100");
    const payload = await response.json().catch(() => []);
    if (!response.ok) {
      throw new Error((payload as { detail?: string }).detail || "获取商机失败");
    }

    leads.value = [...(payload as LeadRecord[])].sort(
      (left, right) => new Date(right.created_at).getTime() - new Date(left.created_at).getTime(),
    );
    latestSeenId.value = leads.value.reduce((currentMax, lead) => Math.max(currentMax, lead.id), 0);
    for (const lead of leads.value) {
      if (lead.intent_level === "high") {
        notifiedLeadIds.add(lead.id);
      }
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "获取商机失败");
  } finally {
    loading.value = false;
  }
}

async function pollLatestHighIntentLeads(): Promise<void> {
  try {
    const response = await apiFetch(`/api/v1/leads/latest?after_id=${latestSeenId.value}&limit=20`);
    const payload = await response.json().catch(() => []);
    if (!response.ok) {
      return;
    }

    const latestLeads = payload as LeadRecord[];
    if (!latestLeads.length) {
      return;
    }

    mergeLeads(latestLeads);
    for (const lead of latestLeads) {
      if (lead.intent_level !== "high" || notifiedLeadIds.has(lead.id)) {
        continue;
      }
      notifiedLeadIds.add(lead.id);
      await notifyHighIntentLead(lead);
    }
  } catch {
    // Keep polling resilient.
  }
}

async function toggleFollow(lead: LeadRecord): Promise<void> {
  actionLeadId.value = lead.id;
  try {
    const response = await apiFetch(`/api/v1/local-leads/${lead.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        is_followed: !lead.is_followed,
        conversion_status: !lead.is_followed ? "followed" : "new",
        followed_up_at: !lead.is_followed ? new Date().toISOString() : null,
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error((payload as { detail?: string }).detail || "更新跟进状态失败");
    }
    ElMessage.success(!lead.is_followed ? "商机已标记为跟进" : "已恢复为待跟进");
    await loadLeads();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "更新跟进状态失败");
  } finally {
    actionLeadId.value = null;
  }
}

async function notifyHighIntentLead(lead: LeadRecord): Promise<void> {
  if (desktopShellState.isDesktop || document.visibilityState === "visible") {
    return;
  }

  const title = "🚨 私域高意向商机";
  const accountLabel = lead.owner_name || `账号${lead.account_id}`;
  const body = `账号[${accountLabel}]收到新询价：${lead.message_content}`;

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

function startPolling(): void {
  if (pollTimer !== null) {
    return;
  }
  pollTimer = window.setInterval(() => {
    void pollLatestHighIntentLeads();
  }, 10000);
}

onMounted(async () => {
  await loadLeads();
  startPolling();
});

onUnmounted(() => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
});
</script>

<style scoped>
:deep(.lead-row-high > td.el-table__cell) {
  background: #eff6ff !important;
}

:deep(.lead-row-medium > td.el-table__cell) {
  background: #fffbeb !important;
}
</style>
