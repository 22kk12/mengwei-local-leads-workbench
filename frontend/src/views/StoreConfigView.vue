<template>
  <div class="space-y-6">
    <el-card shadow="never" class="!border-gray-200">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">同城区域与地标库</h2>
          <p class="mt-3 text-sm leading-6 text-gray-600">
            当前采用区县级资产池：输入城市和目标区县/商圈后，系统会抓取相关住宅区、写字楼和商业地标，
            并统一写入本地公共资产库。后续封装任务和调度发布都直接从本地库读取，不需要重复采集。
          </p>
        </div>
        <div class="rounded-full bg-gray-50 px-4 py-2 text-sm text-gray-600">当前模式：区县资产池</div>
      </div>
    </el-card>

    <el-tabs v-model="activeTab" type="border-card" class="config-tabs">
      <el-tab-pane label="雷达扫描与圈地" name="scan">
        <div class="space-y-6 pt-2">
          <el-alert
            type="info"
            :closable="false"
            show-icon
            title="扫描说明：输入区县或商圈后，地标会进入全局公共库。账号只需绑定相同的目标城市与区县标签，即可在后台调度时自动匹配。"
          />

          <PoiRadarMap @scanned="handleRadarScanned" />
        </div>
      </el-tab-pane>

      <el-tab-pane label="已锁定地标资产" name="assets">
        <div class="space-y-6 pt-2">
          <el-card shadow="never" class="!border-gray-200">
            <div class="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">已扫描记录</h3>
                <p class="mt-2 text-sm text-gray-500">
                  这里展示已经保存到本地数据库的区县/商圈记录。软件重开后仍然可见，不需要每次重新搜索。
                </p>
              </div>
              <div class="flex flex-wrap items-center gap-3">
                <el-select
                  v-model="selectedZoneKey"
                  filterable
                  clearable
                  placeholder="选择已扫描区县记录"
                  class="!w-[320px]"
                  @change="handleZoneSelectionChange"
                >
                  <el-option
                    v-for="option in zoneOptions"
                    :key="buildZoneKey(option)"
                    :label="`${option.city} / ${option.zone_tag}（覆盖 ${formatPercent(option.coverage_rate)} / 可用 ${option.deployable_count || 0}）`"
                    :value="buildZoneKey(option)"
                  />
                </el-select>
                <el-button :loading="loadingSavedRecords" @click="loadSavedRecords">
                  刷新记录
                </el-button>
                <el-button type="danger" plain :loading="clearingZone" :disabled="!selectedZoneKey" @click="clearSelectedZoneAssets">
                  清空当前区域
                </el-button>
              </div>
            </div>

            <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
              <el-table :data="zoneOptions" height="240" empty-text="还没有已扫描记录，请先执行一次区域资产采集。">
                <el-table-column prop="city" label="目标城市" min-width="160" />
                <el-table-column prop="zone_tag" label="区县/商圈标签" min-width="180" />
                <el-table-column prop="count" label="总地标" width="110" />
                <el-table-column prop="deployable_count" label="1公里筛选后可用" width="160">
                  <template #default="{ row }">{{ row.deployable_count || 0 }}</template>
                </el-table-column>
                <el-table-column label="采集进度" min-width="220">
                  <template #default="{ row }">
                    <div class="space-y-1">
                      <div class="flex items-center justify-between text-xs text-gray-500">
                        <span>已完成 {{ row.completed_batches || 0 }} 轮</span>
                        <span>{{ formatPercent(row.coverage_rate) }}</span>
                      </div>
                      <el-progress :percentage="toPercent(row.coverage_rate)" :stroke-width="6" :show-text="false" />
                    </div>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="160" fixed="right">
                  <template #default="{ row }">
                    <el-button text type="primary" @click="selectZoneRecord(row)">查看</el-button>
                    <el-button text type="danger" @click="clearZoneRecord(row)">清空</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </el-card>

          <el-card shadow="never" class="!border-gray-200">
            <div class="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">当前区县资产池</h3>
                <p class="mt-2 text-sm text-gray-500">
                  当前查看的是本地已保存的地标资产。发布时系统会从该区县资产池里自动抽取合适的 LBS 位置。
                </p>
              </div>
              <div class="rounded-full bg-gray-50 px-4 py-2 text-sm text-gray-600">
                当前标签：{{ currentAreaLabel }} / 1公里筛选后可用 {{ currentDeployableCount }} 个
              </div>
            </div>
            <div class="mt-5 grid gap-3 md:grid-cols-4">
              <div class="rounded-lg border border-gray-100 bg-gray-50 p-3">
                <p class="text-xs text-gray-500">覆盖率</p>
                <strong class="mt-2 block text-xl text-gray-900">{{ formatPercent(selectedZoneCoverage.coverage_rate) }}</strong>
              </div>
              <div class="rounded-lg border border-gray-100 bg-gray-50 p-3">
                <p class="text-xs text-gray-500">已完成轮次</p>
                <strong class="mt-2 block text-xl text-gray-900">{{ selectedZoneCoverage.completed_batches }}</strong>
              </div>
              <div class="rounded-lg border border-gray-100 bg-gray-50 p-3">
                <p class="text-xs text-gray-500">已扫网格</p>
                <strong class="mt-2 block text-xl text-gray-900">{{ selectedZoneCoverage.completed_grid_centers }}</strong>
              </div>
              <div class="rounded-lg border border-gray-100 bg-gray-50 p-3">
                <p class="text-xs text-gray-500">网格总数</p>
                <strong class="mt-2 block text-xl text-gray-900">{{ selectedZoneCoverage.total_grid_centers || "估算中" }}</strong>
              </div>
            </div>
          </el-card>

          <el-card shadow="never" class="!border-gray-200">
            <div class="flex items-center justify-between gap-3">
              <div>
                <h3 class="text-lg font-semibold text-gray-900">地标资产列表</h3>
                <p class="mt-2 text-sm text-gray-500">默认只展示可投放地标；需要排查时可临时查看被 1 公里规则剔除的近距点。</p>
              </div>
              <div class="flex flex-wrap items-center gap-3">
                <el-switch v-model="showNearPoiRows" active-text="显示近距点" />
                <el-tag round type="success">可用 {{ currentDeployableCount }} / 总 {{ lockedPoiRows.length }}</el-tag>
              </div>
            </div>

            <div class="mt-5 overflow-hidden rounded-lg border border-gray-100">
              <el-table :data="visiblePoiRows" height="560" empty-text="请选择一条已扫描记录查看地标资产。">
                <el-table-column prop="name" label="地标名称" min-width="240" />
                <el-table-column label="是否可投放" width="120">
                  <template #default="{ row }">
                    <el-tag :type="row.deployable ? 'success' : 'info'" round>
                      {{ row.deployable ? "可用" : "间距过近" }}
                    </el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="address" label="地址" min-width="320">
                  <template #default="{ row }">
                    {{ row.address || "-" }}
                  </template>
                </el-table-column>
                <el-table-column prop="zoneTag" label="区县标签" min-width="180" />
                <el-table-column label="来源轮次" width="120">
                  <template #default="{ row }">
                    <el-tag size="small" effect="plain" round>第 {{ row.source_batch || 1 }} 轮</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="120" fixed="right">
                  <template #default="{ row }">
                    <el-button text type="danger" :loading="deletingPoiId === row.id" @click="deletePoiAsset(row)">删除</el-button>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </el-card>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";

