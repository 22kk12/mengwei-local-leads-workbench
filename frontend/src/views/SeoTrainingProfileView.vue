<template>
  <div class="seo-training-page">
    <section class="training-hero">
      <div>
        <p class="eyebrow">SEO角色训练库</p>
        <h1>把老板的真实资料变成 AI 写作边界</h1>
        <p>
          这里不做发布任务，只沉淀行业信息、门店优势、真实案例、客户痛点和禁用话术。
          SEO 文案用它生成接地气短视频脚本，并结合本地 POI 与发布任务使用。
        </p>
      </div>
      <div class="hero-actions">
        <el-select v-model="selectedProfileId" placeholder="选择资料库" filterable clearable @change="handleSelectProfile">
          <el-option v-for="profile in profiles" :key="profile.id" :label="profileLabel(profile)" :value="profile.id" />
        </el-select>
        <el-button @click="createBlankProfile">新建资料</el-button>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存</el-button>
      </div>
    </section>

    <section class="training-grid">
      <el-card shadow="never" class="training-card">
        <template #header>
          <div class="card-title">
            <strong>1. 基础身份</strong>
            <span>让 AI 先知道你是谁、服务哪里、客户从哪里来。</span>
          </div>
        </template>
        <el-form label-position="top">
          <div class="form-grid two-cols">
            <el-form-item label="资料名称"><el-input v-model="form.name" placeholder="例如：本地城市装修老板资料" /></el-form-item>
            <el-form-item label="启用为默认资料"><el-switch v-model="form.is_active" active-text="启用" inactive-text="备用" /></el-form-item>
            <el-form-item label="门店 / 品牌"><el-input v-model="form.brand_name" placeholder="例如：梦未装饰" /></el-form-item>
            <el-form-item label="行业"><el-input v-model="form.industry_type" placeholder="例如：本地装修" /></el-form-item>
            <el-form-item label="城市"><el-input v-model="form.city" placeholder="例如：本地城市" /></el-form-item>
            <el-form-item label="行动入口"><el-input v-model="form.contact_method" placeholder="例如：发户型图做预算评估" /></el-form-item>
          </div>
          <el-form-item label="服务区域"><el-input v-model="serviceAreasText" type="textarea" :rows="2" placeholder="云龙区、泉山区、铜山区" /></el-form-item>
          <el-form-item label="核心服务"><el-input v-model="coreServicesText" type="textarea" :rows="2" placeholder="老房翻新、半包、全案设计" /></el-form-item>
          <el-form-item label="目标客户"><el-input v-model="targetCustomersText" type="textarea" :rows="2" placeholder="老房翻新业主、准备装修的新房业主" /></el-form-item>
        </el-form>
      </el-card>

      <el-card shadow="never" class="training-card">
        <template #header>
          <div class="card-title">
            <strong>2. 真实内容资产</strong>
            <span>只填真实存在的优势、案例和痛点，后续 SEO 短视频文案都按这里来。</span>
          </div>
        </template>
        <el-form label-position="top">
          <el-form-item label="真实优势"><el-input v-model="storeAdvantagesText" type="textarea" :rows="4" placeholder="报价透明、工地可参观、本地真实案例" /></el-form-item>
          <el-form-item label="真实案例"><el-input v-model="realCasesText" type="textarea" :rows="4" placeholder="云龙区 120 平老房翻新，业主先看工地再定半包" /></el-form-item>
          <el-form-item label="客户痛点"><el-input v-model="painPointsText" type="textarea" :rows="3" placeholder="怕预算超支、怕增项、怕施工落不了地" /></el-form-item>
          <el-form-item label="禁用话术"><el-input v-model="avoidPhrasesText" type="textarea" :rows="2" placeholder="全网最低、保证收录、稳赚不赔" /></el-form-item>
        </el-form>
      </el-card>
    </section>

    <el-card shadow="never" class="training-card">
      <template #header>
        <div class="card-title">
          <strong>3. SEO 生成纪律</strong>
          <span>SEO 只讲痛点、判断标准、真实证据和低门槛行动入口，不写空口号。</span>
        </div>
      </template>
      <div class="rules-grid">
        <el-form-item label="SEO 文案口径">
          <el-input v-model="form.seo_prompt_rules" type="textarea" :rows="5" placeholder="按什么人-什么事-什么结果来写，口语化，营销味不要重。" />
        </el-form-item>
        <el-form-item label="POI 挂载口径">
          <el-input v-model="form.geo_prompt_rules" type="textarea" :rows="5" placeholder="说明本地服务区域、可挂载 POI 场景、到店或私信动作。" />
        </el-form-item>
      </div>
      <div class="footer-actions">
        <el-button v-if="selectedProfileId" type="danger" plain @click="deleteProfile">删除</el-button>
        <el-button v-if="selectedProfileId && !form.is_active" @click="activateProfile">设为默认启用</el-button>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存训练库</el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";
