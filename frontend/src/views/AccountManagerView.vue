<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">账号组管理</h2>
          <p class="mt-3 text-sm leading-6 text-gray-600">
            统一管理已接管的账号组，并为每个账号绑定目标城市与负责区域。后台调度器会按这两个标签，把对应区县的任务自动派发给匹配账号。
          </p>
        </div>
        <el-button type="primary" size="large" @click="openCreateDialog">+ 扫码接管新账号</el-button>
      </div>
    </el-card>

    <el-row :gutter="16">
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!rounded-xl !border-gray-200">
          <el-statistic title="总接管账号数" :value="totalAccountCount" />
          <p class="mt-3 text-sm text-gray-500">当前系统内已登记的账号组总量。</p>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!rounded-xl !border-gray-200">
          <el-statistic title="正常在线账号数" :value="onlineAccountCount" />
          <p class="mt-3 text-sm text-gray-500">授权有效、未冷却、未标记风险，才会进入自动发布。</p>
        </el-card>
      </el-col>
      <el-col :xs="24" :md="8">
        <el-card shadow="never" class="!rounded-xl !border-gray-200">
          <el-statistic title="授权失效/异常账号数" :value="abnormalAccountCount" />
          <p class="mt-3 text-sm text-gray-500">需重新扫码授权或排查状态异常的账号数量。</p>
        </el-card>
      </el-col>
    </el-row>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="flex flex-wrap gap-3">
        <el-input
          v-model="filters.targetCity"
          clearable
          placeholder="筛选目标城市"
          class="!w-48"
          @change="loadAccounts"
        />
        <el-input
          v-model="filters.areaKeyword"
          clearable
          placeholder="筛选区域关键词"
          class="!w-56"
          @change="loadAccounts"
        />
        <el-select
          v-model="filters.platform"
          clearable
          placeholder="筛选平台"
          class="!w-44"
          @change="loadAccounts"
        >
          <el-option label="抖音" value="douyin" />
          <el-option label="视频号网页版" value="wechat_channels_web" />
          <el-option label="小红书" value="xiaohongshu" />
        </el-select>
        <el-button :loading="loading" @click="loadAccounts">刷新账号</el-button>
        <el-button type="primary" plain :loading="batchChecking" :disabled="!accounts.length" @click="batchRefreshAccountStatus">
          多条体检账号
        </el-button>
      </div>

      <el-alert
        class="mt-4"
        type="info"
        :closable="false"
        show-icon
        title="账号体检会逐个打开本地登录态做真实检查；绿灯可发布，红灯需重新授权，黄灯建议稍后复查。"
      />

      <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
        <el-table :data="accounts" v-loading="loading" empty-text="暂无已接管账号">
          <el-table-column prop="display_name" label="账号名称" min-width="180">
            <template #default="{ row }">
              {{ accountDisplayName(row) }}
            </template>
          </el-table-column>
          <el-table-column prop="platform" label="平台" width="120">
            <template #default="{ row }">{{ platformLabel(row.platform) }}</template>
          </el-table-column>
          <el-table-column prop="target_city" label="目标城市" min-width="120" />
          <el-table-column prop="area_keyword" label="覆盖范围" min-width="180">
            <template #default="{ row }">{{ row.area_keyword || "全城" }}</template>
          </el-table-column>
          <el-table-column label="人设配置" min-width="220">
            <template #default="{ row }">
              <div class="flex flex-col gap-2">
                <span class="font-medium text-gray-900">{{ personaSummary(row.persona_config) }}</span>
                <span class="text-xs text-gray-500">
                  {{ personaDetail(row.persona_config) }}
                </span>
                <el-tag :type="accountLevelTagType(row.persona_config)" size="small" effect="plain" class="w-fit">
                  {{ accountLevelLabel(row.persona_config) }}
                </el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="auth_status" label="授权状态" width="170">
            <template #default="{ row }">
              <div class="flex flex-col items-start gap-2">
                <el-tag :type="rowAuthTagType(row)" round>{{ rowAuthLightLabel(row) }}</el-tag>
                <span class="text-xs text-gray-500">{{ rowAuthAdvice(row) }}</span>
                <span v-if="rowFailureSummary(row)" class="text-xs text-red-500">{{ rowFailureSummary(row) }}</span>
                <el-button
                  v-if="shouldShowStatusRefresh(effectiveAuthStatus(row))"
                  size="small"
                  link
                  type="primary"
                  :loading="actionKey === `refresh-${row.id}`"
                  @click="refreshAccountStatus(row)"
                >
                  强制刷新状态
                </el-button>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="last_synced_at" label="最近同步" min-width="180">
            <template #default="{ row }">{{ formatDate(row.last_synced_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="420" fixed="right">
            <template #default="{ row }">
              <div class="flex flex-wrap gap-2">
                <el-button
                  size="small"
                  :loading="actionKey === `persona-${row.id}`"
                  @click="openPersonaDialog(row)"
                >
                  编辑人设
                </el-button>
                <el-button
                  size="small"
                  type="primary"
                  :loading="actionKey === `reauthorize-${row.id}`"
                  @click="reauthorizeAccount(row)"
                >
                  重新授权
                </el-button>
                <el-button
                  size="small"
                  :loading="actionKey === `environment-${row.id}`"
                  @click="launchEnvironment(row)"
                >
                  启动独立环境
                </el-button>
                <el-button
                  size="small"
                  type="danger"
                  :loading="actionKey === `delete-${row.id}`"
                  @click="removeAccount(row)"
                >
                  删除
                </el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </el-card>

    <el-dialog v-model="createVisible" title="扫码接管新账号" width="560px">
      <div class="space-y-4">
        <el-alert
          :title="hijackProgressTitle"
          :description="hijackProgressDescription"
          :type="creating ? 'warning' : 'info'"
          :closable="false"
          show-icon
        />

        <div class="space-y-4">
          <el-form-item label="目标城市" required>
            <el-input v-model="createForm.targetCity" placeholder="例如：本地城市" />
          </el-form-item>
          <el-form-item label="人设角色" required>
            <el-input
              v-model="createForm.roleIdentity"
              placeholder="例如：本地城市老房改造设计师、工地巡检号、本地门店老板"
            />
          </el-form-item>
          <el-alert
            title="默认接管抖音账号；覆盖范围为全城。后续任务按城市派发，不再要求手填区县。"
            type="info"
            :closable="false"
            show-icon
          />
        </div>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button :disabled="creating" @click="createVisible = false">取消</el-button>
          <el-button type="primary" :loading="creating" @click="createAndHijack">创建并接管</el-button>
        </div>
      </template>
    </el-dialog>
    <el-dialog v-model="personaVisible" title="编辑账号人设" width="760px">
      <div class="space-y-5">
        <el-alert
          :title="`当前账号：${personaForm.accountLabel || '-'}`"
          description="这里只设置账号调度分层和内容口吻。保存后会写入账号人设，后续生成文案和创建任务都会读取这里。"
          type="info"
          :closable="false"
          show-icon
        />

        <section class="rounded-xl border border-gray-100 bg-gray-50 p-4">
          <div class="mb-3">
            <h3 class="text-sm font-semibold text-gray-900">1. 账号分层</h3>
            <p class="mt-1 text-xs text-gray-500">不手动选择时显示“未分层”，后台仍按稳态号的保守规则兜底。</p>
          </div>
          <el-form-item label="账号类型">
            <el-select v-model="personaForm.accountLevel" class="w-full" placeholder="暂不分层，先只体检账号">
              <el-option
                v-for="option in accountLevelOptions"
                :key="option.value || 'unset'"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
          </el-form-item>
        </section>

        <section class="rounded-xl border border-gray-100 bg-white p-4">
          <div class="mb-3">
            <h3 class="text-sm font-semibold text-gray-900">2. 人设口吻</h3>
            <p class="mt-1 text-xs text-gray-500">让 AI 知道这个号是谁、怎么说话，避免所有账号文案一个味。</p>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <el-form-item label="账号身份">
              <el-input v-model="personaForm.roleIdentity" placeholder="例如：本地城市老房改造设计师、工地巡检号" />
            </el-form-item>
            <el-form-item label="说话方式">
              <el-input v-model="personaForm.speakingTone" placeholder="例如：直接、讲预算细节、少说空话" />
            </el-form-item>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <el-form-item label="视觉风格">
              <el-select v-model="personaForm.visualStyle" class="w-full">
                <el-option
                  v-for="option in visualStyleOptions"
                  :key="option.value"
                  :label="option.label"
                  :value="option.value"
                />
              </el-select>
            </el-form-item>
            <el-form-item label="固定口头禅">
              <el-input v-model="personaForm.catchphrase" placeholder="例如：老表们先看这一点" />
            </el-form-item>
          </div>
        </section>

        <section class="rounded-xl border border-gray-100 bg-white p-4">
          <div class="mb-3">
            <h3 class="text-sm font-semibold text-gray-900">3. 业务资料</h3>
            <p class="mt-1 text-xs text-gray-500">这些内容会进入脚本 prompt，不是前端展示备注。</p>
          </div>
          <div class="grid gap-4 md:grid-cols-2">
            <el-form-item label="行业类型">
              <el-input v-model="personaForm.industryType" placeholder="例如：本地装修、老房改造、半包全包" />
            </el-form-item>
            <el-form-item label="目标客户">
              <el-input
                v-model="personaForm.targetAudience"
                type="textarea"
                :autosize="{ minRows: 2, maxRows: 4 }"
                placeholder="例如：准备装修的新房业主、老房翻新业主、担心预算超支的客户"
              />
            </el-form-item>
          </div>
          <el-form-item label="主要优势">
            <el-input
              v-model="personaForm.storeFeatures"
              type="textarea"
              :autosize="{ minRows: 2, maxRows: 4 }"
              placeholder="例如：报价透明、工地可参观、同小区案例可看、先发户型图和预算再判断"
            />
          </el-form-item>
        </section>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button @click="personaVisible = false">取消</el-button>
          <el-button type="primary" :loading="savingPersona" @click="savePersonaConfig">保存人设</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { apiFetch } from "../utils/api";