import PoiRadarMap from "../components/PoiRadarMap.vue";
import { apiFetch } from "../utils/api";

interface PoiItem {
  id?: number | string;
  city?: string;
  name: string;
  address?: string | null;
  location?: string | null;
  zone_tag?: string;
  deployable?: boolean;
  source_batch?: number;
  batch_label?: string | null;
}

interface RadarScanPayload {
  city: string;
  areaKeyword: string;
  zoneTag: string;
  centerName: string;
  centerLocation: string;
  poiList: PoiItem[];
}

interface ZoneOption {
  city: string;
  zone_tag: string;
  count: number;
  deployable_count?: number;
  completed_batches?: number;
  latest_source_batch?: number;
  total_grid_centers?: number;
  completed_grid_centers?: number;
  coverage_rate?: number;
}

interface ZoneAssetResponse {
  zone_options: ZoneOption[];
  selected_city?: string | null;
  selected_zone_tag?: string | null;
  count: number;
  raw_count?: number;
  deployable_count?: number;
  completed_batches?: number;
  latest_source_batch?: number;
  total_grid_centers?: number;
  completed_grid_centers?: number;
  coverage_rate?: number;
  min_spacing_meters?: number;
  poi_list: PoiItem[];
}

const activeTab = ref("scan");
const currentContext = ref<RadarScanPayload | null>(null);
const poiRows = ref<PoiItem[]>([]);
const zoneOptions = ref<ZoneOption[]>([]);
const selectedZoneKey = ref("");
const loadingSavedRecords = ref(false);
const deletingPoiId = ref<number | string | null>(null);
const clearingZone = ref(false);
const showNearPoiRows = ref(false);