import { apiFetch, getJson } from "../utils/api";

interface SeoTrainingProfile {
  id: number;
  name: string;
  industry_type: string;
  brand_name: string;
  city: string;
  service_areas: string[];
  core_services: string[];
  target_customers: string[];
  store_advantages: string[];
  real_cases: string[];
  pain_points: string[];
  avoid_phrases: string[];
  seo_prompt_rules: string;
  geo_prompt_rules: string;
  contact_method: string;
  is_active: boolean;
}

const profiles = ref<SeoTrainingProfile[]>([]);
const selectedProfileId = ref<number | null>(null);
const saving = ref(false);

const form = reactive<Omit<SeoTrainingProfile, "id">>({
  name: "",
  industry_type: "本地装修",
  brand_name: "",
  city: "本地城市",
  service_areas: [],
  core_services: [],
  target_customers: [],
  store_advantages: [],
  real_cases: [],
  pain_points: [],
  avoid_phrases: [],
  seo_prompt_rules: "按什么人-什么事-什么结果来写，口语化，营销味不要重。",
  geo_prompt_rules: "说明本地服务区域、可挂载 POI 场景、到店或私信动作。",
  contact_method: "",
  is_active: true,
});

const serviceAreasText = ref("");
const coreServicesText = ref("");
const targetCustomersText = ref("");
const storeAdvantagesText = ref("");
const realCasesText = ref("");
const painPointsText = ref("");
const avoidPhrasesText = ref("");

const selectedProfile = computed(() => profiles.value.find((item) => item.id === selectedProfileId.value) || null);

function normalizeList(value: string): string[] {
  return value.split(/\r?\n|,|，|、/g).map((item) => item.trim()).filter(Boolean);
}

function profileLabel(profile: SeoTrainingProfile): string {
  return `${profile.is_active ? "默认 / " : ""}${profile.name} · ${profile.city || "未填城市"}`;
}

function fillForm(profile: SeoTrainingProfile | null): void {
  selectedProfileId.value = profile?.id ?? null;
  Object.assign(form, {
    name: profile?.name || "",
    industry_type: profile?.industry_type || "本地装修",
    brand_name: profile?.brand_name || "",
    city: profile?.city || "本地城市",
    service_areas: profile?.service_areas || [],
    core_services: profile?.core_services || [],
    target_customers: profile?.target_customers || [],
    store_advantages: profile?.store_advantages || [],
    real_cases: profile?.real_cases || [],
    pain_points: profile?.pain_points || [],
    avoid_phrases: profile?.avoid_phrases || [],
    seo_prompt_rules: profile?.seo_prompt_rules || "按什么人-什么事-什么结果来写，口语化，营销味不要重。",
    geo_prompt_rules: profile?.geo_prompt_rules || "说明本地服务区域、可挂载 POI 场景、到店或私信动作。",
    contact_method: profile?.contact_method || "",
    is_active: profile?.is_active ?? true,
  });
  serviceAreasText.value = form.service_areas.join("、");
  coreServicesText.value = form.core_services.join("、");
  targetCustomersText.value = form.target_customers.join("、");
  storeAdvantagesText.value = form.store_advantages.join("\n");
  realCasesText.value = form.real_cases.join("\n");
  painPointsText.value = form.pain_points.join("、");
  avoidPhrasesText.value = form.avoid_phrases.join("、");
}