type AccountLevel = "" | "new_account" | "normal_account" | "main_account" | "risk_account";

interface PersonaConfig {
  role_identity: string;
  speaking_tone: string;
  visual_style: string;
  catchphrase: string;
  industry_type: string;
  target_audience: string;
  store_features: string;
  account_level?: AccountLevel | null;
  account_level_source?: string | null;
  cooldown_until?: string | null;
  cooldown_reason?: string | null;
  publish_failure_count?: number | string | null;
  last_publish_failure_reason?: string | null;
}

interface AccountRecord {
  id: number;
  platform: string;
  account_uid: string;
  display_name: string | null;
  login_name: string | null;
  persona_config: PersonaConfig | null;
  target_city: string | null;
  area_keyword: string | null;
  auth_status: string;
  effective_auth_status?: string | null;
  auth_cooldown_until?: string | null;
  auth_cooldown_reason?: string | null;
  publish_failure_count?: number;
  last_publish_failure_reason?: string | null;
  last_synced_at: string | null;
}

const loading = ref(false);
const creating = ref(false);
const hijackStage = ref<"idle" | "creating" | "waiting_scan" | "verifying">("idle");
const batchChecking = ref(false);
const createVisible = ref(false);
const personaVisible = ref(false);
const savingPersona = ref(false);
const actionKey = ref("");
const accounts = ref<AccountRecord[]>([]);
const LOGIN_HIJACK_TIMEOUT_MS = 10 * 60 * 1000;

