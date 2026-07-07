<template>
  <section class="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
    <div class="grid gap-5 xl:grid-cols-[360px,minmax(0,1fr)]">
      <div class="space-y-5">
        <div>
          <p class="text-xs font-semibold text-blue-600">同城雷达资产扫描</p>
          <h3 class="mt-2 text-xl font-semibold text-gray-900">区县级地标资产池</h3>
          <p class="mt-3 text-sm leading-7 text-gray-600">
            输入目标城市和目标区县/商圈，系统会在同一区县多轮抓取住宅区、写字楼与商业地标，只保留间距足够的可用地标资产。
          </p>
        </div>

        <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div class="grid gap-4">
            <div>
              <p class="mb-2 text-sm font-medium text-gray-700">目标城市</p>
              <el-input v-model="form.city" size="large" placeholder="例如：本地城市、南京、苏州" />
            </div>

            <div>
              <p class="mb-2 text-sm font-medium text-gray-700">目标区县/商圈</p>
              <el-input v-model="form.areaKeyword" size="large" placeholder="例如：铜山区、云龙万达、河西 CBD" />
            </div>

            <el-button type="primary" size="large" class="!h-11 !rounded-lg !px-6" :loading="loading" @click="runScan">
              抓取可用地标资产
            </el-button>

            <p v-if="statusMessage" class="text-sm text-gray-500">{{ statusMessage }}</p>
            <p v-if="errorMessage" class="rounded-lg bg-rose-50 px-4 py-3 text-sm leading-6 text-rose-600">
              {{ errorMessage }}
            </p>
          </div>
        </div>

        <div class="grid gap-3 sm:grid-cols-2">
          <div class="rounded-lg border border-blue-100 bg-blue-50 p-4">
            <p class="text-sm text-gray-500">可用地标</p>
            <p class="mt-3 text-2xl font-semibold text-gray-900">{{ poiCount }}</p>
          </div>
          <div class="rounded-lg border border-emerald-100 bg-emerald-50 p-4">
            <p class="text-sm text-gray-500">区县标签</p>
            <p class="mt-3 truncate text-xl font-semibold text-gray-900">{{ currentZoneTag || "待扫描" }}</p>
          </div>
          <div class="rounded-lg border border-amber-100 bg-amber-50 p-4">
            <p class="text-sm text-gray-500">近距剔除</p>
            <p class="mt-3 text-2xl font-semibold text-gray-900">{{ spacingRemovedCount }}</p>
          </div>
          <div class="rounded-lg border border-gray-200 bg-gray-50 p-4">
            <p class="text-sm text-gray-500">当前轮次</p>
            <p class="mt-3 text-2xl font-semibold text-gray-900">第 {{ sourceBatch }} 轮</p>
          </div>
        </div>

        <div class="rounded-lg border border-gray-200 bg-white p-4">
          <div class="flex items-center justify-between gap-3">
            <div>
              <p class="text-sm font-medium text-gray-700">区县覆盖进度</p>
              <p class="mt-1 text-xs text-gray-500">{{ scanModeLabel }} · 已扫 {{ completedGridCenters }} / {{ totalGridCenters || "估算中" }}</p>
            </div>
            <span class="text-sm font-semibold text-gray-900">{{ coveragePercent }}%</span>
          </div>
          <el-progress class="mt-3" :percentage="coveragePercent" :stroke-width="8" :show-text="false" />
          <div class="mt-3 grid grid-cols-3 gap-2 text-center text-xs text-gray-500">
            <div class="rounded-md bg-gray-50 px-2 py-2">已完成 {{ completedBatches }} 轮</div>
            <div class="rounded-md bg-gray-50 px-2 py-2">建议 {{ recommendedTotalBatches }} 轮</div>
            <div class="rounded-md bg-gray-50 px-2 py-2">剩余 {{ remainingBatches }} 轮</div>
          </div>
        </div>
      </div>

      <div class="relative overflow-hidden rounded-xl border border-gray-200 bg-gray-50" style="min-height: 560px;">
        <div ref="mapContainer" class="absolute inset-0 h-full w-full" style="min-height: 500px;" />

        <div
          v-if="loading"
          class="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-white/80 backdrop-blur-[1px]"
        >
          <p class="text-sm font-medium text-gray-700">正在抓取可用地标资产...</p>
        </div>

        <div
          v-else-if="!hasMapKey"
          class="absolute inset-0 flex items-center justify-center bg-white/92 p-6 text-center text-sm leading-7 text-gray-500"
        >
          还没有配置前端地图密钥，当前无法显示雷达沙盘。
        </div>

        <div
          v-else-if="!mapReady"
          class="absolute inset-0 flex items-center justify-center bg-white/72 p-6 text-center text-sm leading-7 text-gray-500"
        >
          输入城市与区县/商圈后，即可开始扫描地标资产。
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { ElMessage } from "element-plus";
import AMapLoader from "@amap/amap-jsapi-loader";
import { apiFetch } from "../utils/api";
import { getRuntimePolicy, updateRuntimeLocalOverrides } from "../utils/runtimePolicy";