function buildPayload(): Omit<SeoTrainingProfile, "id"> {
  return {
    ...form,
    service_areas: normalizeList(serviceAreasText.value),
    core_services: normalizeList(coreServicesText.value),
    target_customers: normalizeList(targetCustomersText.value),
    store_advantages: normalizeList(storeAdvantagesText.value),
    real_cases: normalizeList(realCasesText.value),
    pain_points: normalizeList(painPointsText.value),
    avoid_phrases: normalizeList(avoidPhrasesText.value),
  };
}

async function loadProfiles(): Promise<void> {
  profiles.value = await getJson<SeoTrainingProfile[]>("/api/v1/seo-training/profiles");
  fillForm(profiles.value.find((item) => item.is_active) || profiles.value[0] || null);
}

function handleSelectProfile(): void {
  fillForm(selectedProfile.value);
}

function createBlankProfile(): void {
  fillForm(null);
}

async function saveProfile(): Promise<void> {
  const payload = buildPayload();
  if (!payload.name.trim()) {
    ElMessage.warning("请先填写资料名称");
    return;
  }
  saving.value = true;
  try {
    const url = selectedProfileId.value ? `/api/v1/seo-training/profiles/${selectedProfileId.value}` : "/api/v1/seo-training/profiles";
    const response = await apiFetch(url, {
      method: selectedProfileId.value ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(String(data.detail || "保存失败"));
    await loadProfiles();
    selectedProfileId.value = Number(data.id);
    fillForm(profiles.value.find((item) => item.id === selectedProfileId.value) || null);
    ElMessage.success("训练库已保存");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存失败");
  } finally {
    saving.value = false;
  }
}

async function activateProfile(): Promise<void> {
  form.is_active = true;
  await saveProfile();
}

async function deleteProfile(): Promise<void> {
  if (!selectedProfileId.value) return;
  await ElMessageBox.confirm("删除后 SEO 短视频文案将不再读取这份资料，是否继续？", "删除训练库", {
    type: "warning",
    confirmButtonText: "删除",
    cancelButtonText: "取消",
  });
  const response = await apiFetch(`/api/v1/seo-training/profiles/${selectedProfileId.value}`, { method: "DELETE" });
  if (!response.ok) {
    ElMessage.error("删除失败");
    return;
  }
  ElMessage.success("已删除");
  await loadProfiles();
}

onMounted(() => {
  void loadProfiles().catch((error) => {
    ElMessage.error(error instanceof Error ? error.message : "加载训练库失败");
  });
});
</script>

<style scoped>
.seo-training-page{display:flex;flex-direction:column;gap:20px}.training-hero{display:flex;justify-content:space-between;gap:24px;padding:28px;border:1px solid #dbe3ef;border-radius:24px;background:linear-gradient(135deg,#f8fafc 0%,#eef6ff 52%,#fff7ed 100%)}.training-hero h1{margin:6px 0 0;font-size:30px;color:#111827}.training-hero p{max-width:820px;margin-top:12px;color:#4b5563;line-height:1.8}.eyebrow{font-size:12px;letter-spacing:.22em;color:#2563eb;font-weight:700}.hero-actions{display:flex;min-width:360px;align-items:flex-start;gap:10px}.training-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px}.training-card{border-radius:20px;border-color:#e5e7eb}.card-title{display:flex;flex-direction:column;gap:4px}.card-title span{font-size:12px;color:#64748b}.form-grid,.rules-grid{display:grid;gap:16px}.two-cols,.rules-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.footer-actions{display:flex;justify-content:flex-end;gap:12px;margin-top:18px}@media (max-width:1100px){.training-hero{flex-direction:column}.hero-actions,.training-grid,.two-cols,.rules-grid{display:flex;flex-direction:column;min-width:0}}
</style>