const filters = reactive({
  targetCity: "",
  areaKeyword: "",
  platform: "",
});

const createForm = reactive({
  platform: "douyin",
  targetCity: "",
  roleIdentity: "",
});

const personaForm = reactive({
  accountId: null as number | null,
  accountLabel: "",
  roleIdentity: "",
  speakingTone: "",
  visualStyle: "default",
  catchphrase: "",
  industryType: "",
  targetAudience: "",
  storeFeatures: "",
  accountLevel: "" as AccountLevel,
});

const visualStyleOptions = [
  { label: "同城现场感", value: "default" },
  { label: "专业讲解", value: "expert" },
  { label: "静雅细节", value: "calm" },
  { label: "亲和服务", value: "warm" },
  { label: "门店实景带看", value: "shop" },
];

const accountLevelOptions: Array<{ label: string; value: AccountLevel }> = [
  { label: "暂不分层：先只体检账号", value: "" },
  { label: "新号：少发多养，间隔更长", value: "new_account" },
  { label: "稳态号：老号/正常号，按常规节奏发布", value: "normal_account" },
  { label: "主力号：成熟账号，可承接更多任务", value: "main_account" },
  { label: "风险号：只检查，不自动发布", value: "risk_account" },
];

const totalAccountCount = computed(() => accounts.value.length);
const onlineAccountCount = computed(() =>
  accounts.value.filter((account) => canDispatchAccount(account)).length,
);
const abnormalAccountCount = computed(() =>
  accounts.value.filter((account) => !canDispatchAccount(account)).length,
);
const hijackProgressTitle = computed(() => {
  if (hijackStage.value === "creating") return "正在创建账号资料，请不要重复点击";
  if (hijackStage.value === "waiting_scan") return "授权窗口已拉起，请在本地窗口完成扫码";
  if (hijackStage.value === "verifying") return "正在确认登录态，确认前不会重复创建账号";
  return "只需要先设定城市和账号人设。其他信息系统会自动补齐，扫码后再做账号体检。";
});
const hijackProgressDescription = computed(() => {
  if (hijackStage.value === "waiting_scan") {
    return "同一城市和人设重复点击会复用当前账号，不会再占多个位置。扫码完成后请等待系统自动确认。";
  }
  if (hijackStage.value === "verifying") {
    return "如果平台加载慢，最多等待 10 分钟。不要关闭授权窗口，也不要再次创建新账号。";
  }
  if (hijackStage.value === "creating") {
    return "系统会先保存账号，再拉起平台授权窗口。";
  }
  return "";
});

