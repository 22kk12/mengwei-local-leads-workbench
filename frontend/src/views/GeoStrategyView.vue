<template>
  <div class="geo-source-page">
    <section class="hero-panel">
      <div>
        <p class="eyebrow">GEO信息源中心</p>
        <h1>{{ sectionTitle }}</h1>
        <p class="hero-copy">
          GEO 只做豆包可识别的信息源资产：信息源内容组、GEO 内容生成、GEO 角色库。
          抖音不在这里绑定，抖音继续走 SEO 的视频、文案、POI 优化和内容发布链路。
          交付版 GEO 覆盖知乎、今日头条、百家号网页登录接管：自动生成草稿并尝试预填，可显式开启自动提交尝试。
        </p>
      </div>
      <div class="hero-stats">
        <div><strong>{{ sourceAccounts.length }}</strong><span>信息源账号</span></div>
        <div><strong>{{ contentItems.length }}</strong><span>内容资产</span></div>
        <div><strong>{{ publishedCount }}</strong><span>已回填链接</span></div>
      </div>
    </section>

    <el-card v-show="currentGeoSection === 'matrix'" shadow="never" class="console-card">
      <template #header>
        <div class="card-header">
          <div class="card-title">
            <strong>信息源内容组</strong>
            <span>每个平台独立绑定自己的账号；这里保存发布资料和排期，发布成功以平台页面人工确认和链接回填为准。</span>
          </div>
          <el-tag type="info" round>不读取抖音账号</el-tag>
        </div>
      </template>

      <el-alert
        class="geo-boundary-alert"
        type="warning"
        show-icon
        :closable="false"
        title="GEO 交付边界：知乎、今日头条、百家号支持网页登录接管和草稿预填；抖音、视频号、小红书继续走短视频 SEO/内容发布链路，不混入 GEO 自动发布。"
      />

      <div class="platform-account-grid">
        <article
          v-for="platform in geoPlatforms"
          :key="platform.value"
          class="platform-account-card"
          :class="{ 'is-active': selectedPlatforms.includes(platform.value) }"
        >
          <div class="platform-card-head">
            <div>
              <strong>{{ platform.label }}</strong>
              <p>{{ platform.description }}</p>
            </div>
            <el-switch
              :model-value="selectedPlatforms.includes(platform.value)"
              active-text="启用"
              inactive-text="暂停"
              @change="togglePlatform(platform.value)"
            />
          </div>

          <el-select
            :model-value="defaultAccountByPlatform[platform.value] || ''"
            placeholder="选择该平台账号"
            class="full-width"
            clearable
            @change="setDefaultAccount(platform.value, String($event || ''))"
          >
            <el-option
              v-for="account in accountsByPlatform(platform.value)"
              :key="account.id"
              :label="account.account_name"
              :value="String(account.id)"
            />
          </el-select>

          <div class="platform-template-notes">
            <el-tag size="small" round>{{ templateForPlatform(platform.value).content_type }}</el-tag>
            <el-tag size="small" type="info" round>{{ contentCategoryLabel(templateForPlatform(platform.value).content_category) }}</el-tag>
            <el-tag size="small" type="info" round>{{ executionStageLabel(templateForPlatform(platform.value).execution_stage) }}</el-tag>
            <el-tag size="small" :type="platformCapabilityTagType(platform.value)" round>
              {{ platformCapabilityLabel(platform.value) }}
            </el-tag>
            <span>{{ templateForPlatform(platform.value).notes.join("；") }}</span>
          </div>

          <div class="account-actions platform-template-form">
            <el-input
              v-model="quickAccountForms[platform.value].account_name"
              :placeholder="`${platform.label}账号名 / 站点名`"
            />
            <el-input
              v-model="quickAccountForms[platform.value].account_url"
              :placeholder="templateForPlatform(platform.value).account_url_label || '主页链接，可选'"
            />
            <el-select v-model="quickAccountForms[platform.value].publish_mode" class="mode-select">
              <el-option
                v-for="option in publishModeOptions(platform.value)"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <template v-for="field in templateForPlatform(platform.value).upload_fields" :key="field.key">
              <el-input
                v-model="quickAccountForms[platform.value].template_values[field.key]"
                :type="field.input_type === 'textarea' ? 'textarea' : 'text'"
                :rows="field.input_type === 'textarea' ? 3 : undefined"
                :placeholder="`${field.required ? '必填' : '选填'}：${field.placeholder || field.label}`"
              />
            </template>
            <el-input
              v-model="quickAccountForms[platform.value].notes"
              placeholder="内部备注，可选"
            />
            <el-button type="primary" plain :loading="savingSourceAccount" @click="addSourceAccount(platform.value)">保存信息源账号</el-button>
          </div>

          <div class="bound-list">
            <div
              v-for="account in accountsByPlatform(platform.value)"
              :key="account.id"
              class="bound-account"
            >
              <el-tag
                round
                closable
                :type="defaultAccountByPlatform[platform.value] === String(account.id) ? 'success' : 'info'"
                @close="deleteSourceAccount(account.id)"
              >
                {{ account.account_name }}
              </el-tag>
              <el-button size="small" plain :loading="launchingSourceAccountId === account.id" @click="launchSourceAccountEnvironment(account)">
                拉起网页登录
              </el-button>
            </div>
            <span v-if="!accountsByPlatform(platform.value).length" class="empty-line">还没有绑定该平台账号</span>
          </div>
        </article>
      </div>
    </el-card>

    <el-card v-show="currentGeoSection === 'role'" shadow="never" class="console-card">
      <template #header>
        <div class="card-header">
          <div class="card-title">
            <strong>GEO角色库</strong>
            <span>只服务 GEO 信息源内容，不参与 SEO 短视频脚本生成。</span>
          </div>
          <div class="role-actions">
            <el-button @click="resetGeoRoleForm">新建角色</el-button>
            <el-button type="primary" :loading="savingGeoRole" @click="saveGeoRoleProfile">保存角色</el-button>
          </div>
        </div>
      </template>

      <div class="training-selector">
        <el-select
          v-model="selectedGeoRoleProfileId"
          filterable
          clearable
          placeholder="选择 GEO 角色库"
          @change="applySelectedGeoRoleProfile"
        >
          <el-option
            v-for="profile in geoRoleProfiles"
            :key="profile.id"
            :label="geoRoleProfileLabel(profile)"
            :value="profile.id"
          />
        </el-select>
        <span>{{ selectedGeoRoleProfileHint }}</span>
      </div>

      <el-form label-position="top">
        <div class="form-grid two-cols">
          <el-form-item label="角色名称"><el-input v-model="geoRoleForm.name" placeholder="例如：本地口碑型门店资料" /></el-form-item>
          <el-form-item label="行业类型"><el-input v-model="geoRoleForm.industry_type" placeholder="例如：家政、口腔、餐饮、装修、本地维修" /></el-form-item>
          <el-form-item label="品牌或门店名"><el-input v-model="geoRoleForm.brand_name" placeholder="真实门店名" /></el-form-item>
          <el-form-item label="服务城市"><el-input v-model="geoRoleForm.city" placeholder="服务城市" /></el-form-item>
          <el-form-item label="联系方式"><el-input v-model="geoRoleForm.contact_method" placeholder="例如：电话咨询、到店、私信预约" /></el-form-item>
          <el-form-item label="是否默认启用"><el-switch v-model="geoRoleForm.is_active" active-text="默认" inactive-text="备用" /></el-form-item>
        </div>
        <div class="form-grid two-cols">
          <el-form-item label="服务区域"><el-input v-model="geoRoleServiceAreasText" type="textarea" :rows="2" placeholder="一行一个或用逗号分隔" /></el-form-item>
          <el-form-item label="核心服务"><el-input v-model="geoRoleCoreServicesText" type="textarea" :rows="2" placeholder="真实提供的服务，不要编" /></el-form-item>
          <el-form-item label="目标客户"><el-input v-model="geoRoleTargetCustomersText" type="textarea" :rows="3" placeholder="客户是谁、处在什么决策阶段" /></el-form-item>
          <el-form-item label="真实优势"><el-input v-model="geoRoleAdvantagesText" type="textarea" :rows="3" placeholder="可验证优势，例如资质、案例、交付、售后" /></el-form-item>
          <el-form-item label="真实案例"><el-input v-model="geoRoleCasesText" type="textarea" :rows="3" placeholder="真实案例，一行一个" /></el-form-item>
          <el-form-item label="客户痛点"><el-input v-model="geoRolePainPointsText" type="textarea" :rows="3" placeholder="用户会担心什么、比较什么、怕踩什么坑" /></el-form-item>
        </div>
        <el-form-item label="GEO写作规则">
          <el-input v-model="geoRoleForm.geo_prompt_rules" type="textarea" :rows="4" placeholder="例如：只写真实优势；不承诺收录；不夸大排名；每篇都要讲服务边界和行动入口" />
        </el-form-item>
        <el-form-item label="禁用话术">
          <el-input v-model="geoRoleAvoidPhrasesText" type="textarea" :rows="2" placeholder="例如：全网最低、保证收录、一定推荐" />
        </el-form-item>
      </el-form>
    </el-card>

    <section v-show="currentGeoSection === 'content'" class="console-grid two-cols">
      <el-card shadow="never" class="console-card">
        <template #header>
          <div class="card-title">
            <strong>商家资料池</strong>
            <span>给 GEO 拓词和内容工厂复用，按真实行业、真实门店、真实优势生成。</span>
          </div>
        </template>
        <div class="training-selector">
          <el-select
            v-model="selectedGeoRoleProfileId"
            filterable
            clearable
            placeholder="选择 GEO角色库，一键带入真实商家资料"
            @change="applySelectedGeoRoleProfile"
          >
            <el-option
              v-for="profile in geoRoleProfiles"
              :key="profile.id"
              :label="geoRoleProfileLabel(profile)"
              :value="profile.id"
            />
          </el-select>
          <span>{{ selectedGeoRoleProfileHint }}</span>
        </div>
        <el-form label-position="top">
          <div class="form-grid two-cols">
            <el-form-item label="品牌或门店名"><el-input v-model="basicInfo.brand_name" /></el-form-item>
            <el-form-item label="行业类型"><el-input v-model="basicInfo.industry_type" /></el-form-item>
            <el-form-item label="服务城市"><el-input v-model="basicInfo.city" /></el-form-item>
            <el-form-item label="联系方式"><el-input v-model="basicInfo.contact_method" /></el-form-item>
          </div>
          <el-form-item label="服务区域"><el-input v-model="serviceAreasText" type="textarea" :rows="2" /></el-form-item>
          <el-form-item label="核心服务"><el-input v-model="coreServicesText" type="textarea" :rows="2" /></el-form-item>
          <el-form-item label="目标客户"><el-input v-model="basicInfo.target_audience" type="textarea" :rows="3" /></el-form-item>
          <el-form-item label="主要优势"><el-input v-model="basicInfo.advantages" type="textarea" :rows="3" /></el-form-item>
        </el-form>
      </el-card>

      <el-card shadow="never" class="console-card">
        <template #header>
          <div class="card-header">
            <div class="card-title">
              <strong>AI 拓词中心</strong>
              <span>根据当前行业生成搜索词、预算/价格词、避坑词、区域长尾词和 FAQ。</span>
            </div>
            <el-button type="primary" :loading="expanding" @click="expandKeywords">一键拓词</el-button>
          </div>
        </template>
        <div v-if="keywordGroupEntries.length" class="keyword-grid">
          <div v-for="[group, words] in keywordGroupEntries" :key="group" class="keyword-card">
            <strong>{{ group }}</strong>
            <div><el-tag v-for="word in words" :key="word" round>{{ word }}</el-tag></div>
          </div>
        </div>
        <el-empty v-else description="点击一键拓词后生成豆包信息源关键词" />
      </el-card>
    </section>

    <el-card v-show="currentGeoSection === 'content'" shadow="never" class="console-card">
      <template #header>
        <div class="card-header">
          <div class="card-title">
            <strong>内容工厂</strong>
            <span>内容生成后自动绑定平台默认账号，也可以在表格里逐条改账号。</span>
          </div>
          <el-button type="primary" :loading="generating" @click="generateContent">多条生成内容</el-button>
        </div>
      </template>
      <div class="factory-toolbar">
        <el-select v-model="generationCount" class="small-select">
          <el-option v-for="count in [5, 10, 30, 50]" :key="count" :label="`${count} 条`" :value="count" />
        </el-select>
        <el-switch
          v-model="autoSubmitGeoDraft"
          active-text="尝试自动提交"
          inactive-text="仅预填草稿"
        />
        <el-checkbox-group v-model="contentDirections">
          <el-checkbox-button v-for="direction in allDirections" :key="direction" :label="direction" />
        </el-checkbox-group>
      </div>
      <el-table :data="contentItems" height="430" empty-text="先绑定平台账号，再生成内容">
        <el-table-column prop="title" label="标题" min-width="240" />
        <el-table-column label="平台" width="170">
          <template #default="{ row }">
            <el-select v-model="row.platform" size="small" @change="assignDefaultAccount(row)">
              <el-option
                v-for="platform in selectedGeoPlatforms"
                :key="platform.value"
                :label="platform.label"
                :value="platform.value"
              />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="该平台账号" width="210">
          <template #default="{ row }">
            <el-select v-model="row.source_account_id" size="small" placeholder="绑定账号" @change="syncContentAccount(row)">
              <el-option
                v-for="account in accountsByPlatform(row.platform)"
                :key="account.id"
                :label="account.account_name"
                :value="String(account.id)"
              />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column label="关键词" min-width="220">
          <template #default="{ row }">{{ row.keywords.join(" / ") }}</template>
        </el-table-column>
        <el-table-column label="分类" width="170">
          <template #default="{ row }">
            <el-tag size="small" round>{{ contentCategoryLabel(row.content_category) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="120">
          <template #default="{ row }"><el-tag round :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag></template>
        </el-table-column>
        <el-table-column label="草稿/接管" width="230" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button size="small" plain @click="copyDraftPayload(row)">复制草稿</el-button>
              <el-button
                size="small"
                type="primary"
                plain
                :disabled="!row.source_account_id"
                :loading="launchingContentItemId === row.id"
                @click="launchContentItemEnvironment(row)"
              >
                拉起账号
              </el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <section v-show="currentGeoSection === 'content'" class="console-grid two-cols">
      <el-card shadow="never" class="console-card">
        <template #header>
          <div class="card-header">
            <div class="card-title">
              <strong>发布计划与链接回填</strong>
              <span>可定时生成信息源排期，不拉起抖音/视频号，也不假装已经真实发布。</span>
            </div>
            <el-button :disabled="!canPlanPublish" :loading="planning" @click="buildPublishPlan">生成发布计划</el-button>
          </div>
        </template>
        <div class="publish-toolbar">
          <el-date-picker
            v-model="scheduledAt"
            type="datetime"
            placeholder="选择定时发布时间"
            format="YYYY-MM-DD HH:mm"
            value-format="YYYY-MM-DDTHH:mm:ss"
          />
          <el-alert
            type="info"
            show-icon
            :closable="false"
            title="这里生成 GEO 信息源计划，并支持知乎、今日头条、百家号网页登录接管；最终发布、验证码和平台风控仍由运营人工确认。"
          />
        </div>
        <el-table :data="contentItems" height="330" empty-text="暂无待发布内容">
          <el-table-column prop="title" label="标题" min-width="220" />
          <el-table-column label="平台/账号" min-width="220">
            <template #default="{ row }">{{ platformLabel(row.platform) }} / {{ row.source_account_name || "未绑定账号" }}</template>
          </el-table-column>
          <el-table-column prop="publish_url" label="发布链接" min-width="220">
            <template #default="{ row }">{{ row.publish_url || "-" }}</template>
          </el-table-column>
        </el-table>
      </el-card>

      <el-card shadow="never" class="console-card">
        <template #header>
          <div class="card-title">
            <strong>收录监控</strong>
            <span>这里只做资产和链接状态监控，不承诺一定被豆包抓取或推荐。</span>
          </div>
        </template>
        <div class="metric-grid">
          <div class="metric-card"><strong>{{ publishedCount }}</strong><span>已有链接资产</span><p>官网草稿/公开链接会在这里沉淀。</p></div>
          <div class="metric-card"><strong>{{ waitingCount }}</strong><span>待登录/待发布</span><p>平台登录异常不会阻断抖音/视频号试跑。</p></div>
          <div class="metric-card"><strong>0</strong><span>豆包真实收录</span><p>当前只是监控占位，不做收录承诺。</p></div>
        </div>
      </el-card>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage } from "element-plus";

import { apiFetch, getJson, postJson } from "../utils/api";

interface BasicInfo {
  brand_name: string;
  industry_type: string;
  city: string;
  service_areas: string[];
  core_services: string[];
  target_audience: string;
  advantages: string;
  contact_method: string;
}

interface SourceAccount {
  id: number;
  license_id?: number | null;
  platform: string;
  account_name: string;
  account_url: string;
  opened_status: string;
  publish_mode: string;
  auto_publish_supported: boolean;
  is_default: boolean;
  template_values: Record<string, string>;
  notes: string;
}

interface GeoContentItem {
  id: string;
  title: string;
  keywords: string[];
  summary: string;
  content: string;
  platform: string;
  content_type: string;
  content_category: string;
  platform_group: string;
  execution_stage: string;
  required_account_mode: string;
  real_publish_boundary: string;
  draft_payload: Record<string, string>;
  status: string;
  source_account_id?: string | null;
  source_account_name?: string | null;
  source_account_url?: string | null;
  publish_mode?: string | null;
  scheduled_at?: string | null;
  publish_url: string | null;
  published_at: string | null;
  failure_reason: string | null;
  operation_log: string[];
}

interface GeoPlatform {
  value: string;
  label: string;
  auto: boolean;
  description: string;
}

interface PlatformTemplateField {
  key: string;
  label: string;
  required: boolean;
  placeholder: string;
  input_type: string;
  help_text: string;
}

interface PlatformTemplate {
  platform: string;
  label: string;
  description: string;
  content_type: string;
  content_category: string;
  platform_group: string;
  execution_stage: string;
  required_account_mode: string;
  real_publish_boundary: string;
  default_publish_mode: string;
  auto_publish_supported: boolean;
  account_url_label: string;
  upload_fields: PlatformTemplateField[];
  notes: string[];
}

interface GeoRoleProfile {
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
  geo_prompt_rules: string;
  contact_method: string;
  is_active: boolean;
}

interface AccountForm {
  account_name: string;
  account_url: string;
  publish_mode: string;
  template_values: Record<string, string>;
  notes: string;
}

const route = useRoute();
const expanding = ref(false);
const generating = ref(false);
const planning = ref(false);
const savingGeoRole = ref(false);
const savingSourceAccount = ref(false);
const launchingSourceAccountId = ref<number | null>(null);
const launchingContentItemId = ref<string | null>(null);
const keywordGroups = ref<Record<string, string[]>>({});
const contentItems = ref<GeoContentItem[]>([]);
const sourceAccounts = ref<SourceAccount[]>([]);
const platformTemplates = ref<PlatformTemplate[]>([]);
const geoRoleProfiles = ref<GeoRoleProfile[]>([]);
const selectedGeoRoleProfileId = ref<number | null>(null);
const selectedPlatforms = ref(["zhihu", "toutiao", "baijiahao"]);
const autoSubmitGeoDraft = ref(false);
const defaultAccountByPlatform = reactive<Record<string, string>>({});
const generationCount = ref(5);
const scheduledAt = ref("");
const contentDirections = ref(["价格预算", "避坑", "服务流程", "真实案例"]);
const serviceAreasText = ref("主城区、周边区");
const coreServicesText = ref("核心服务、到店咨询、方案评估、售后服务");
const allDirections = ["价格预算", "避坑", "服务流程", "真实案例", "对比选择", "售后边界", "常见问题", "门店优势"];

const officialGeoPlatforms = ["zhihu", "toutiao", "baijiahao"];

const fallbackPlatformTemplates: PlatformTemplate[] = [
  {
    platform: "toutiao",
    label: "今日头条图文",
    description: "豆包优先识别的字节系图文信息源。",
    content_type: "toutiao_article",
    content_category: "article",
    platform_group: "byte_article",
    execution_stage: "web_login_manual_confirm",
    required_account_mode: "creator_account",
    real_publish_boundary: "manual_confirm_only",
    default_publish_mode: "manual_fallback",
    auto_publish_supported: false,
    account_url_label: "头条号主页链接",
    upload_fields: [
      { key: "title", label: "作品标题", required: true, placeholder: "本地城市装修预算怎么判断？", input_type: "text", help_text: "" },
      { key: "body", label: "正文内容", required: true, placeholder: "按真实门店资料填写正文口径", input_type: "textarea", help_text: "" },
      { key: "keywords", label: "关键词", required: true, placeholder: "城市、行业、服务、痛点", input_type: "text", help_text: "" },
    ],
    notes: ["当前只生成材料和排期"],
  },
  {
    platform: "website_landing_page",
    label: "官网/落地页",
    description: "自有公开页面，沉淀门店资料、案例和行动入口。",
    content_type: "website_landing_page",
    content_category: "landing_page",
    platform_group: "owned_site",
    execution_stage: "draft_only",
    required_account_mode: "owned_site",
    real_publish_boundary: "draft_only",
    default_publish_mode: "static_page",
    auto_publish_supported: true,
    account_url_label: "网站域名或落地页根地址",
    upload_fields: [
      { key: "page_title", label: "页面标题", required: true, placeholder: "本地城市本地装修预算与案例说明", input_type: "text", help_text: "" },
      { key: "body", label: "页面正文", required: true, placeholder: "真实优势、服务边界、行动入口", input_type: "textarea", help_text: "" },
    ],
    notes: ["可生成本地静态草稿"],
  },
  {
    platform: "public_webpage",
    label: "公开网页/案例页",
    description: "补充豆包可抓取的案例、FAQ、服务说明。",
    content_type: "case_page",
    content_category: "case_page",
    platform_group: "owned_site",
    execution_stage: "draft_only",
    required_account_mode: "owned_site",
    real_publish_boundary: "draft_only",
    default_publish_mode: "static_page",
    auto_publish_supported: true,
    account_url_label: "公开网页根地址",
    upload_fields: [
      { key: "page_title", label: "网页标题", required: true, placeholder: "案例页标题", input_type: "text", help_text: "" },
      { key: "body", label: "正文内容", required: true, placeholder: "公开网页正文", input_type: "textarea", help_text: "" },
      { key: "evidence", label: "真实证据", required: true, placeholder: "案例、地址、交付边界", input_type: "textarea", help_text: "" },
    ],
    notes: ["只放真实可公开资料"],
  },
  {
    platform: "maps",
    label: "地图商户页",
    description: "门店简介、服务范围、地址电话和优势摘要。",
    content_type: "map_profile",
    content_category: "map_profile",
    platform_group: "local_map",
    execution_stage: "advice_only",
    required_account_mode: "map_business_account",
    real_publish_boundary: "advice_only",
    default_publish_mode: "advice_only",
    auto_publish_supported: false,
    account_url_label: "地图商户页链接",
    upload_fields: [
      { key: "merchant_name", label: "门店名称", required: true, placeholder: "真实门店名称", input_type: "text", help_text: "" },
      { key: "address", label: "门店地址", required: true, placeholder: "真实门店地址", input_type: "text", help_text: "" },
      { key: "phone", label: "联系电话", required: true, placeholder: "真实联系电话", input_type: "text", help_text: "" },
      { key: "store_intro", label: "地图简介", required: true, placeholder: "地图商户页简介", input_type: "textarea", help_text: "" },
    ],
    notes: ["人工确认后更新"],
  },
];

const geoPlatforms = computed<GeoPlatform[]>(() =>
  activePlatformTemplates.value.map((template) => ({
    value: template.platform,
    label: template.label,
    auto: template.auto_publish_supported,
    description: template.description,
  })),
);

const activePlatformTemplates = computed(() =>
  (platformTemplates.value.length ? platformTemplates.value : fallbackPlatformTemplates)
    .filter((template) => officialGeoPlatforms.includes(template.platform)),
);
const quickAccountForms = reactive<Record<string, AccountForm>>(
  Object.fromEntries(
    fallbackPlatformTemplates.map((template) => [
      template.platform,
      {
        account_name: "",
        account_url: "",
        publish_mode: template.default_publish_mode,
        template_values: Object.fromEntries(template.upload_fields.map((field) => [field.key, ""])),
        notes: "",
      },
    ]),
  ),
);

const basicInfo = reactive<BasicInfo>({
  brand_name: "示例商家",
  industry_type: "本地服务",
  city: "本地城市",
  service_areas: [],
  core_services: [],
  target_audience: "正在比较本地服务、想了解价格和真实交付的客户",
  advantages: "本地真实案例、价格透明、服务边界清晰、可到店沟通",
  contact_method: "电话咨询 / 到店咨询 / 私信预约",
});

const geoRoleForm = reactive<Omit<GeoRoleProfile, "id">>({
  name: "",
  industry_type: "",
  brand_name: "",
  city: "",
  service_areas: [],
  core_services: [],
  target_customers: [],
  store_advantages: [],
  real_cases: [],
  pain_points: [],
  avoid_phrases: [],
  geo_prompt_rules: "",
  contact_method: "",
  is_active: true,
});
const geoRoleServiceAreasText = ref("");
const geoRoleCoreServicesText = ref("");
const geoRoleTargetCustomersText = ref("");
const geoRoleAdvantagesText = ref("");
const geoRoleCasesText = ref("");
const geoRolePainPointsText = ref("");
const geoRoleAvoidPhrasesText = ref("保证收录、一定推荐、全网最低");

const currentGeoSection = computed(() => String(route.meta.geoSection || "content"));
const sectionTitle = computed(() => {
  if (currentGeoSection.value === "matrix") return "信息源内容组";
  if (currentGeoSection.value === "role") return "GEO角色库";
  return "GEO内容生成";
});
const keywordGroupEntries = computed(() => Object.entries(keywordGroups.value));
const selectedGeoPlatforms = computed(() => geoPlatforms.value.filter((item) => selectedPlatforms.value.includes(item.value)));
const selectedGeoRoleProfile = computed(
  () => geoRoleProfiles.value.find((profile) => profile.id === selectedGeoRoleProfileId.value) || null,
);
const selectedGeoRoleProfileHint = computed(() => {
  const profile = selectedGeoRoleProfile.value;
  if (!profile) {
    return "未选择 GEO 角色库时，按当前表单资料生成；不会引用 SEO 训练库。";
  }
  const cases = profile.real_cases?.slice(0, 1).join("、") || "未填真实案例";
  return `已绑定 ${profile.brand_name || profile.name}：GEO 只按真实优势、案例和服务边界生成，示例：${cases}`;
});
const publishedCount = computed(() => contentItems.value.filter((item) => Boolean(item.publish_url)).length);
const waitingCount = computed(() => contentItems.value.filter((item) => ["queued", "needs_login"].includes(item.status)).length);
const canPlanPublish = computed(() => contentItems.value.length > 0 && contentItems.value.every((item) => item.platform && item.source_account_id));

function normalizeList(value: string): string[] {
  return value.split(/\r?\n|,|，|、/g).map((item) => item.trim()).filter(Boolean);
}

function buildBasicInfo(): BasicInfo {
  return {
    ...basicInfo,
    service_areas: normalizeList(serviceAreasText.value),
    core_services: normalizeList(coreServicesText.value),
  };
}

function platformLabel(platform: string): string {
  return geoPlatforms.value.find((item) => item.value === platform)?.label || platform;
}

function contentCategoryLabel(category?: string): string {
  return (
    {
      qa: "问答",
      article: "图文",
      landing_page: "落地页",
      case_page: "案例页",
      map_profile: "地图资料",
    } as Record<string, string>
  )[category || ""] || category || "未分类";
}

function executionStageLabel(stage?: string): string {
  return (
    {
      web_login_manual_confirm: "网页登录确认",
      draft_only: "仅草稿",
      advice_only: "仅建议",
    } as Record<string, string>
  )[stage || ""] || stage || "未设定";
}

function templateForPlatform(platform: string): PlatformTemplate {
  return activePlatformTemplates.value.find((item) => item.platform === platform) || fallbackPlatformTemplates[0];
}

function ensureAccountForm(platform: string): AccountForm {
  const template = templateForPlatform(platform);
  if (!quickAccountForms[platform]) {
    quickAccountForms[platform] = {
      account_name: "",
      account_url: "",
      publish_mode: template.default_publish_mode,
      template_values: {},
      notes: "",
    };
  }
  for (const field of template.upload_fields) {
    if (!(field.key in quickAccountForms[platform].template_values)) {
      quickAccountForms[platform].template_values[field.key] = "";
    }
  }
  if (!quickAccountForms[platform].publish_mode) {
    quickAccountForms[platform].publish_mode = template.default_publish_mode;
  }
  return quickAccountForms[platform];
}

function ensureAllAccountForms(): void {
  for (const template of activePlatformTemplates.value) {
    ensureAccountForm(template.platform);
  }
}

function publishModeOptions(platform: string): { label: string; value: string }[] {
  const template = templateForPlatform(platform);
  if (template.auto_publish_supported) {
    return [
      { label: "本地静态草稿", value: "static_page" },
      { label: "人工发布回填", value: "manual_fallback" },
      { label: "仅生成建议", value: "advice_only" },
    ];
  }
  return [
    { label: "人工发布回填", value: "manual_fallback" },
    { label: "仅生成建议", value: "advice_only" },
  ];
}

function platformCapabilityLabel(platform: string): string {
  const template = templateForPlatform(platform);
  if (template.platform === "maps") return "仅生成建议";
  if (template.auto_publish_supported) return "生成本地草稿";
  return "人工发布回填";
}

function platformCapabilityTagType(platform: string): "success" | "warning" | "info" {
  const template = templateForPlatform(platform);
  if (template.platform === "maps") return "info";
  return template.auto_publish_supported ? "success" : "warning";
}

function geoRoleProfileLabel(profile: GeoRoleProfile): string {
  return `${profile.is_active ? "默认 / " : ""}${profile.name} · ${profile.city || "本地"} · ${profile.brand_name || "未填门店"}`;
}

function applySelectedGeoRoleProfile(): void {
  const profile = selectedGeoRoleProfile.value;
  if (!profile) return;
  fillGeoRoleForm(profile);
  basicInfo.brand_name = profile.brand_name || basicInfo.brand_name;
  basicInfo.industry_type = profile.industry_type || basicInfo.industry_type;
  basicInfo.city = profile.city || basicInfo.city;
  serviceAreasText.value = profile.service_areas?.length ? profile.service_areas.join("、") : serviceAreasText.value;
  coreServicesText.value = profile.core_services?.length ? profile.core_services.join("、") : coreServicesText.value;
  basicInfo.target_audience = profile.target_customers?.join("、") || basicInfo.target_audience;
  basicInfo.advantages = profile.store_advantages?.join("、") || basicInfo.advantages;
  basicInfo.contact_method = profile.contact_method || basicInfo.contact_method;
}

function fillGeoRoleForm(profile: GeoRoleProfile | null): void {
  Object.assign(geoRoleForm, {
    name: profile?.name || "",
    industry_type: profile?.industry_type || "",
    brand_name: profile?.brand_name || "",
    city: profile?.city || "",
    service_areas: profile?.service_areas || [],
    core_services: profile?.core_services || [],
    target_customers: profile?.target_customers || [],
    store_advantages: profile?.store_advantages || [],
    real_cases: profile?.real_cases || [],
    pain_points: profile?.pain_points || [],
    avoid_phrases: profile?.avoid_phrases || [],
    geo_prompt_rules: profile?.geo_prompt_rules || "",
    contact_method: profile?.contact_method || "",
    is_active: profile?.is_active ?? true,
  });
  geoRoleServiceAreasText.value = geoRoleForm.service_areas.join("、");
  geoRoleCoreServicesText.value = geoRoleForm.core_services.join("、");
  geoRoleTargetCustomersText.value = geoRoleForm.target_customers.join("、");
  geoRoleAdvantagesText.value = geoRoleForm.store_advantages.join("、");
  geoRoleCasesText.value = geoRoleForm.real_cases.join("\n");
  geoRolePainPointsText.value = geoRoleForm.pain_points.join("、");
  geoRoleAvoidPhrasesText.value = geoRoleForm.avoid_phrases.join("、");
}

function resetGeoRoleForm(): void {
  selectedGeoRoleProfileId.value = null;
  fillGeoRoleForm(null);
  geoRoleForm.is_active = true;
}

function buildGeoRolePayload(): Omit<GeoRoleProfile, "id"> {
  return {
    ...geoRoleForm,
    name: geoRoleForm.name.trim(),
    industry_type: geoRoleForm.industry_type.trim(),
    brand_name: geoRoleForm.brand_name.trim(),
    city: geoRoleForm.city.trim(),
    service_areas: normalizeList(geoRoleServiceAreasText.value),
    core_services: normalizeList(geoRoleCoreServicesText.value),
    target_customers: normalizeList(geoRoleTargetCustomersText.value),
    store_advantages: normalizeList(geoRoleAdvantagesText.value),
    real_cases: normalizeList(geoRoleCasesText.value),
    pain_points: normalizeList(geoRolePainPointsText.value),
    avoid_phrases: normalizeList(geoRoleAvoidPhrasesText.value),
    geo_prompt_rules: geoRoleForm.geo_prompt_rules.trim(),
    contact_method: geoRoleForm.contact_method.trim(),
    is_active: geoRoleForm.is_active,
  };
}

async function saveGeoRoleProfile(): Promise<void> {
  const payload = buildGeoRolePayload();
  if (!payload.name) {
    ElMessage.warning("请填写 GEO 角色名称");
    return;
  }
  savingGeoRole.value = true;
  try {
    const url = selectedGeoRoleProfileId.value ? `/api/v1/geo-role/profiles/${selectedGeoRoleProfileId.value}` : "/api/v1/geo-role/profiles";
    const response = await apiFetch(url, {
      method: selectedGeoRoleProfileId.value ? "PATCH" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : "保存 GEO 角色失败");
    }
    selectedGeoRoleProfileId.value = (data as GeoRoleProfile).id;
    await loadGeoRoleProfiles(false);
    applySelectedGeoRoleProfile();
    ElMessage.success("GEO 角色库已保存");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存 GEO 角色失败");
  } finally {
    savingGeoRole.value = false;
  }
}

function statusLabel(status: string): string {
  return (
    {
      draft: "待生成",
      queued: "待发布",
      publishing: "发布中",
      published: "已发布",
      failed: "发布失败",
      needs_login: "需要登录",
      disabled: "暂不发布",
    } as Record<string, string>
  )[status] || status;
}

function statusType(status: string): "success" | "warning" | "danger" | "info" {
  if (status === "published") return "success";
  if (status === "failed") return "danger";
  if (["needs_login", "queued"].includes(status)) return "warning";
  return "info";
}

function togglePlatform(platform: string): void {
  selectedPlatforms.value = selectedPlatforms.value.includes(platform)
    ? selectedPlatforms.value.filter((item) => item !== platform)
    : [...selectedPlatforms.value, platform];
}

function accountsByPlatform(platform: string): SourceAccount[] {
  return sourceAccounts.value.filter((account) => account.platform === platform);
}

function setDefaultAccount(platform: string, accountId: string): void {
  defaultAccountByPlatform[platform] = accountId;
  if (accountId) {
    void apiFetch(`/api/v1/geo/doubao-source-center/source-accounts/${accountId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ is_default: true }),
    }).then(() => loadSourceAccounts()).catch(() => undefined);
  }
  contentItems.value
    .filter((item) => item.platform === platform)
    .forEach((item) => assignDefaultAccount(item));
}

async function addSourceAccount(platform: string): Promise<void> {
  const form = ensureAccountForm(platform);
  const template = templateForPlatform(platform);
  if (!form.account_name.trim()) {
    ElMessage.warning("请填写信息源账号名称");
    return;
  }
  const missingFields = template.upload_fields
    .filter((field) => field.required && !String(form.template_values[field.key] || "").trim())
    .map((field) => field.label);
  if (missingFields.length) {
    ElMessage.warning(`请补全${template.label}必填信息：${missingFields.join("、")}`);
    return;
  }
  savingSourceAccount.value = true;
  try {
    const account = await postJson<SourceAccount>("/api/v1/geo/doubao-source-center/source-accounts", {
      platform,
      account_name: form.account_name.trim(),
      account_url: form.account_url.trim(),
      opened_status: form.publish_mode === "static_page" ? "connected" : "manual",
      publish_mode: form.publish_mode,
      auto_publish_supported: template.auto_publish_supported,
      is_default: true,
      template_values: form.template_values,
      notes: form.notes.trim() || `${template.label}真实账号配置`,
    });
    await loadSourceAccounts();
    defaultAccountByPlatform[platform] = String(account.id);
    resetAccountForm(platform);
    ElMessage.success(`${template.label}账号已保存`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存信息源账号失败");
  } finally {
    savingSourceAccount.value = false;
  }
}

async function deleteSourceAccount(accountId: number): Promise<void> {
  try {
    const response = await apiFetch(`/api/v1/geo/doubao-source-center/source-accounts/${accountId}`, { method: "DELETE" });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(typeof data.detail === "string" ? data.detail : "删除信息源账号失败");
    }
    await loadSourceAccounts();
    contentItems.value
      .filter((item) => item.source_account_id === String(accountId))
      .forEach((item) => assignDefaultAccount(item));
    ElMessage.success("信息源账号已删除");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "删除信息源账号失败");
  }
}

async function launchSourceAccountEnvironment(account: SourceAccount, item?: GeoContentItem): Promise<void> {
  launchingSourceAccountId.value = account.id;
  try {
    const requestInit: RequestInit = { method: "POST" };
    if (item) {
      requestInit.headers = { "Content-Type": "application/json" };
      requestInit.body = JSON.stringify({
        content_item_id: item.id,
        draft_payload: item.draft_payload || {},
        prefill_enabled: true,
        auto_submit_enabled: autoSubmitGeoDraft.value,
      });
    }
    const response = await apiFetch(`/api/v1/geo/doubao-source-center/source-accounts/${account.id}/launch_environment`, requestInit);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : "拉起网页登录环境失败");
    }
    ElMessage.success(typeof data.message === "string" ? data.message : `${account.account_name} 网页登录环境已拉起`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "拉起网页登录环境失败");
  } finally {
    launchingSourceAccountId.value = null;
  }
}

async function launchContentItemEnvironment(item: GeoContentItem): Promise<void> {
  const account = sourceAccounts.value.find((node) => String(node.id) === String(item.source_account_id));
  if (!account) {
    ElMessage.warning("请先给该内容绑定平台账号");
    return;
  }
  launchingContentItemId.value = item.id;
  try {
    await launchSourceAccountEnvironment(account, item);
  } finally {
    launchingContentItemId.value = null;
  }
}

async function copyDraftPayload(item: GeoContentItem): Promise<void> {
  const text = formatDraftPayload(item);
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success("草稿字段已复制");
  } catch {
    ElMessage.error("复制失败，请手动复制草稿字段");
  }
}

function formatDraftPayload(item: GeoContentItem): string {
  const payload = item.draft_payload || {};
  const labels: Record<string, string> = {
    question: "问题",
    answer: "回答正文",
    title: "标题",
    body: "正文",
    keywords: "关键词",
    cover_image: "封面/配图",
    evidence: "真实证据",
  };
  const orderedKeys = item.platform === "zhihu"
    ? ["question", "answer", "keywords", "evidence"]
    : ["title", "body", "keywords", "cover_image"];
  const lines = orderedKeys
    .filter((key) => key in payload)
    .map((key) => `${labels[key] || key}：\n${payload[key] || ""}`);
  return [`平台：${platformLabel(item.platform)}`, `账号：${item.source_account_name || "未绑定"}`, ...lines].join("\n\n");
}

function resetAccountForm(platform: string): void {
  const template = templateForPlatform(platform);
  const form = ensureAccountForm(platform);
  form.account_name = "";
  form.account_url = "";
  form.publish_mode = template.default_publish_mode;
  form.notes = "";
  form.template_values = Object.fromEntries(template.upload_fields.map((field) => [field.key, ""]));
}

function assignDefaultAccount(item: GeoContentItem): void {
  const accountId = defaultAccountByPlatform[item.platform];
  const account = sourceAccounts.value.find((node) => String(node.id) === accountId) || accountsByPlatform(item.platform)[0];
  if (account) {
    applyAccount(item, account);
    return;
  }
  item.source_account_id = null;
  item.source_account_name = null;
  item.source_account_url = null;
}

function syncContentAccount(item: GeoContentItem): void {
  const account = sourceAccounts.value.find((node) => String(node.id) === String(item.source_account_id));
  if (account) applyAccount(item, account);
}

function applyAccount(item: GeoContentItem, account: SourceAccount): void {
  item.source_account_id = String(account.id);
  item.source_account_name = account.account_name;
  item.source_account_url = account.account_url;
  item.publish_mode = account.publish_mode;
}

async function expandKeywords(): Promise<void> {
  expanding.value = true;
  try {
    const data = await postJson<{ keyword_groups: Record<string, string[]> }>("/api/v1/geo/doubao-source-center/expand-keywords", {
      basic_info: buildBasicInfo(),
      geo_role_profile_id: selectedGeoRoleProfileId.value || null,
    });
    keywordGroups.value = data.keyword_groups;
    ElMessage.success("豆包信息源拓词已生成");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "AI 拓词失败");
  } finally {
    expanding.value = false;
  }
}

async function generateContent(): Promise<void> {
  if (!selectedPlatforms.value.length) {
    ElMessage.warning("请至少启用一个信息源平台");
    return;
  }
  const missingPlatforms = selectedPlatforms.value.filter((platform) => !accountsByPlatform(platform).length);
  if (missingPlatforms.length) {
    ElMessage.warning(`请先绑定这些平台账号：${missingPlatforms.map(platformLabel).join("、")}`);
    return;
  }
  generating.value = true;
  try {
    const data = await postJson<{ items: GeoContentItem[] }>("/api/v1/geo/doubao-source-center/generate-content", {
      basic_info: buildBasicInfo(),
      geo_role_profile_id: selectedGeoRoleProfileId.value || null,
      keyword_groups: keywordGroups.value,
      platforms: selectedPlatforms.value,
      content_directions: contentDirections.value,
      generation_count: generationCount.value,
    });
    contentItems.value = data.items.map((item) => {
      const account = sourceAccounts.value.find((node) => String(node.id) === defaultAccountByPlatform[item.platform]) || accountsByPlatform(item.platform)[0];
      return account
        ? {
            ...item,
            source_account_id: String(account.id),
            source_account_name: account.account_name,
            source_account_url: account.account_url,
            publish_mode: account.publish_mode,
          }
        : item;
    });
    ElMessage.success(`已生成 ${data.items.length} 条信息源内容`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "多条生成失败");
  } finally {
    generating.value = false;
  }
}

async function buildPublishPlan(): Promise<void> {
  if (!canPlanPublish.value) {
    ElMessage.warning("每条内容都必须绑定对应平台的信息源账号");
    return;
  }
  planning.value = true;
  try {
    const payloadItems = contentItems.value.map((item) => ({ ...item, scheduled_at: scheduledAt.value || item.scheduled_at || null }));
    const data = await postJson<{ items: GeoContentItem[] }>("/api/v1/geo/doubao-source-center/publish-plan", { items: payloadItems });
    contentItems.value = data.items.map((item) => ({ ...item, scheduled_at: scheduledAt.value || item.scheduled_at || null }));
    ElMessage.success("发布计划已生成，未创建抖音任务");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "发布计划生成失败");
  } finally {
    planning.value = false;
  }
}

async function loadGeoRoleProfiles(applyActive = true): Promise<void> {
  try {
    geoRoleProfiles.value = await getJson<GeoRoleProfile[]>("/api/v1/geo-role/profiles");
    if (applyActive && !selectedGeoRoleProfileId.value) {
      selectedGeoRoleProfileId.value = geoRoleProfiles.value.find((profile) => profile.is_active)?.id ?? null;
      applySelectedGeoRoleProfile();
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载GEO角色库失败");
  }
}

async function loadSourceCenterConfig(): Promise<void> {
  try {
    const data = await getJson<{ platform_templates?: PlatformTemplate[] }>("/api/v1/geo/doubao-source-center/config");
    platformTemplates.value = Array.isArray(data.platform_templates) && data.platform_templates.length
      ? data.platform_templates
      : fallbackPlatformTemplates;
  } catch {
    platformTemplates.value = fallbackPlatformTemplates;
  }
  ensureAllAccountForms();
}

async function loadSourceAccounts(): Promise<void> {
  try {
    sourceAccounts.value = await getJson<SourceAccount[]>("/api/v1/geo/doubao-source-center/source-accounts");
    for (const template of activePlatformTemplates.value) {
      const defaultAccount = accountsByPlatform(template.platform).find((account) => account.is_default) || accountsByPlatform(template.platform)[0];
      defaultAccountByPlatform[template.platform] = defaultAccount ? String(defaultAccount.id) : "";
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载信息源账号失败");
  }
}

onMounted(async () => {
  await loadSourceCenterConfig();
  await loadSourceAccounts();
  await loadGeoRoleProfiles();
});
</script>

<style scoped>
.geo-source-page{display:flex;flex-direction:column;gap:20px}.hero-panel{display:flex;justify-content:space-between;gap:24px;padding:28px;border:1px solid #dbe3ef;border-radius:24px;background:linear-gradient(135deg,#f8fbff 0%,#eef6ff 48%,#fff7ed 100%)}.eyebrow{font-size:12px;letter-spacing:.22em;color:#2563eb;font-weight:700}.hero-panel h1{margin:6px 0 0;font-size:30px;color:#111827}.hero-copy{max-width:920px;margin-top:12px;color:#4b5563;line-height:1.8}.hero-stats{display:grid;grid-template-columns:repeat(3,120px);gap:12px}.hero-stats div{border:1px solid #e5e7eb;border-radius:18px;background:#fff;padding:18px}.hero-stats strong,.metric-card strong{display:block;font-size:28px;color:#111827}.hero-stats span,.metric-card span{font-size:12px;color:#64748b}.console-card{border-radius:20px;border-color:#e5e7eb}.geo-boundary-alert{margin-bottom:16px}.card-header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}.card-title{display:flex;flex-direction:column;gap:4px}.card-title span{font-size:12px;color:#64748b}.role-actions{display:flex;gap:10px;flex-wrap:wrap}.full-width{width:100%}.console-grid{display:grid;gap:18px}.two-cols{grid-template-columns:repeat(2,minmax(0,1fr))}.form-grid{display:grid;gap:16px}.training-selector{display:grid;grid-template-columns:minmax(260px,360px) 1fr;gap:12px;align-items:center;margin-bottom:18px;padding:14px;border:1px solid #e5e7eb;border-radius:16px;background:#f8fafc}.training-selector span{font-size:12px;line-height:1.7;color:#64748b}.platform-account-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}.platform-account-card{display:flex;flex-direction:column;gap:14px;border:1px solid #e5e7eb;border-radius:18px;background:#fff;padding:18px}.platform-account-card.is-active{border-color:#2563eb;background:#f8fbff}.platform-card-head{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}.platform-card-head strong{font-size:16px;color:#111827}.platform-card-head p{margin:6px 0 0;color:#64748b;font-size:12px;line-height:1.7}.platform-template-notes{display:flex;flex-wrap:wrap;align-items:center;gap:8px;color:#64748b;font-size:12px;line-height:1.7}.account-actions{display:grid;grid-template-columns:1fr 1fr 120px auto;gap:10px}.mode-select{width:120px}.bound-list{display:flex;flex-wrap:wrap;gap:8px;min-height:24px}.bound-account{display:flex;align-items:center;gap:8px}.table-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.empty-line{font-size:12px;color:#94a3b8}.keyword-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px}.keyword-card{border:1px solid #e5e7eb;border-radius:16px;background:#fff;padding:16px}.keyword-card div{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.factory-toolbar,.publish-toolbar{display:flex;align-items:center;gap:14px;flex-wrap:wrap;margin-bottom:16px}.small-select{width:120px}.metric-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.metric-card{border:1px solid #e5e7eb;border-radius:18px;background:#fff;padding:18px}.metric-card p{margin-top:10px;color:#64748b;line-height:1.7}@media (max-width:1100px){.hero-panel{flex-direction:column}.hero-stats,.two-cols,.metric-grid,.training-selector{grid-template-columns:1fr}.account-actions{grid-template-columns:1fr}}
</style>