interface PoiItem {
  id?: string;
  name: string;
  address?: string;
  location?: string;
  zone_tag?: string;
  deployable?: boolean;
}

interface RadarResponse {
  center_name: string;
  center_location: string;
  zone_tag: string;
  count: number;
  raw_count?: number;
  deployable_count?: number;
  stored_count?: number;
  spacing_removed_count?: number;
  min_spacing_meters?: number;
  fetch_rounds?: number;
  source_batch?: number;
  completed_batches?: number;
  recommended_total_batches?: number;
  remaining_batches?: number;
  total_grid_centers?: number;
  completed_grid_centers?: number;
  coverage_rate?: number;
  scan_mode?: string;
  district_grid_count?: number;
  cluster_count?: number;
  cooldown_count?: number;
  quality_score?: number;
  clusters?: Array<{
    id: number;
    name: string;
    deployable_count: number;
    heat_score: number;
  }>;
  poi_list: PoiItem[];
  all_poi_list: PoiItem[];
}

interface ScanJobCreateResponse {
  job_id: number;
  status: string;
  message: string;
}

interface ScanJobStatusResponse {
  job_id: number;
  status: "queued" | "running" | "succeeded" | "failed";
  progress_percent?: number;
  message?: string;
  error_message?: string | null;
  result?: RadarResponse | null;
}

const emit = defineEmits<{
  scanned: [
    payload: {
      city: string;
      areaKeyword: string;
      zoneTag: string;
      centerName: string;
      centerLocation: string;
      poiList: PoiItem[];
    },
  ];
}>();

const form = ref({ city: "", areaKeyword: "" });
const loading = ref(false);
const mapReady = ref(false);
const statusMessage = ref("");
const errorMessage = ref("");
const poiCount = ref(0);
const clusterCount = ref(0);
const cooldownCount = ref(0);
const qualityScore = ref(0);
const clusterRows = ref<RadarResponse["clusters"]>([]);
const spacingRemovedCount = ref(0);
const fetchRounds = ref(9);
const sourceBatch = ref(0);
const completedBatches = ref(0);
const recommendedTotalBatches = ref(0);
const remainingBatches = ref(0);
const totalGridCenters = ref(0);
const completedGridCenters = ref(0);
const coverageRate = ref(0);
const scanMode = ref("center_expansion");
const maxFetchRounds = ref(25);
const currentZoneTag = ref("");
const mapContainer = ref<HTMLElement | null>(null);
const runtimeAmapJsKey = ref("");

const mapJsKey = computed(() => runtimeAmapJsKey.value || (import.meta.env.VITE_AMAP_JS_KEY || "").trim());
const hasMapKey = computed(() => Boolean(mapJsKey.value));
const coveragePercent = computed(() => Math.round(Math.max(0, Math.min(1, coverageRate.value || 0)) * 100));
const scanModeLabel = computed(() => (scanMode.value === "district_grid" ? "行政区网格扫描" : "中心扩散扫描"));

let amapApi: any = null;
let map: any = null;
let infoWindow: any = null;
let centerMarker: any = null;
let poiMarkers: any[] = [];
let markerTimers: number[] = [];
let scanPollingStopped = false;

async function applyRuntimePolicy(): Promise<void> {
  const policy = await getRuntimePolicy();
  maxFetchRounds.value = policy.poi_policy.max_scan_rounds;
  fetchRounds.value = Math.min(maxFetchRounds.value, Math.max(1, policy.poi_policy.default_scan_rounds));
  runtimeAmapJsKey.value = (policy.provider_proxy_policy.amap_js_key || "").trim();
}

function persistFetchRounds(): void {
  updateRuntimeLocalOverrides({
    poi_policy: {
      default_scan_rounds: Math.min(maxFetchRounds.value, Math.max(1, fetchRounds.value)),
    },
  });
}

function parseLocation(rawLocation: string): [number, number] | null {
  const parts = String(rawLocation || "").split(",");
  if (parts.length !== 2) return null;
  const lng = Number(parts[0].trim());
  const lat = Number(parts[1].trim());
  return Number.isFinite(lng) && Number.isFinite(lat) ? [lng, lat] : null;
}