const currentAreaLabel = computed(() => {
  const selected = parseZoneKey(selectedZoneKey.value);
  if (selected) {
    return `${selected.city} / ${selected.zone_tag}`;
  }
  if (currentContext.value) {
    return `${currentContext.value.city} / ${currentContext.value.zoneTag}`;
  }
  return "未选择";
});

const lockedPoiRows = computed(() =>
  poiRows.value.map((item) => ({
    ...item,
    zoneTag: item.zone_tag || currentContext.value?.zoneTag || parseZoneKey(selectedZoneKey.value)?.zone_tag || "-",
  })),
);
const currentDeployableCount = computed(() => lockedPoiRows.value.filter((item) => item.deployable).length);
const visiblePoiRows = computed(() =>
  showNearPoiRows.value ? lockedPoiRows.value : lockedPoiRows.value.filter((item) => item.deployable),
);
const selectedZoneCoverage = computed(() => {
  const selected = zoneOptions.value.find((item) => buildZoneKey(item) === selectedZoneKey.value);
  return {
    coverage_rate: selected?.coverage_rate ?? 0,
    completed_batches: selected?.completed_batches ?? 0,
    completed_grid_centers: selected?.completed_grid_centers ?? 0,
    total_grid_centers: selected?.total_grid_centers ?? 0,
  };
});

function toPercent(value: unknown): number {
  const rate = Number(value || 0);
  return Math.round(Math.max(0, Math.min(1, rate)) * 100);
}

function formatPercent(value: unknown): string {
  return `${toPercent(value)}%`;
}

function buildZoneKey(option: ZoneOption): string {
  return `${option.city}||${option.zone_tag}`;
}

function parseZoneKey(value: string): { city: string; zone_tag: string } | null {
  const [city, zone_tag] = value.split("||");
  if (!city || !zone_tag) {
    return null;
  }
  return { city, zone_tag };
}

async function getJson<T>(url: string): Promise<T> {
  const response = await apiFetch(url);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "请求失败");
  }
  return data as T;
}

async function deleteJson<T>(url: string): Promise<T | null> {
  const response = await apiFetch(url, { method: "DELETE" });
  if (response.status === 204) {
    return null;
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "删除失败");
  }
  return data as T;
}

