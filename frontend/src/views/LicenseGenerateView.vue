<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!border-gray-200">
      <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">生成中心</h2>
          <p class="mt-2 text-sm text-gray-500">选择授权角色与时长，快速生成新的激活码，适合给客户或内部管理员发放。</p>
        </div>
        <el-tag type="danger" round>仅管理员可见</el-tag>
      </div>
    </el-card>

    <el-card shadow="never" class="!border-gray-200">
      <el-form label-position="top" class="grid gap-4 lg:grid-cols-2 xl:grid-cols-4">
        <el-form-item label="客户名称" class="!mb-0">
          <el-input v-model="form.customerName" placeholder="例如：本地城市旗舰店客户" />
        </el-form-item>
        <el-form-item label="授权角色" class="!mb-0">
          <el-select v-model="form.role">
            <el-option label="客户" value="client" />
            <el-option label="管理员" value="admin" />
          </el-select>
        </el-form-item>
        <el-form-item label="授权时长" class="!mb-0">
          <el-select v-model="form.durationType">
            <el-option label="按月" value="month" />
            <el-option label="按年" value="year" />
            <el-option label="终身" value="lifetime" />
          </el-select>
        </el-form-item>
        <el-form-item label="数量" class="!mb-0">
          <el-input-number v-model="form.durationValue" :min="1" :max="36" class="!w-full" :disabled="form.durationType === 'lifetime'" />
        </el-form-item>
        <el-form-item label="套餐名称" class="!mb-0 xl:col-span-2">
          <el-input v-model="form.planName" placeholder="例如：年度私有化版 / 内部运维版" />
        </el-form-item>
        <el-form-item label="备注" class="!mb-0 xl:col-span-2">
          <el-input v-model="form.notes" type="textarea" :rows="2" placeholder="例如：内部管理员测试专用" />
        </el-form-item>
      </el-form>

      <div class="mt-5 flex justify-end">
        <el-button type="primary" size="large" :loading="creating" @click="createLicenseCode">生成新码</el-button>
      </div>
    </el-card>

    <el-card v-if="latestLicense" shadow="never" class="!border-blue-200 bg-blue-50/50">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <p class="text-sm font-medium text-blue-600">最近生成</p>
          <h3 class="mt-2 text-2xl font-semibold text-gray-900">{{ latestLicense.code }}</h3>
          <p class="mt-2 text-sm leading-6 text-gray-600">
            客户：{{ latestLicense.customer_name }} ｜ 角色：{{ latestLicense.role === "admin" ? "管理员" : "客户" }} ｜ 到期：{{ formatDateTime(latestLicense.expires_at) }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <el-button plain @click="copyCode(latestLicense.code)">复制激活码</el-button>
          <el-button type="primary" @click="openLicenseList">查看全部激活码</el-button>
        </div>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { reactive, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";

interface CreatedLicense {
  code: string;
  customer_name: string;
  role: string;
  expires_at?: string | null;
}

const router = useRouter();
const creating = ref(false);
const latestLicense = ref<CreatedLicense | null>(null);

const form = reactive({
  customerName: "",
  role: "client",
  durationType: "month",
  durationValue: 1,
  planName: "",
  notes: "",
});

function isCreatedLicense(value: unknown): value is CreatedLicense {
  if (!value || typeof value !== "object") {
    return false;
  }

  const payload = value as Partial<CreatedLicense>;
  return (
    typeof payload.code === "string"
    && typeof payload.customer_name === "string"
    && typeof payload.role === "string"
  );
}

async function createLicenseCode(): Promise<void> {
  if (!form.customerName.trim()) {
    ElMessage.warning("请先填写客户名称");
    return;
  }

  creating.value = true;
  try {
    const response = await fetch("/api/v1/licenses", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        customer_name: form.customerName.trim(),
        role: form.role,
        plan_name: form.planName.trim() || null,
        expires_at: buildExpiresAt(),
        max_devices: 1,
        notes: form.notes.trim() || null,
      }),
    });
    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      throw new Error(typeof payload.detail === "string" ? payload.detail : "生成激活码失败");
    }

    if (!isCreatedLicense(payload)) {
      throw new Error("授权服务返回格式异常，请重试");
    }

    latestLicense.value = payload;
    ElMessage.success("新激活码已生成");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "生成激活码失败");
  } finally {
    creating.value = false;
  }
}

function buildExpiresAt(): string | null {
  if (form.durationType === "lifetime") {
    return null;
  }

  const target = new Date();
  if (form.durationType === "month") {
    target.setMonth(target.getMonth() + form.durationValue);
  } else {
    target.setFullYear(target.getFullYear() + form.durationValue);
  }
  return target.toISOString();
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

async function copyCode(code: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(code);
    ElMessage.success("激活码已复制");
  } catch {
    ElMessage.warning("当前环境无法自动复制，请手动复制");
  }
}

function openLicenseList(): void {
  void router.push("/licenses");
}
</script>

