<template>
  <div class="flex h-full items-center justify-center bg-gradient-to-br from-slate-100 via-white to-blue-50 px-6">
    <div class="grid w-full max-w-5xl gap-8 lg:grid-cols-[1.1fr_0.9fr]">
      <section class="hidden rounded-3xl bg-gradient-to-br from-blue-600 via-blue-500 to-cyan-500 p-10 text-white shadow-xl lg:block">
        <p class="text-sm font-medium tracking-[0.28em] text-blue-100">梦未科技私有化部署版</p>
        <h1 class="mt-6 text-4xl font-semibold leading-[1.3]">同城增长工作台</h1>
        <p class="mt-4 text-lg leading-8 text-blue-50">本地 RPA 内容分发 + SEO 优化引擎</p>

        <div class="mt-10 space-y-4 rounded-2xl bg-white/10 p-6 backdrop-blur-sm">
          <p class="text-base font-medium">激活方式说明</p>
          <ul class="space-y-3 text-sm leading-7 text-blue-50">
            <li>1. 客户输入激活码即可完成授权并进入系统。</li>
            <li>2. 激活码可配置有效期、设备数量和客户备注。</li>
            <li>3. 首次激活会绑定当前设备，后续启动沿用本机授权状态。</li>
          </ul>
        </div>

        <blockquote class="mt-8 rounded-2xl border border-white/15 bg-white/10 px-5 py-4 text-sm leading-7 text-blue-50">
          {{ BRAND_SLOGAN_BODY }}
        </blockquote>
      </section>

      <section class="matrix-card w-full rounded-3xl p-8 lg:p-10">
        <div class="mb-8 text-center">
          <h2 class="text-3xl font-bold text-gray-900">激活软件</h2>
          <p class="mt-3 text-sm leading-6 text-gray-500">请输入梦未科技提供的激活码，完成授权后进入系统。</p>
          <p v-if="runtimeMode" class="mt-2 text-xs text-blue-600">
            {{ runtimeMode.version_type }} · {{ runtimeMode.environment_label }} · {{ runtimeMode.authorization_status }}
          </p>
        </div>

        <el-alert
          v-if="route.query.reason === 'license_context_mismatch'"
          class="mb-6"
          type="warning"
          show-icon
          :closable="false"
          title="授权状态已切换，请重新激活"
          description="本地前端授权和本地服务授权不一致。为避免账号写入错误客户数据，已自动退出，请重新输入当前要使用的激活码。"
        />

        <el-alert
          v-if="versionGate.blocked"
          class="mb-6"
          type="error"
          show-icon
          :closable="false"
          :title="versionGate.title"
          :description="versionGate.message"
        />

        <el-alert
          v-else
          class="mb-6"
          type="info"
          show-icon
          :closable="false"
          title="授权提示：当前版本仅支持激活码登录，不再使用账号密码。"
        />

        <div class="space-y-4">
          <el-input
            v-model="licenseForm.code"
            size="large"
            placeholder="请输入激活码，例如：MWLK-2026-ABCD-EFGH"
            @keyup.enter="activateAndEnter"
          />
          <el-input
            v-model="licenseForm.deviceName"
            size="large"
            placeholder="请输入设备备注，例如：本地城市运营电脑"
            @keyup.enter="activateAndEnter"
          />
        </div>

        <el-button
          type="primary"
          size="large"
          class="mt-6 !h-11 !w-full"
          :loading="activating"
          :disabled="loadingDeviceId || versionGate.blocked"
          @click="activateAndEnter"
        >
          {{ activating ? "正在校验激活码..." : "立即进入系统" }}
        </el-button>

        <div class="mt-5 rounded-2xl border border-gray-100 bg-gray-50 px-4 py-3 text-sm text-gray-500">
          <p>当前设备指纹：{{ maskedFingerprint }}</p>
          <p v-if="versionGate.blocked && versionGate.downloadUrl" class="mt-2 text-red-600">
            升级包地址：{{ versionGate.downloadUrl }}
          </p>
          <p v-if="loadingDeviceId" class="mt-2 text-amber-600">正在读取本机设备指纹，请稍等...</p>
          <p class="mt-2">如激活码到期、冻结或设备数已达上限，系统会提示联系管理员处理。</p>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";