async function loadSavedRecords(preferred?: { city: string; zone_tag: string }): Promise<void> {
  loadingSavedRecords.value = true;
  try {
    const payload = await getJson<ZoneAssetResponse>("/api/v1/business/poi/assets");
    zoneOptions.value = payload.zone_options || [];

    if (preferred) {
      const matched = zoneOptions.value.find(
        (item) => item.city === preferred.city && item.zone_tag === preferred.zone_tag,
      );
      if (matched) {
        selectedZoneKey.value = buildZoneKey(matched);
      }
    } else if (!selectedZoneKey.value && zoneOptions.value.length) {
      selectedZoneKey.value = buildZoneKey(zoneOptions.value[0]);
    }

    if (selectedZoneKey.value) {
      await loadZoneAssetsByKey(selectedZoneKey.value);
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载已扫描记录失败");
  } finally {
    loadingSavedRecords.value = false;
  }
}

async function loadZoneAssets(city: string, zoneTag: string): Promise<void> {
  const params = new URLSearchParams({ city, zone_tag: zoneTag });
  const payload = await getJson<ZoneAssetResponse>(`/api/v1/business/poi/assets?${params.toString()}`);
  poiRows.value = payload.poi_list || [];
  currentContext.value = {
    city,
    areaKeyword: zoneTag,
    zoneTag,
    centerName: zoneTag,
    centerLocation: "",
    poiList: poiRows.value,
  };
}

async function loadZoneAssetsByKey(value: string): Promise<void> {
  const selected = parseZoneKey(value);
  if (!selected) {
    poiRows.value = [];
    return;
  }
  await loadZoneAssets(selected.city, selected.zone_tag);
}

async function handleZoneSelectionChange(value: string | undefined): Promise<void> {
  if (!value) {
    poiRows.value = [];
    return;
  }
  try {
    await loadZoneAssetsByKey(value);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载区县资产失败");
  }
}

async function selectZoneRecord(option: ZoneOption): Promise<void> {
  selectedZoneKey.value = buildZoneKey(option);
  await handleZoneSelectionChange(selectedZoneKey.value);
}

async function deletePoiAsset(row: PoiItem): Promise<void> {
  if (!row.id) {
    ElMessage.warning("这条地标缺少本地资产 ID，无法删除");
    return;
  }
  try {
    await ElMessageBox.confirm(`确认删除地标「${row.name}」？`, "删除 POI", {
      confirmButtonText: "删除",
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  deletingPoiId.value = row.id;
  try {
    await deleteJson(`/api/v1/business/poi/${row.id}`);
    ElMessage.success("地标已删除");
    poiRows.value = poiRows.value.filter((item) => item.id !== row.id);
    const selected = parseZoneKey(selectedZoneKey.value);
    await loadSavedRecords(selected || undefined);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "删除地标失败");
  } finally {
    deletingPoiId.value = null;
  }
}

async function clearZoneRecord(option: ZoneOption): Promise<void> {
  selectedZoneKey.value = buildZoneKey(option);
  await clearSelectedZoneAssets();
}

async function clearSelectedZoneAssets(): Promise<void> {
  const selected = parseZoneKey(selectedZoneKey.value);
  if (!selected) {
    ElMessage.warning("请先选择要清空的区域");
    return;
  }
  try {
    await ElMessageBox.confirm(`确认清空「${selected.city} / ${selected.zone_tag}」下的所有 POI？`, "清空区域 POI", {
      confirmButtonText: "清空",
      cancelButtonText: "取消",
      type: "warning",
    });
  } catch {
    return;
  }
  clearingZone.value = true;
  try {
    const params = new URLSearchParams({ city: selected.city, zone_tag: selected.zone_tag });
    await deleteJson(`/api/v1/business/poi/assets?${params.toString()}`);
    ElMessage.success("当前区域 POI 已清空");
    poiRows.value = [];
    selectedZoneKey.value = "";
    currentContext.value = null;
    await loadSavedRecords();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "清空区域 POI 失败");
  } finally {
    clearingZone.value = false;
  }
}

async function handleRadarScanned(payload: RadarScanPayload): Promise<void> {
  currentContext.value = payload;
  poiRows.value = payload.poiList;
  activeTab.value = "assets";
  await loadSavedRecords({ city: payload.city, zone_tag: payload.zoneTag });
}

onMounted(() => {
  void loadSavedRecords();
});
</script>