function platformLabel(platform: string): string {
  if (platform === "douyin") return "抖音";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "视频号网页版";
  if (platform === "xiaohongshu") return "小红书";
  return platform;
}

function normalizePersonaConfig(value?: PersonaConfig | null): PersonaConfig {
  const level = accountLevelOptions.some((option) => option.value === value?.account_level)
    ? value?.account_level
    : "";
  return {
    role_identity: value?.role_identity || "",
    speaking_tone: value?.speaking_tone || "",
    visual_style: value?.visual_style || "default",
    catchphrase: value?.catchphrase || "",
    industry_type: value?.industry_type || "",
    target_audience: value?.target_audience || "",
    store_features: value?.store_features || "",
    account_level: level || "",
    account_level_source: value?.account_level_source || "",
  };
}

function visualStyleLabel(value: string): string {
  return visualStyleOptions.find((option) => option.value === value)?.label || value || "同城现场感";
}

function accountDisplayName(account: AccountRecord): string {
  return normalizeText(account.display_name || account.login_name || account.account_uid || `账号 ${account.id}`);
}

function personaSummary(value?: PersonaConfig | null): string {
  const persona = normalizePersonaConfig(value);
  const summary = [persona.role_identity, persona.speaking_tone].filter(Boolean);
  if (!summary.length) {
    return "未配置";
  }
  return summary.join(" / ");
}

function personaDetail(value?: PersonaConfig | null): string {
  const persona = normalizePersonaConfig(value);
  const details = [
    persona.industry_type,
    persona.target_audience,
    persona.catchphrase ? `口头禅：${persona.catchphrase}` : "",
  ].filter(Boolean);
  return details.length ? details.join(" / ") : "未填写行业、客户和口头禅";
}

function isManualAccountLevel(value?: PersonaConfig | null): boolean {
  const persona = normalizePersonaConfig(value);
  if (!persona.account_level) {
    return false;
  }
  if (persona.account_level === "normal_account") {
    return persona.account_level_source === "manual";
  }
  return true;
}

function accountLevelLabel(value?: PersonaConfig | null): string {
  const persona = normalizePersonaConfig(value);
  if (!isManualAccountLevel(value)) return "未分层";
  if (persona.account_level === "new_account") return "新号";
  if (persona.account_level === "main_account") return "主力号";
  if (persona.account_level === "risk_account") return "风险号";
  return "稳态号";
}

