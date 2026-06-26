<template>
  <div class="settings-page">
    <section class="settings-hero">
      <div>
        <p class="eyebrow">Local Settings</p>
        <h2>系统设置</h2>
        <p>客户只需要维护本机可用的地图服务 Key。保存后不用研究高德文档，地标扫描会自动读取这里的配置。</p>
      </div>
      <el-tag :type="mapStatus.backend_configured ? 'success' : 'warning'" effect="dark">
        {{ mapStatus.backend_configured ? "地图服务已配置" : "待配置地图 Key" }}
      </el-tag>
    </section>

    <el-card shadow="never" class="settings-card">
      <template #header>
        <div class="card-header">
          <div>
            <strong>地图服务配置</strong>
            <span>用于 POI 地标抓取、行政区扫描和同城挂载资产池。</span>
          </div>
          <el-button :loading="loading" @click="loadMapConfig">刷新状态</el-button>
        </div>
      </template>

      <el-alert
        title="建议只填写高德 Web 服务 Key。JS Key 和代理配置属于高级项，客户一般不用管。"
        type="info"
        show-icon
        :closable="false"
        class="mb-4"
      />

      <el-form label-position="top" class="settings-form">
        <el-form-item label="高德 Web 服务 Key">
          <el-input
            v-model="form.amap_api_key"
            clearable
            show-password
            placeholder="粘贴高德 Web 服务 Key，用于抓取 POI"
          />
          <p class="field-help">当前：{{ mapStatus.api_key_masked || "未配置" }}</p>
        </el-form-item>

        <el-collapse>
          <el-collapse-item title="高级配置：地图可视化与代理" name="advanced">
            <div class="advanced-grid">
              <el-form-item label="前端 JS Key">
                <el-input v-model="form.amap_js_key" clearable show-password placeholder="需要地图沙盘显示时再填写" />
                <p class="field-help">当前：{{ mapStatus.js_key_masked || "未配置" }}</p>
              </el-form-item>
              <el-form-item label="代理 Key">
                <el-input v-model="form.amap_proxy_key" clearable show-password placeholder="内部代理模式才需要" />
                <p class="field-help">当前：{{ mapStatus.proxy_key_masked || "未配置" }}</p>
              </el-form-item>
              <el-form-item label="代理地址">
                <el-input v-model="form.amap_proxy_base_url" clearable placeholder="例如 https://example.com/_AMapService" />
              </el-form-item>
            </div>
          </el-collapse-item>
        </el-collapse>

        <div class="settings-actions">
          <el-button :loading="testing" @click="testMapConfig">测试连接</el-button>
          <el-button type="primary" :loading="saving" @click="saveMapConfig">保存配置</el-button>
        </div>
      </el-form>

      <div v-if="testResult.message" class="test-result" :class="{ ok: testResult.ok, fail: !testResult.ok }">
        <strong>{{ testResult.ok ? "测试通过" : "测试未通过" }}</strong>
        <span>{{ testResult.message }}</span>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";

import { getJson, postJson } from "../utils/api";

interface MapConfigStatus {
  provider: string;
  backend_configured: boolean;
  frontend_configured: boolean;
  api_key_masked: string;
  proxy_key_masked: string;
  proxy_base_url: string;
  js_key_masked: string;
  config_path: string;
}

interface MapTestResult {
  ok: boolean;
  provider: string;
  mode: string;
  message: string;
}

const loading = ref(false);
const saving = ref(false);
const testing = ref(false);
const mapStatus = reactive<MapConfigStatus>({
  provider: "amap",
  backend_configured: false,
  frontend_configured: false,
  api_key_masked: "",
  proxy_key_masked: "",
  proxy_base_url: "",
  js_key_masked: "",
  config_path: "",
});
const form = reactive({
  amap_api_key: "",
  amap_proxy_key: "",
  amap_proxy_base_url: "",
  amap_js_key: "",
});
const testResult = reactive<MapTestResult>({
  ok: false,
  provider: "amap",
  mode: "",
  message: "",
});

async function loadMapConfig(): Promise<void> {
  loading.value = true;
  try {
    const data = await getJson<MapConfigStatus>("/api/v1/system/map-provider/config", 10000);
    Object.assign(mapStatus, data);
    if (!form.amap_proxy_base_url) {
      form.amap_proxy_base_url = data.proxy_base_url || "";
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "地图配置读取失败");
  } finally {
    loading.value = false;
  }
}

async function testMapConfig(): Promise<void> {
  testing.value = true;
  testResult.message = "";
  try {
    const data = await postJson<MapTestResult>("/api/v1/system/map-provider/test", form, 30000);
    Object.assign(testResult, data);
    if (data.ok) {
      ElMessage.success(data.message);
    } else {
      ElMessage.warning(data.message);
    }
  } catch (error) {
    const message = error instanceof Error ? error.message : "地图连接测试失败";
    Object.assign(testResult, { ok: false, provider: "amap", mode: "error", message });
    ElMessage.error(message);
  } finally {
    testing.value = false;
  }
}

async function saveMapConfig(): Promise<void> {
  saving.value = true;
  try {
    const data = await postJson<MapConfigStatus>("/api/v1/system/map-provider/config", form, 10000);
    Object.assign(mapStatus, data);
    ElMessage.success("地图配置已保存，重新扫描地标时会自动使用。");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "地图配置保存失败");
  } finally {
    saving.value = false;
  }
}

onMounted(() => {
  void loadMapConfig();
});
</script>

<style scoped>
.settings-page{display:flex;flex-direction:column;gap:20px}.settings-hero{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;padding:24px;border:1px solid #dbe3ef;border-radius:18px;background:#f8fbff}.eyebrow{margin:0;font-size:12px;letter-spacing:.22em;color:#2563eb;font-weight:700}.settings-hero h2{margin:6px 0 0;font-size:28px;color:#111827}.settings-hero p{margin:10px 0 0;max-width:760px;color:#4b5563;line-height:1.8}.settings-card{border-radius:18px;border-color:#e5e7eb}.card-header{display:flex;justify-content:space-between;align-items:center;gap:16px}.card-header div{display:flex;flex-direction:column;gap:4px}.card-header strong{color:#111827}.card-header span,.field-help{font-size:12px;color:#64748b}.settings-form{display:flex;flex-direction:column;gap:12px}.advanced-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px}.settings-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:10px}.test-result{display:flex;gap:8px;align-items:center;margin-top:16px;padding:12px 14px;border-radius:12px;font-size:13px}.test-result.ok{background:#ecfdf5;color:#047857}.test-result.fail{background:#fff7ed;color:#c2410c}@media (max-width:800px){.settings-hero,.card-header{flex-direction:column;align-items:flex-start}.settings-actions{justify-content:flex-start;flex-wrap:wrap}}
</style>