function safeText(value: unknown, fallback: string): string {
  const text = String(value ?? "").trim();
  if (!text) return fallback;
  return text
    .replace(/nodata/gi, "暂无数据")
    .replace(/no data/gi, "暂无数据")
    .replace(/未启动引擎/g, "本地服务未就绪")
    .replace(/系统引擎/g, "本地服务")
    .replace(/引擎/g, "服务");
}

function normalizeMapError(error: unknown): string {
  const text = String(error instanceof Error ? `${error.name} ${error.message}` : error || "").toUpperCase();
  if (text.includes("USERKEY_PLAT_NOMATCH")) return "当前地图前端密钥类型不匹配，请更换为正确的前端地图密钥。";
  if (text.includes("INVALID_USER_KEY") || text.includes("USERKEY")) return "当前地图前端密钥无效，请检查前端地图配置。";
  return "地图沙盘初始化失败，请检查前端地图配置。";
}

async function ensureMapReady(): Promise<void> {
  if (map || !mapContainer.value) {
    mapReady.value = Boolean(map);
    return;
  }
  if (!hasMapKey.value) {
    throw new Error("还没有配置前端地图密钥。");
  }

  await nextTick();
  try {
    amapApi = await AMapLoader.load({
      key: mapJsKey.value,
      version: "2.0",
    });
    map = new amapApi.Map(mapContainer.value, {
      viewMode: "2D",
      zoom: 12,
      center: [116.397428, 39.90923],
      resizeEnable: true,
      showLabel: false,
      showIndoorMap: false,
      mapStyle: "amap://styles/light",
      features: ["bg", "road", "building"],
    });
    infoWindow = new amapApi.InfoWindow({
      offset: new amapApi.Pixel(0, -16),
      closeWhenClickMap: true,
    });
    mapReady.value = true;
  } catch (error) {
    throw new Error(normalizeMapError(error));
  }
}

function clearMarkers(): void {
  markerTimers.forEach((timer) => window.clearTimeout(timer));
  markerTimers = [];
  poiMarkers.forEach((marker) => marker?.setMap?.(null));
  poiMarkers = [];
}

function fitMapView(): void {
  if (!map) return;
  const overlays = [centerMarker, ...poiMarkers].filter(Boolean);
  if (overlays.length) map.setFitView(overlays);
}

function renderCenterOverlay(centerName: string, centerLocation: string): void {
  if (!map || !amapApi) return;
  const position = parseLocation(centerLocation);
  if (!position) return;

  centerMarker?.setMap?.(null);
  centerMarker = new amapApi.Marker({
    position,
    offset: new amapApi.Pixel(-16, -16),
    content:
      '<div style="width:32px;height:32px;border-radius:999px;background:#2563eb;box-shadow:0 0 0 8px rgba(37,99,235,.15);border:4px solid #fff;"></div>',
  });
  centerMarker.setLabel({
    content: `<div style="padding:6px 10px;border:1px solid rgba(37,99,235,.12);border-radius:999px;background:#fff;color:#1f2937;font-size:12px;font-weight:600;">${centerName}</div>`,
    direction: "right",
    offset: new amapApi.Pixel(20, -2),
  });
  centerMarker.setMap(map);
}

function renderPoiMarkers(items: PoiItem[]): void {
  if (!map || !amapApi) return;
  clearMarkers();
  infoWindow?.close?.();

  items.forEach((item, index) => {
    const timer = window.setTimeout(() => {
      const position = parseLocation(item.location || "");
      if (!position) return;
      const marker = new amapApi.CircleMarker({
        center: position,
        radius: 7,
        fillColor: "#2563eb",
        fillOpacity: 0.9,
        strokeColor: "#ffffff",
        strokeWeight: 2,
        cursor: "pointer",
      });
      marker.on("click", () => {
        infoWindow?.setContent(
          `<div style="min-width:220px;padding:4px 2px;">
             <div style="color:#111827;font-size:14px;font-weight:600;">${safeText(item.name, "未命名地标")}</div>
             <div style="margin-top:6px;color:#6b7280;font-size:12px;line-height:1.6;">标签：${safeText(item.zone_tag || currentZoneTag.value, "暂无标签")}</div>
             <div style="margin-top:6px;color:#6b7280;font-size:12px;line-height:1.6;">${safeText(item.address, "暂无地址")}</div>
           </div>`,
        );
        infoWindow?.open(map, position);
      });
      marker.setMap(map);
      poiMarkers.push(marker);
      if (index === items.length - 1) {
        window.setTimeout(() => fitMapView(), 120);
      }
    }, index * 45);
    markerTimers.push(timer);
  });

  if (!items.length) fitMapView();
}

