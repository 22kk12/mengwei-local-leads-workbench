<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!border-gray-200">
      <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">激活码列表</h2>
          <p class="mt-2 text-sm text-gray-500">查看所有激活码、角色、到期时间和设备绑定状态，支持冻结、解冻与顺延。</p>
        </div>
        <div class="flex items-center gap-3">
          <el-button plain @click="loadLicenses">刷新列表</el-button>
        </div>
      </div>
    </el-card>

    <el-row :gutter="16">
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!border-gray-200">
          <el-statistic title="激活码总数" :value="stats.total" />
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!border-gray-200">
          <el-statistic title="生效中" :value="stats.active" />
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!border-gray-200">
          <el-statistic title="已过期 / 已冻结" :value="stats.locked" />
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="!border-gray-200">
      <div class="grid gap-4 lg:grid-cols-[1fr_220px_160px]">
        <el-input v-model="filters.keyword" placeholder="按客户名称搜索" clearable @input="applyFilters" />
        <el-select v-model="filters.status" placeholder="按状态筛选" clearable @change="applyFilters">
          <el-option label="未激活" value="unused" />
          <el-option label="生效中" value="active" />
          <el-option label="已过期" value="expired" />
          <el-option label="已冻结" value="frozen" />
        </el-select>
        <el-select v-model="filters.role" placeholder="按角色筛选" clearable @change="applyFilters">
          <el-option label="客户" value="client" />
          <el-option label="管理员" value="admin" />
        </el-select>
      </div>

      <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
        <el-table v-loading="loading" :data="filteredLicenses" height="620" empty-text="暂无激活码数据">
          <el-table-column prop="customer_name" label="客户名称" min-width="180" />
          <el-table-column prop="code" label="激活码" min-width="200" />
          <el-table-column prop="role" label="角色" width="120">
            <template #default="{ row }">
              <el-tag :type="row.role === 'admin' ? 'danger' : 'info'" round>{{ row.role === "admin" ? "管理员" : "客户" }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="plan_name" label="套餐" min-width="140">
            <template #default="{ row }">{{ row.plan_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expires_at" label="到期时间" min-width="180">
            <template #default="{ row }">{{ formatDateTime(row.expires_at) }}</template>
          </el-table-column>
          <el-table-column prop="status" label="状态" width="120">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" round>{{ statusText(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="设备绑定" min-width="220">
            <template #default="{ row }">
              {{ boundDeviceText(row.bound_devices) }}
            </template>
          </el-table-column>
          <el-table-column label="操作" min-width="240" fixed="right">
            <template #default="{ row }">
              <div class="flex flex-wrap gap-2">
                <el-button size="small" plain @click="copyCode(row.code)">复制</el-button>
                <el-button
                  v-if="row.status !== 'frozen'"
                  size="small"
                  type="danger"
                  plain
                  @click="changeStatus(row.id, 'frozen')"
                >
                  冻结
                </el-button>
                <el-button
                  v-else
                  size="small"
                  type="success"
                  plain
                  @click="changeStatus(row.id, 'active')"
                >
                  解冻
                </el-button>
                <el-button size="small" type="primary" plain @click="extendLicense(row)">顺延 30 天</el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";

interface LicenseBoundDevice {
  device_fingerprint: string;
  device_name?: string | null;
}

interface LicenseRow {
  id: number;
  code: string;
  customer_name: string;
  plan_name?: string | null;
  role: string;
  status: string;
  expires_at?: string | null;
  max_devices: number;
  bound_device_count: number;
  bound_devices: LicenseBoundDevice[];
}

const loading = ref(false);
const licenses = ref<LicenseRow[]>([]);
const filters = reactive({
  keyword: "",
  status: "",
  role: "",
});

const filteredLicenses = computed(() =>
  licenses.value.filter((item) => {
    const keyword = filters.keyword.trim().toLowerCase();
    const matchKeyword = !keyword || item.customer_name.toLowerCase().includes(keyword);
    const matchStatus = !filters.status || item.status === filters.status;
    const matchRole = !filters.role || item.role === filters.role;
    return matchKeyword && matchStatus && matchRole;
  }),
);

const stats = computed(() => ({
  total: licenses.value.length,
  active: licenses.value.filter((item) => item.status === "active").length,
  locked: licenses.value.filter((item) => item.status === "expired" || item.status === "frozen").length,
}));

onMounted(() => {
  void loadLicenses();
});

function applyFilters(): void {
  // Computed list reacts automatically. This function exists only to make event intent explicit.
}

async function loadLicenses(): Promise<void> {
  loading.value = true;
  try {
    const response = await fetch("/api/v1/licenses");
    const payload = (await response.json().catch(() => [])) as LicenseRow[] | { detail?: string };
    if (!response.ok) {
      throw new Error("detail" in payload && payload.detail ? payload.detail : "加载激活码失败");
    }
    licenses.value = Array.isArray(payload) ? payload : [];
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载激活码失败");
  } finally {
    loading.value = false;
  }
}

async function changeStatus(licenseId: number, nextStatus: string): Promise<void> {
  try {
    const response = await fetch(`/api/v1/licenses/${licenseId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: nextStatus }),
    });
    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      throw new Error(typeof payload.detail === "string" ? payload.detail : "更新激活码状态失败");
    }
    ElMessage.success(nextStatus === "frozen" ? "激活码已冻结" : "激活码已解冻");
    await loadLicenses();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "更新激活码状态失败");
  }
}

async function extendLicense(row: LicenseRow): Promise<void> {
  try {
    const base = row.expires_at ? new Date(row.expires_at) : new Date();
    const next = new Date(base.getTime());
    next.setDate(next.getDate() + 30);
    const response = await fetch(`/api/v1/licenses/${row.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expires_at: next.toISOString() }),
    });
    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      throw new Error(typeof payload.detail === "string" ? payload.detail : "顺延有效期失败");
    }
    ElMessage.success("已顺延 30 天");
    await loadLicenses();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "顺延有效期失败");
  }
}

async function copyCode(code: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(code);
    ElMessage.success("激活码已复制");
  } catch {
    ElMessage.warning("当前环境无法自动复制，请手动复制");
  }
}

function formatDateTime(value?: string | null): string {
  if (!value) {
    return "长期有效";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return date.toLocaleString("zh-CN", { hour12: false });
}

function statusText(status: string): string {
  switch (status) {
    case "active":
      return "生效中";
    case "expired":
      return "已过期";
    case "frozen":
      return "已冻结";
    default:
      return "未激活";
  }
}

function statusTagType(status: string): "success" | "warning" | "danger" | "info" {
  switch (status) {
    case "active":
      return "success";
    case "expired":
      return "warning";
    case "frozen":
      return "danger";
    default:
      return "info";
  }
}

function boundDeviceText(devices: LicenseBoundDevice[]): string {
  if (!devices.length) {
    return "未绑定设备";
  }
  return devices.map((item) => item.device_name || item.device_fingerprint).join("、");
}
</script>