function accountLevelTagType(value?: PersonaConfig | null): "success" | "warning" | "danger" | "info" {
  const persona = normalizePersonaConfig(value);
  if (!isManualAccountLevel(value)) return "info";
  if (persona.account_level === "main_account") return "success";
  if (persona.account_level === "new_account") return "warning";
  if (persona.account_level === "risk_account") return "danger";
  return "info";
}

function canDispatchAccount(account: AccountRecord): boolean {
  return effectiveAuthStatus(account) === "connected" && normalizePersonaConfig(account.persona_config).account_level !== "risk_account";
}

function effectiveAuthStatus(account: AccountRecord): string {
  if (account.effective_auth_status) return account.effective_auth_status;
  const cooldownUntil = account.auth_cooldown_until || account.persona_config?.cooldown_until;
  if (account.auth_status === "connected" && isFutureDate(cooldownUntil)) {
    return "cooldown";
  }
  return account.auth_status;
}

function isFutureDate(value?: string | null): boolean {
  if (!value) return false;
  const timestamp = Date.parse(value);
  return Number.isFinite(timestamp) && timestamp > Date.now();
}

function authLabel(status: string): string {
  if (status === "connected") return "可发布";
  if (status === "warming_up") return "养号中";
  if (status === "login_failed") return "需重新登录";
  if (status === "cooldown") return "冷却中";
  if (status === "check_timeout") return "检查超时";
  return "待授权";
}

function authLightLabel(status: string): string {
  if (status === "connected") return "绿灯：可发布";
  if (status === "warming_up") return "黄灯：养号中";
  if (status === "login_failed") return "红灯：需登录";
  if (status === "cooldown") return "红灯：冷却中";
  if (status === "check_timeout") return "黄灯：需复查";
  return "灰灯：待授权";
}

function rowAuthLightLabel(account: AccountRecord): string {
  if (normalizePersonaConfig(account.persona_config).account_level === "risk_account") {
    return "红灯：风险暂停";
  }
  return authLightLabel(effectiveAuthStatus(account));
}

function rowAuthAdvice(account: AccountRecord): string {
  if (normalizePersonaConfig(account.persona_config).account_level === "risk_account") {
    return "只体检，不自动发布";
  }
  return authAdvice(effectiveAuthStatus(account));
}

function rowFailureSummary(account: AccountRecord): string {
  const failureCount = Number(account.publish_failure_count || account.persona_config?.publish_failure_count || 0);
  if (!Number.isFinite(failureCount) || failureCount <= 0) return "";
  const reason = account.last_publish_failure_reason || account.persona_config?.last_publish_failure_reason || "";
  const trimmedReason = reason.length > 36 ? `${reason.slice(0, 36)}...` : reason;
  return trimmedReason ? `连续失败 ${failureCount} 次：${trimmedReason}` : `连续失败 ${failureCount} 次`;
}

function rowAuthTagType(account: AccountRecord): "success" | "warning" | "danger" | "info" {
  if (normalizePersonaConfig(account.persona_config).account_level === "risk_account") {
    return "danger";
  }
  return authTagType(effectiveAuthStatus(account));
}

function authAdvice(status: string): string {
  if (status === "connected") return "可进入调度";
  if (status === "warming_up") return "暂不高频发布";
  if (status === "login_failed") return "先重新授权";
  if (status === "cooldown") return "先重新体检，确认在线后才可发布";
  if (status === "check_timeout") return "稍后再体检";
  return "先扫码授权";
}

function normalizeText(value: string): string {
  return value
    .replace(/nodata/gi, "暂无数据")
    .replace(/no data/gi, "暂无数据")
    .replace(/未启动引擎/g, "本地服务未就绪")
    .replace(/系统引擎/g, "本地服务")
    .replace(/引擎/g, "服务");
}

function authTagType(status: string): "success" | "warning" | "danger" | "info" {
  if (status === "connected") return "success";
  if (status === "warming_up") return "warning";
  if (status === "login_failed") return "danger";
  if (status === "cooldown") return "danger";
  if (status === "check_timeout") return "warning";
  return "info";
}