import { BRAND_SLOGAN_BODY } from "../constants/brand";
import { apiFetch } from "../utils/api";
import {
  evaluateVersionGate,
  fetchRuntimeMode,
  resolveDeviceFingerprint,
  saveLicenseSession,
  type ClientVersionPolicy,
  type LicenseActivationPayload,
  type RuntimeModeState,
  type VersionGateResult,
} from "../utils/auth";

const router = useRouter();
const route = useRoute();
const activating = ref(false);
const deviceFingerprint = ref("");
const loadingDeviceId = ref(true);
const versionGate = ref<VersionGateResult>({
  blocked: false,
  title: "",
  message: "",
  downloadUrl: "",
});
const runtimeMode = ref<RuntimeModeState | null>(null);

const licenseForm = reactive({
  code: "",
  deviceName: "",
});

const maskedFingerprint = computed(() => {
  if (!deviceFingerprint.value) {
    return "正在读取本机设备指纹...";
  }
  if (deviceFingerprint.value.length <= 12) {
    return deviceFingerprint.value;
  }
  return `${deviceFingerprint.value.slice(0, 8)}...${deviceFingerprint.value.slice(-4)}`;
});

function isActivationPayload(value: unknown): value is LicenseActivationPayload {
  if (!value || typeof value !== "object") {
    return false;
  }

  const payload = value as Partial<LicenseActivationPayload>;
  return (
    typeof payload.license_id === "number"
    && typeof payload.masked_code === "string"
    && typeof payload.customer_name === "string"
    && typeof payload.role === "string"
    && typeof payload.status === "string"
    && typeof payload.max_devices === "number"
    && typeof payload.bound_device_count === "number"
    && typeof payload.device_fingerprint === "string"
    && typeof payload.activated_at === "string"
  );
}

async function activateAndEnter(): Promise<void> {
  if (versionGate.value.blocked) {
    ElMessage.error("当前客户端需要升级后才能继续使用");
    return;
  }

  if (!licenseForm.code.trim()) {
    ElMessage.warning("请输入激活码");
    return;
  }

  activating.value = true;
  try {
    const currentDeviceId = deviceFingerprint.value || (await resolveDeviceFingerprint());
    deviceFingerprint.value = currentDeviceId;

    const response = await apiFetch("/api/v1/auth/verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        license_code: licenseForm.code.trim(),
        device_id: currentDeviceId,
        device_name: licenseForm.deviceName.trim() || null,
      }),
    });

    const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>;
    if (!response.ok) {
      const detail = typeof payload.detail === "string" ? payload.detail : "激活失败，请稍后重试";
      throw new Error(detail);
    }

    if (!isActivationPayload(payload)) {
      throw new Error("激活服务返回格式异常，请重试");
    }

    saveLicenseSession(payload);
    ElMessage.success(typeof payload.message === "string" ? payload.message : "激活成功，正在进入系统");

    const redirectTarget = typeof route.query.redirect === "string" ? route.query.redirect : "/fission";
    await router.push(redirectTarget);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "激活失败，请稍后重试");
  } finally {
    activating.value = false;
  }
}

async function loadVersionPolicy(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/auth/version-policy?platform=desktop", undefined, 10000);
    const payload = (await response.json().catch(() => ({}))) as ClientVersionPolicy;
    if (response.ok) {
      versionGate.value = evaluateVersionGate(payload);
    }
  } catch (error) {
    ElMessage.warning(error instanceof Error ? error.message : "版本策略检查失败，请稍后重试");
  }
}

onMounted(async () => {
  try {
    runtimeMode.value = await fetchRuntimeMode();
  } catch {
    runtimeMode.value = null;
  }

  await loadVersionPolicy();

  try {
    deviceFingerprint.value = await resolveDeviceFingerprint();
  } finally {
    loadingDeviceId.value = false;
  }
});
</script>