async function runScan(): Promise<void> {
  if (!form.value.city.trim()) {
    ElMessage.warning("请先输入目标城市");
    return;
  }
  if (!form.value.areaKeyword.trim()) {
    ElMessage.warning("请先输入目标区县/商圈");
    return;
  }

  loading.value = true;
  errorMessage.value = "";
  statusMessage.value = "正在抓取可用地标资产...";

  try {
    await ensureMapReady();

    const payload = await runScanJob({
      account_id: null,
      city: form.value.city.trim(),
      area_keyword: form.value.areaKeyword.trim(),
      scan_rounds: fetchRounds.value,
    });

    const poiList = Array.isArray(payload.all_poi_list) ? payload.all_poi_list : payload.poi_list || [];
    currentZoneTag.value = safeText(payload.zone_tag || form.value.areaKeyword.trim(), "待扫描");
    poiCount.value = poiList.length;
    spacingRemovedCount.value = Number(payload.spacing_removed_count || 0);
    fetchRounds.value = Number(payload.fetch_rounds || fetchRounds.value || 3);
    sourceBatch.value = Number(payload.source_batch || 0);
    completedBatches.value = Number(payload.completed_batches || 0);
    recommendedTotalBatches.value = Number(payload.recommended_total_batches || 0);
    remainingBatches.value = Number(payload.remaining_batches || 0);
    totalGridCenters.value = Number(payload.total_grid_centers || payload.district_grid_count || 0);
    completedGridCenters.value = Number(payload.completed_grid_centers || 0);
    coverageRate.value = Number(payload.coverage_rate || 0);
    scanMode.value = String(payload.scan_mode || "center_expansion");
    persistFetchRounds();
    renderCenterOverlay(safeText(payload.center_name || currentZoneTag.value, currentZoneTag.value), payload.center_location || "");
    renderPoiMarkers(poiList);
    statusMessage.value = safeText(
      `已锁定 ${poiList.length} 个 ${currentZoneTag.value} 可用地标，当前第 ${sourceBatch.value || "-"} 轮，覆盖率 ${coveragePercent.value}%`,
      "已完成扫描",
    );
    emit("scanned", {
      city: form.value.city.trim(),
      areaKeyword: form.value.areaKeyword.trim(),
      zoneTag: currentZoneTag.value,
      centerName: safeText(payload.center_name || currentZoneTag.value, currentZoneTag.value),
      centerLocation: payload.center_location || "",
      poiList,
    });
    ElMessage.success(`已采集 ${poiList.length} 个可用地标`);
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : "区县地标资产采集失败";
    statusMessage.value = "";
    ElMessage.error(errorMessage.value);
  } finally {
    loading.value = false;
  }
}

async function runScanJob(payload: Record<string, unknown>): Promise<RadarResponse> {
  const createResponse = await apiFetch(
    "/api/v1/business/poi/fetch-jobs",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    20000,
  );
  const created = (await createResponse.json().catch(() => ({}))) as Partial<ScanJobCreateResponse> & {
    detail?: string;
  };
  if (!createResponse.ok || !created.job_id) {
    throw new Error(created.detail || "区县地标资产采集失败");
  }

  statusMessage.value = created.message || `地标扫描任务已提交：#${created.job_id}`;
  const deadline = Date.now() + poiScanJobDeadlineMs(fetchRounds.value);
  while (!scanPollingStopped && Date.now() < deadline) {
    await sleep(2000);
    const statusResponse = await apiFetch(`/api/v1/business/poi/fetch-jobs/${created.job_id}`, undefined, 20000);
    const job = (await statusResponse.json().catch(() => ({}))) as Partial<ScanJobStatusResponse> & {
      detail?: string;
    };
    if (!statusResponse.ok) throw new Error(job.detail || "地标扫描任务状态读取失败");

    const progress = Number(job.progress_percent || 0);
    statusMessage.value = `${job.message || "地标扫描进行中..."}${progress ? ` ${progress}%` : ""}`;
    if (job.status === "succeeded" && job.result) {
      return job.result;
    }
    if (job.status === "failed") {
      throw new Error(job.error_message || "地标扫描失败，请检查地图服务配置与网络");
    }
  }
  throw new Error("地标扫描任务等待超时，请稍后刷新记录");
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function poiScanJobDeadlineMs(rounds: number): number {
  const safeRounds = Math.max(1, Math.min(Number(rounds || 1), maxFetchRounds.value || 25));
  return Math.max(600000, safeRounds * 90000);
}

onBeforeUnmount(() => {
  scanPollingStopped = true;
  clearMarkers();
  centerMarker?.setMap?.(null);
  infoWindow?.close?.();
  map?.destroy?.();
  map = null;
  amapApi = null;
});

onMounted(() => {
  void applyRuntimePolicy();
});
</script>