function shouldShowStatusRefresh(status: string): boolean {
  return !["connected", "warming_up"].includes(status);
}

function formatDate(value: string | null): string {
  if (!value) return "-";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function buildAccountUid(platform: string): string {
  return `${platform}-${Date.now()}`;
}

function resetCreateForm(): void {
  createForm.platform = "douyin";
  createForm.targetCity = "";
  createForm.roleIdentity = "";
}

function openCreateDialog(): void {
  if (creating.value) return;
  hijackStage.value = "idle";
  createVisible.value = true;
}

function openPersonaDialog(account: AccountRecord): void {
  const persona = normalizePersonaConfig(account.persona_config);
  personaForm.accountId = account.id;
  personaForm.accountLabel = accountDisplayName(account);
  personaForm.roleIdentity = persona.role_identity;
  personaForm.speakingTone = persona.speaking_tone;
  personaForm.visualStyle = persona.visual_style;
  personaForm.catchphrase = persona.catchphrase;
  personaForm.industryType = persona.industry_type;
  personaForm.targetAudience = persona.target_audience;
  personaForm.storeFeatures = persona.store_features;
  personaForm.accountLevel = isManualAccountLevel(account.persona_config) ? (persona.account_level || "") : "";
  personaVisible.value = true;
}

async function loadAccounts(): Promise<void> {
  loading.value = true;
  try {
    const params = new URLSearchParams();
    if (filters.targetCity.trim()) params.set("target_city", filters.targetCity.trim());
    if (filters.areaKeyword.trim()) params.set("area_keyword", filters.areaKeyword.trim());
    if (filters.platform.trim()) params.set("platform", filters.platform.trim());

    const response = await apiFetch(`/api/v1/social-accounts${params.toString() ? `?${params.toString()}` : ""}`);
    const payload = await response.json().catch(() => []);
    if (!response.ok) throw new Error(payload.detail || "账号列表加载失败");
    accounts.value = payload as AccountRecord[];
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "账号列表加载失败");
  } finally {
    loading.value = false;
  }
}

async function savePersonaConfig(): Promise<void> {
  if (!personaForm.accountId) {
    ElMessage.warning("请先选择账号");
    return;
  }
  savingPersona.value = true;
  try {
    const response = await apiFetch(`/api/v1/social-accounts/${personaForm.accountId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        persona_config: {
          role_identity: personaForm.roleIdentity.trim(),
          speaking_tone: personaForm.speakingTone.trim(),
          visual_style: personaForm.visualStyle.trim() || "default",
          catchphrase: personaForm.catchphrase.trim(),
          industry_type: personaForm.industryType.trim(),
          target_audience: personaForm.targetAudience.trim(),
          store_features: personaForm.storeFeatures.trim(),
          account_level: personaForm.accountLevel,
          account_level_source: personaForm.accountLevel ? "manual" : "",
        },
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "人设配置保存失败");
    personaVisible.value = false;
    ElMessage.success("人设配置已保存");
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "人设配置保存失败");
  } finally {
    savingPersona.value = false;
  }
}

async function triggerHijack(accountId: number, platform: string): Promise<void> {
  const response = await apiFetch(`/api/v1/accounts/${accountId}/login_hijack`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ platform }),
  }, LOGIN_HIJACK_TIMEOUT_MS);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "账号接管失败");
  ElMessage.success(payload.message || "账号接管窗口已拉起");
}

async function createAndHijack(): Promise<void> {
  if (creating.value) {
    ElMessage.warning("账号接管正在进行，请先完成当前扫码确认");
    return;
  }
  if (!createForm.targetCity.trim()) {
    ElMessage.warning("请输入目标城市");
    return;
  }
  if (!createForm.roleIdentity.trim()) {
    ElMessage.warning("请输入人设角色");
    return;
  }

  creating.value = true;
  hijackStage.value = "creating";
  try {
    const targetCity = createForm.targetCity.trim();
    const roleIdentity = createForm.roleIdentity.trim();
    const createResponse = await apiFetch("/api/v1/social-accounts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        merchant_id: null,
        platform: createForm.platform,
        account_uid: buildAccountUid(createForm.platform),
        display_name: `${targetCity}-${roleIdentity}`,
        login_name: null,
        target_city: targetCity,
        area_keyword: null,
        persona_config: {
          role_identity: roleIdentity,
          speaking_tone: "真实、接地气、少说空话",
          visual_style: "default",
          catchphrase: "",
          industry_type: "",
          target_audience: "",
          store_features: "",
          account_level: "normal_account",
          account_level_source: "auto",
        },
      }),
    });
    const createdAccount = await createResponse.json().catch(() => ({}));
    if (!createResponse.ok) throw new Error(createdAccount.detail || "新账号创建失败");

    await loadAccounts();
    ElMessage.success("账号资料已保存，正在拉起本地授权窗口。");
    hijackStage.value = "waiting_scan";

    try {
      ElMessage.info("正在本地安全环境中为您拉起授权窗口，请准备好手机扫码...");
      hijackStage.value = "verifying";
      await triggerHijack(createdAccount.id, createdAccount.platform);
    } catch (hijackError) {
      await loadAccounts();
      throw new Error(
        `账号已保存，但登录态还没有确认成功：${
          hijackError instanceof Error ? hijackError.message : "请点击该账号的重新授权或强制刷新状态"
        }`,
      );
    }
    createVisible.value = false;
    resetCreateForm();
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "账号创建失败");
  } finally {
    creating.value = false;
    hijackStage.value = "idle";
  }
}

async function reauthorizeAccount(account: AccountRecord): Promise<void> {
  actionKey.value = `reauthorize-${account.id}`;
  try {
    ElMessage.info("正在本地安全环境中为您拉起授权窗口，请准备好手机扫码...");
    await triggerHijack(account.id, account.platform);
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "重新授权失败");
  } finally {
    actionKey.value = "";
  }
}

async function launchEnvironment(account: AccountRecord): Promise<void> {
  actionKey.value = `environment-${account.id}`;
  try {
    const response = await apiFetch(`/api/v1/accounts/${account.id}/launch_environment`, { method: "POST" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "独立环境启动失败");
    ElMessage.success(payload.message || "独立环境已启动");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "独立环境启动失败");
  } finally {
    actionKey.value = "";
  }
}

async function refreshAccountStatus(account: AccountRecord): Promise<void> {
  actionKey.value = `refresh-${account.id}`;
  try {
    const response = await apiFetch(`/api/v1/accounts/${account.id}/refresh_status`, { method: "POST" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "账号状态刷新失败");
    ElMessage.success(payload.message || `账号状态已同步为：${authLabel(payload.auth_status || account.auth_status)}`);
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "账号状态刷新失败");
  } finally {
    actionKey.value = "";
  }
}

async function batchRefreshAccountStatus(): Promise<void> {
  if (!accounts.value.length) {
    ElMessage.warning("当前没有可体检的账号");
    return;
  }
  batchChecking.value = true;
  try {
    const response = await apiFetch("/api/v1/accounts/refresh_status_batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ account_ids: accounts.value.map((account) => account.id) }),
    }, 180000);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.detail || "账号多条体检失败");
    ElMessage.success(
      `体检完成：可发布 ${payload.connected_count ?? 0} 个，需登录 ${payload.login_failed_count ?? 0} 个，需复查 ${payload.check_timeout_count ?? 0} 个`,
    );
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "账号多条体检失败");
  } finally {
    batchChecking.value = false;
  }
}

async function removeAccount(account: AccountRecord): Promise<void> {
  if (!window.confirm(`确认删除账号 ${account.display_name || account.account_uid} 吗？`)) return;
  actionKey.value = `delete-${account.id}`;
  try {
    const response = await apiFetch(`/api/v1/social-accounts/${account.id}`, { method: "DELETE" });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "账号删除失败");
    }
    ElMessage.success("账号已删除");
    await loadAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "账号删除失败");
  } finally {
    actionKey.value = "";
  }
}

onMounted(() => {
  void loadAccounts();
});
</script>

