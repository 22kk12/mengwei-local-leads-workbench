<template>
  <div class="space-y-6">
    <el-card v-if="!props.embedded" shadow="never" class="!rounded-xl !border-gray-200">
      <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div>
          <h2 class="text-2xl font-semibold text-gray-900">发布调度中心</h2>
          <p class="mt-3 text-sm leading-6 text-gray-600">
            当前队列已切换为账号驱动模式。系统会根据调度规则、账号负责区域和本地地标资产池自动派发任务。
            视频号和小红书任务会先尝试发布，遇到登录、验证码、风控或无法核验时进入“等待人工确认”。
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-3">
          <el-tag :type="systemStatus.scheduler ? 'success' : 'warning'" round>
            {{ systemStatus.scheduler ? "调度运行中" : "调度已暂停" }}
          </el-tag>
          <el-tag :type="systemStatus.monitor ? 'success' : 'info'" round>
            {{ systemStatus.monitor ? "监控运行中" : "监控已暂停" }}
          </el-tag>
          <el-button
            :type="systemStatus.scheduler ? 'warning' : 'success'"
            plain
            :loading="actionLoading"
            @click="toggleScheduler(!systemStatus.scheduler)"
          >
            {{ systemStatus.scheduler ? "暂停调度" : "启动调度" }}
          </el-button>
          <el-button
            :type="systemStatus.monitor ? 'warning' : 'success'"
            plain
            :loading="actionLoading"
            @click="toggleMonitor(!systemStatus.monitor)"
          >
            {{ systemStatus.monitor ? "暂停监控" : "启动监控" }}
          </el-button>
          <el-button @click="openDispatchRuleDialog">全局调度规则</el-button>
          <el-button
            type="warning"
            plain
            :disabled="loading || actionLoading || pendingTaskWarnings.length === 0"
            @click="cleanupReadinessWarnings"
          >
            清理异常旧任务
          </el-button>
          <el-button
            type="danger"
            plain
            :disabled="loading || actionLoading || tasks.length === 0"
            @click="deleteTaskBatch"
          >
            一键清空任务
          </el-button>
          <el-button plain :loading="diagnosticsExporting" @click="exportDiagnostics">
            导出诊断包
          </el-button>
          <el-button plain :loading="backupExporting" @click="exportDataBackup">
            导出数据备份
          </el-button>
          <el-button type="primary" :loading="loading" @click="loadTasks">刷新任务</el-button>
        </div>
      </div>

      <el-alert
        class="mt-5"
        type="success"
        :closable="false"
        show-icon
        title="本中心由后台调度器自动接管。系统会从全局任务池抽取任务、匹配账号、挂载地标并执行发布；视频号和小红书遇到平台确认或风控时转人工接管。"
      />

      <el-card shadow="never" class="mt-5 !border-gray-200 !bg-gray-50">
        <div class="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div>
            <div class="flex flex-wrap items-center gap-3">
              <h3 class="text-lg font-semibold text-gray-900">商用试跑体检</h3>
              <el-tag :type="commercialReadinessTagType" round>{{ commercialReadinessLabel }}</el-tag>
            </div>
            <p class="mt-2 text-sm text-gray-600">{{ commercialReadiness.message || "正在读取系统体检结果..." }}</p>
          </div>
          <el-button :loading="readinessLoading" @click="loadCommercialReadiness">重新体检</el-button>
        </div>
        <div class="mt-4 grid gap-3 md:grid-cols-3">
          <div class="rounded-lg border border-blue-100 bg-blue-50 p-3">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm text-gray-900">账号托底</strong>
              <el-tag size="small" :type="commercialReadiness.account_pool.publishable > 0 ? 'success' : 'danger'" round>
                可派发 {{ commercialReadiness.account_pool.publishable }}
              </el-tag>
            </div>
            <p class="mt-2 text-xs leading-5 text-blue-700">
              在线 {{ commercialReadiness.account_pool.connected }} 个 / 新号
              {{ commercialReadiness.account_pool.new_account }} / 普通
              {{ commercialReadiness.account_pool.normal_account }} / 主力
              {{ commercialReadiness.account_pool.main_account }}
            </p>
            <p class="mt-1 text-xs leading-5 text-blue-700">
              风险号 {{ commercialReadiness.account_pool.risk_account }} 个，冷却中
              {{ commercialReadiness.account_pool.cooldown }} 个，异常
              {{ commercialReadiness.account_pool.invalid }} 个。
            </p>
          </div>
          <div class="rounded-lg border border-emerald-100 bg-emerald-50 p-3">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm text-gray-900">POI 城市池</strong>
              <el-tag size="small" :type="commercialReadiness.poi_pool.deployable_zone_count > 0 ? 'success' : 'danger'" round>
                可投放 {{ commercialReadiness.poi_pool.deployable_zone_count }} 区
              </el-tag>
            </div>
            <p class="mt-2 text-xs leading-5 text-emerald-700">
              已筛选 {{ commercialReadiness.poi_pool.zone_count }} 个区县，总地标
              {{ commercialReadiness.poi_pool.total_poi_count }} 个。
            </p>
            <p class="mt-1 text-xs leading-5 text-emerald-700">
              按 {{ commercialReadiness.poi_pool.min_spacing_meters }} 米间隔后，可投放母级 POI
              {{ commercialReadiness.poi_pool.deployable_poi_count }} 个。
            </p>
          </div>
          <div class="rounded-lg border border-slate-200 bg-white p-3">
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm text-gray-900">任务闭环</strong>
              <el-tag size="small" :type="pendingTaskWarnings.length ? 'warning' : 'success'" round>
                缺项 {{ pendingTaskWarnings.length }}
              </el-tag>
            </div>
            <p class="mt-2 text-xs leading-5 text-gray-600">
              队列 {{ runtimeQueue.total }} 条，失败 {{ runtimeQueue.failed }} 条，等待人工确认
              {{ runtimeQueue.waitingManualAction }} 条。
            </p>
            <p class="mt-1 text-xs leading-5 text-gray-600">
              每条任务必须有账号、视频、文案、POI、发布时间、状态和失败原因。
            </p>
          </div>
          <div
            v-for="check in commercialReadiness.checks"
            :key="check.key"
            class="rounded-lg border bg-white p-3"
            :class="readinessCheckClass(check.level)"
          >
            <div class="flex items-center justify-between gap-2">
              <strong class="text-sm text-gray-900">{{ check.label }}</strong>
              <el-tag size="small" :type="readinessLevelTagType(check.level)" round>{{ readinessLevelLabel(check.level) }}</el-tag>
            </div>
            <p class="mt-2 text-xs leading-5 text-gray-500">{{ check.message }}</p>
          </div>
        </div>
      </el-card>

      <div class="mt-5 grid gap-4 md:grid-cols-3">
        <el-input v-model.number="filters.accountId" size="large" placeholder="账号编号" clearable />
        <el-select v-model="filters.status" size="large" placeholder="按任务状态筛选" clearable>
          <el-option
            v-for="option in taskStatusOptions"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-button @click="loadTasks">筛选任务</el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="grid gap-6 md:grid-cols-4">
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-5">
          <p class="text-sm text-gray-500">待处理任务</p>
          <p class="mt-3 text-3xl font-semibold text-gray-900">{{ pendingCount }}</p>
        </div>
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-5">
          <p class="text-sm text-gray-500">等待人工确认</p>
          <p class="mt-3 text-3xl font-semibold text-amber-600">{{ waitingCount }}</p>
        </div>
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-5">
          <p class="text-sm text-gray-500">已发布任务</p>
          <p class="mt-3 text-3xl font-semibold text-emerald-600">{{ publishedCount }}</p>
        </div>
        <div class="rounded-lg border border-gray-100 bg-blue-50 p-5">
          <p class="text-sm text-gray-500">当前调度策略</p>
          <p class="mt-3 text-base font-semibold text-blue-700">
            内容组日上限 {{ dispatchRules.matrixDailyPublishLimit }} 条 / 发布并发 {{ dispatchRules.maxPublishConcurrent }}
          </p>
          <p class="mt-2 text-xs text-blue-600">
            单号日上限 {{ dispatchRules.dailyPublishLimitPerAccount }} 条 / 活跃时间
            {{ dispatchRules.activeStart }} - {{ dispatchRules.activeEnd }}
          </p>
        </div>
      </div>
    </el-card>

    <el-card shadow="never" class="!rounded-xl !border-gray-200">
      <div class="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 class="text-lg font-semibold text-gray-900">今日投放记录</h3>
          <p class="mt-2 text-sm text-gray-500">按账号、POI 和文案查看使用情况，避免同一地标和同一账号被连续打满。</p>
        </div>
        <el-tag type="success" round>POI 使用后自动锁定</el-tag>
      </div>
      <div class="grid gap-4 lg:grid-cols-3">
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div class="mb-3 flex items-center justify-between">
            <p class="text-sm font-semibold text-gray-900">每账号发布次数</p>
            <span class="text-xs text-gray-500">按任务数统计</span>
          </div>
          <div v-if="accountUsageStats.length" class="space-y-2">
            <div v-for="item in accountUsageStats" :key="item.key" class="summary-row">
              <span>{{ item.label }}</span>
              <strong>{{ item.count }} 条</strong>
            </div>
          </div>
          <el-empty v-else description="暂无账号任务" :image-size="54" />
        </div>
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div class="mb-3 flex items-center justify-between">
            <p class="text-sm font-semibold text-gray-900">每POI使用次数</p>
            <span class="text-xs text-gray-500">同轮只用一次</span>
          </div>
          <div v-if="poiUsageStats.length" class="space-y-2">
            <div v-for="item in poiUsageStats" :key="item.key" class="summary-row">
              <span>{{ item.label }}</span>
              <strong>{{ item.count }} 次</strong>
            </div>
          </div>
          <el-empty v-else description="暂无POI使用记录" :image-size="54" />
        </div>
        <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
          <div class="mb-3 flex items-center justify-between">
            <p class="text-sm font-semibold text-gray-900">每文案播放表现</p>
            <span class="text-xs text-gray-500">发布后回填</span>
          </div>
          <div v-if="copyUsageStats.length" class="space-y-2">
            <div v-for="item in copyUsageStats" :key="item.key" class="summary-row">
              <span>{{ item.label }}</span>
              <strong>{{ item.performance }}</strong>
            </div>
          </div>
          <el-empty v-else description="暂无文案表现" :image-size="54" />
        </div>
      </div>
    </el-card>

    <div class="grid gap-6 xl:grid-cols-[1.15fr_0.85fr]">
      <el-card shadow="never" class="!rounded-xl !border-gray-200">
        <div class="flex items-center justify-between gap-3">
          <div>
            <h3 class="text-lg font-semibold text-gray-900">商用能力边界</h3>
            <p class="mt-2 text-sm text-gray-500">这里只展示当前真实开放的账号平台能力，避免销售口径和实际链路不一致。</p>
          </div>
          <el-tag type="info" round>{{ platformCapabilities.length }} 个平台</el-tag>
        </div>

        <div class="mt-5 grid gap-4">
          <div
            v-for="item in platformCapabilities"
            :key="item.key"
            class="rounded-lg border border-gray-100 bg-gray-50 p-4"
          >
            <div class="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p class="text-base font-semibold text-gray-900">{{ item.label }}</p>
                <p class="mt-1 text-xs text-gray-500">{{ item.key }}</p>
              </div>
              <el-tag :type="capabilityTagType(item.commercial_ready)" round>
                {{ item.commercial_ready ? "商用试运行" : item.experimental ? "实验能力" : "未开放" }}
              </el-tag>
            </div>
            <p class="mt-3 text-sm leading-6 text-gray-600">{{ item.commercial_note || "暂无说明" }}</p>
            <div class="mt-4 flex flex-wrap gap-2">
              <el-tag size="small" :type="capabilityTagType(item.supports_publish)" round>
                发布 {{ capabilityState(item.supports_publish) }} / {{ item.publish_mode }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.auto_publish_supported)" round>
                自动发布 {{ capabilityState(item.auto_publish_supported) }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.manual_publish_recommended)" round>
                人工发布 {{ capabilityState(item.manual_publish_recommended) }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.supports_login_hijack)" round>
                接管 {{ capabilityState(item.supports_login_hijack) }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.supports_launch_environment)" round>
                环境 {{ capabilityState(item.supports_launch_environment) }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.supports_warmup)" round>
                养号 {{ capabilityState(item.supports_warmup) }}
              </el-tag>
              <el-tag size="small" :type="capabilityTagType(item.supports_lead_monitoring)" round>
                巡检 {{ capabilityState(item.supports_lead_monitoring) }}
              </el-tag>
            </div>
          </div>
        </div>
        <el-alert
          class="mt-4"
          type="success"
          :closable="false"
          show-icon
          title="小红书已进入交付版 SEO 内容组链路。"
          description="当前支持账号接管、任务调度、自动尝试发布和失败转人工确认；真实发布仍以页面核验和运营回填为准。"
        />
      </el-card>

      <el-card shadow="never" class="!rounded-xl !border-gray-200">
        <div class="flex items-center justify-between gap-3">
          <div>
            <h3 class="text-lg font-semibold text-gray-900">运行健康快照</h3>
            <p class="mt-2 text-sm text-gray-500">用于快速判断当前是否适合继续多条投放，优先看失败堆积和人工挂起量。</p>
          </div>
          <el-tag :type="runtimeQueue.failed > 0 ? 'danger' : 'success'" round>
            {{ runtimeQueue.failed > 0 ? `${runtimeQueue.failed} 条失败待处理` : "失败队列正常" }}
          </el-tag>
        </div>

        <div class="mt-5 grid gap-3 md:grid-cols-2">
          <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
            <p class="text-sm text-gray-500">运行中任务</p>
            <p class="mt-2 text-2xl font-semibold text-gray-900">{{ runtimeQueue.pending + runtimeQueue.publishing }}</p>
          </div>
          <div class="rounded-lg border border-gray-100 bg-gray-50 p-4">
            <p class="text-sm text-gray-500">人工挂起任务</p>
            <p class="mt-2 text-2xl font-semibold text-amber-600">{{ runtimeQueue.waitingManualAction }}</p>
          </div>
        </div>

        <div class="mt-5">
          <div class="mb-3 flex items-center justify-between gap-3">
            <p class="text-sm font-semibold text-gray-900">最近失败任务</p>
            <span class="text-xs text-gray-500">最多保留 5 条</span>
          </div>
          <div v-if="recentFailures.length" class="space-y-3">
            <div
              v-for="item in recentFailures"
              :key="item.id"
              class="rounded-lg border border-rose-100 bg-rose-50 p-4"
            >
              <div class="flex flex-wrap items-center justify-between gap-3">
                <p class="text-sm font-semibold text-rose-700">任务 #{{ item.id }} / 账号 {{ item.account_id ?? "-" }}</p>
                <span class="text-xs text-rose-500">{{ formatDate(item.created_at) }}</span>
              </div>
              <p class="mt-2 text-xs text-gray-500">{{ failureRouteLabel(item) }}</p>
              <p class="mt-2 text-sm leading-6 text-gray-700">{{ item.failure_reason || "未记录失败原因" }}</p>
            </div>
          </div>
          <el-empty v-else description="最近没有失败任务" :image-size="64" />
        </div>

        <div class="mt-5">
          <div class="mb-3 flex items-center justify-between gap-3">
            <p class="text-sm font-semibold text-gray-900">待发布任务体检</p>
            <span class="text-xs text-gray-500">发现旧任务会提示重建或编辑</span>
          </div>
          <div v-if="pendingTaskWarnings.length" class="space-y-3">
            <div
              v-for="item in pendingTaskWarnings"
              :key="item.id"
              class="rounded-lg border border-amber-100 bg-amber-50 p-4"
            >
              <div class="flex flex-wrap items-center justify-between gap-3">
                <p class="text-sm font-semibold text-amber-800">任务 #{{ item.id }} 需要补齐信息</p>
                <el-tag size="small" type="warning" effect="plain">{{ item.status }}</el-tag>
              </div>
              <p class="mt-2 text-sm leading-6 text-gray-700">{{ item.message }}</p>
              <p class="mt-2 text-xs text-gray-500">
                {{ warningRouteLabel(item) }}。建议用 SEO 内容组重新生成任务，或进入编辑补齐账号、文案和 POI。
              </p>
            </div>
          </div>
          <el-empty v-else description="待发布任务信息完整" :image-size="64" />
        </div>
      </el-card>
    </div>

    <el-card shadow="never" class="!rounded-xl !border-gray-200 !p-0">
      <el-table :data="tasks" height="640" v-loading="loading" empty-text="暂无发布任务">
        <el-table-column prop="id" label="任务编号" width="96" />
        <el-table-column label="发布账号" min-width="180">
          <template #default="{ row }">
            {{ taskAccountLabel(row) }}
          </template>
        </el-table-column>
        <el-table-column label="人设" min-width="170">
          <template #default="{ row }">
            {{ personaLabel(row) }}
          </template>
        </el-table-column>
        <el-table-column label="绑定文案" min-width="170">
          <template #default="{ row }">
            {{ copyLabel(row) }}
          </template>
        </el-table-column>
        <el-table-column label="POI" min-width="220">
          <template #default="{ row }">
            <div class="flex flex-col gap-1">
              <span>{{ row.target_poi_name || row.target_poi_id || fallbackPoiText(row) }}</span>
              <el-tag v-if="row.poi_locked" size="small" type="success" effect="plain">已锁定</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="发布日期" min-width="180">
          <template #default="{ row }">{{ formatDate(row.scheduled_at || row.published_at || row.created_at) }}</template>
        </el-table-column>
        <el-table-column prop="status" label="状态" width="140">
          <template #default="{ row }">
            <el-tag :type="tagType(row.status)" round>{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="目标区域" min-width="160">
          <template #default="{ row }">
            <el-tag :type="routeTagType(row)" effect="plain">
              {{ routeLabel(row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="fission_text" label="完整文案" min-width="320">
          <template #default="{ row }">
            <div class="whitespace-pre-wrap leading-7 text-gray-700">{{ row.fission_text }}</div>
          </template>
        </el-table-column>
        <el-table-column label="人工提示" min-width="220">
          <template #default="{ row }">
            {{ manualHint(row) || "-" }}
          </template>
        </el-table-column>
        <el-table-column label="操作" width="360" fixed="right">
          <template #default="{ row }">
            <div class="flex flex-wrap gap-2">
              <el-button size="small" @click="openEditDialog(row)">编辑</el-button>
              <el-button size="small" type="primary" plain :disabled="actionLoading" @click="openPublishCheckDialog(row)">
                发布前确认
              </el-button>
              <el-button
                v-if="row.status === 'waiting_manual_action'"
                size="small"
                type="success"
                :disabled="actionLoading"
                @click="resumeManualTask(row)"
              >
                我已手动发表完成
              </el-button>
              <el-button
                v-else
                size="small"
                type="warning"
                :disabled="actionLoading"
                @click="retryTask(row)"
              >
                检查并重试
              </el-button>
              <el-button size="small" type="danger" :disabled="actionLoading" @click="deleteTask(row)">删除</el-button>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog v-model="editVisible" title="补齐单条发布任务" width="860px">
      <div class="space-y-4">
        <el-alert
          type="info"
          :closable="false"
          show-icon
          title="只补当前这一条任务"
          description="缺账号补账号，缺视频补剪辑后视频路径，缺 POI 补地标，缺文案补文案；不会多条改其他任务。"
        />
        <div class="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-blue-100 bg-blue-50 p-3">
          <span class="text-sm text-blue-700">优先自动选择匹配平台、城市和区域的账号与 POI；视频只复用任务已有路径。</span>
          <el-button type="primary" plain size="small" @click="autoFillCurrentTask">自动补齐可补项</el-button>
        </div>
        <div class="grid gap-4 md:grid-cols-2">
          <el-select
            v-model="editForm.accountId"
            placeholder="选择发布账号"
            clearable
            filterable
            :class="editFocusClass('account')"
          >
            <el-option
              v-for="account in connectedAccountOptions"
              :key="account.id"
              :label="accountOptionLabel(account)"
              :value="account.id"
            />
          </el-select>
          <el-select v-model="editForm.status" placeholder="任务状态" clearable>
            <el-option
              v-for="option in taskStatusOptions"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </div>
        <el-input
          v-model="editForm.videoPath"
          placeholder="剪辑后视频路径，例如 backend/data/videos/xxx.mp4"
          clearable
          :class="editFocusClass('video')"
        />
        <div class="grid gap-4 md:grid-cols-2">
          <el-select
            v-model="editForm.selectedPoiKey"
            placeholder="从当前 POI 池选择地标"
            clearable
            filterable
            :loading="poiLoading"
            :class="editFocusClass('poi')"
            @change="applySelectedPoi"
          >
            <el-option
              v-for="poi in poiOptions"
              :key="poiOptionKey(poi)"
              :label="poiOptionLabel(poi)"
              :value="poiOptionKey(poi)"
            />
          </el-select>
          <el-input v-model="editForm.targetPoiName" placeholder="或手动填写挂载地标名称" clearable />
        </div>
        <el-input
          v-model="editForm.fissionText"
          type="textarea"
          :rows="6"
          placeholder="请输入发布文案"
          :class="editFocusClass('copy')"
        />
        <el-input v-model="editForm.failureReason" type="textarea" :rows="4" placeholder="失败原因，可选" clearable />
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button @click="closeEditDialog">取消</el-button>
          <el-button type="primary" :loading="actionLoading" @click="saveTaskEdit">保存修改</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="publishCheckVisible" title="发布前确认" width="920px">
      <div v-loading="publishChecking" class="space-y-5">
        <template v-if="publishCheckResult">
          <el-alert
            v-if="publishCheckResult.ready"
            type="success"
            :closable="false"
            show-icon
            title="任务资料完整，可以进入发布队列"
            description="发布前仍建议人工扫一眼视频、文案和 POI，避免文案杂乱或地址漏挂。"
          />
          <el-alert
            v-else
            type="error"
            :closable="false"
            show-icon
            title="任务暂不建议发布"
            description="请先补齐红色检查项，再重新确认。系统不会用假通过掩盖缺账号、缺文案、缺视频或缺 POI。"
          />

          <div class="publish-check-grid">
            <section class="publish-check-panel">
              <div class="publish-check-section-title">发布资料</div>
              <div class="publish-check-meta">
                <span>发布账号</span>
                <strong>{{ taskAccountLabel(publishCheckResult.task) }}</strong>
              </div>
              <div class="publish-check-meta">
                <span>账号人设</span>
                <strong>{{ personaLabel(publishCheckResult.task) }}</strong>
              </div>
              <div class="publish-check-meta">
                <span>平台区域</span>
                <strong>{{ routeLabel(publishCheckResult.task) }}</strong>
              </div>
              <div class="publish-check-meta">
                <span>挂载 POI</span>
                <strong>{{ poiLabel(publishCheckResult.task) }}</strong>
              </div>
              <div class="publish-check-meta">
                <span>任务状态</span>
                <el-tag :type="tagType(publishCheckResult.task.status)" round>
                  {{ statusLabel(publishCheckResult.task.status) }}
                </el-tag>
              </div>
            </section>

            <section class="publish-check-panel">
              <div class="publish-check-section-title">剪辑后视频</div>
              <video
                v-if="checkedPreviewUrl()"
                class="publish-check-video"
                :src="checkedPreviewUrl()"
                controls
                preload="metadata"
              />
              <el-empty v-else description="当前任务没有可在线预览的视频链接" :image-size="80" />
              <p class="mt-3 text-xs leading-6 text-gray-500">
                如果这里无法播放，先检查剪辑输出是否在系统视频目录内；不要在看不到成片时直接发布。
              </p>
            </section>
          </div>

          <section class="publish-check-panel">
            <div class="publish-check-section-title">发布文案</div>
            <div class="publish-check-copy">
              {{ publishCheckResult.task.fission_text || "未填写发布文案" }}
            </div>
          </section>

          <section class="publish-check-panel">
            <div class="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div class="publish-check-section-title">检查结果</div>
              <el-tag :type="publishCheckResult.ready ? 'success' : 'danger'" round>
                {{ publishCheckResult.errors.length }} 个阻断 / {{ publishCheckResult.warnings.length }} 个提醒
              </el-tag>
            </div>
            <div class="publish-check-list">
              <div
                v-for="item in publishCheckResult.checks"
                :key="item.code"
                class="publish-check-item"
                :class="`publish-check-item--${item.level}`"
              >
                <el-tag :type="publishCheckTagType(item.level)" size="small" effect="plain">
                  {{ publishCheckLevelLabel(item.level) }}
                </el-tag>
                <span>{{ item.message }}</span>
                <el-button
                  v-if="item.level === 'error'"
                  class="ml-auto"
                  size="small"
                  type="primary"
                  plain
                  @click="openEditDialog(publishCheckResult.task, publishCheckTarget(item.code))"
                >
                  {{ publishCheckActionLabel(item.code) }}
                </el-button>
                <el-button
                  v-else-if="isCopyWarning(item.code)"
                  class="ml-auto"
                  size="small"
                  type="warning"
                  plain
                  :loading="actionLoading"
                  @click="cleanupCopy(publishCheckResult.task)"
                >
                  一键整理文案
                </el-button>
              </div>
            </div>
          </section>
        </template>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button @click="publishCheckVisible = false">关闭</el-button>
          <el-button
            v-if="publishCheckResult && !publishCheckResult.ready"
            type="success"
            plain
            :loading="actionLoading"
            @click="repairPublishInputs(publishCheckResult.task)"
          >
            一键体检并自动补齐
          </el-button>
          <el-button v-if="publishCheckResult && !publishCheckResult.ready" type="primary" @click="openEditDialog(publishCheckResult.task)">
            去编辑补齐
          </el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog v-model="dispatchRuleVisible" title="内容组运营调度规则" width="760px">
      <div class="space-y-5">
        <el-form label-position="top">
          <div class="grid gap-4 md:grid-cols-3">
            <el-form-item label="养号最大并发">
              <el-input-number v-model="dispatchRules.maxWarmupConcurrent" :min="1" :max="5" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="发布最大并发">
              <el-input-number v-model="dispatchRules.maxPublishConcurrent" :min="1" :max="3" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="内容组每日发布上限">
              <el-input-number v-model="dispatchRules.matrixDailyPublishLimit" :min="1" :max="200" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="单账号每日发布上限">
              <el-input-number v-model="dispatchRules.dailyPublishLimitPerAccount" :min="0" :max="20" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="新号每日发布上限">
              <el-input-number v-model="dispatchRules.newAccountDailyPublishLimit" :min="0" :max="5" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="主力号每日发布上限">
              <el-input-number v-model="dispatchRules.mainAccountDailyPublishLimit" :min="0" :max="10" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="单账号最小发布间隔（分钟）">
              <el-input-number v-model="dispatchRules.minPublishIntervalMinutes" :min="0" :max="1440" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="新号最小发布间隔（分钟）">
              <el-input-number v-model="dispatchRules.newAccountMinPublishIntervalMinutes" :min="0" :max="1440" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="风险冷却时间（分钟）">
              <el-input-number v-model="dispatchRules.riskCooldownMinutes" :min="0" :max="1440" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="连续失败熔断次数">
              <el-input-number v-model="dispatchRules.accountFailureCircuitBreakerThreshold" :min="0" :max="20" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="熔断暂停时间（分钟）">
              <el-input-number
                v-model="dispatchRules.accountFailureCircuitBreakerCooldownMinutes"
                :min="0"
                :max="1440"
                class="!w-full"
                size="large"
              />
            </el-form-item>
            <el-form-item label="发布启动间隔（秒）">
              <el-input-number v-model="dispatchRules.dispatchStartGapSeconds" :min="0" :max="3600" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="发布后冷却最短（秒）">
              <el-input-number v-model="dispatchRules.postPublishCooldownSecondsMin" :min="0" :max="7200" class="!w-full" size="large" />
            </el-form-item>
            <el-form-item label="发布后冷却最长（秒）">
              <el-input-number v-model="dispatchRules.postPublishCooldownSecondsMax" :min="0" :max="7200" class="!w-full" size="large" />
            </el-form-item>
          </div>
          <el-form-item label="允许发布时段">
            <el-input
              v-model="dispatchRules.activeTimeWindowsText"
              type="textarea"
              :rows="3"
              placeholder="每行一个时段，例如：09:30-11:30"
            />
          </el-form-item>
        </el-form>
        <div class="rounded-lg border border-blue-100 bg-blue-50 p-4 text-sm leading-7 text-blue-700">
          并发越高不代表效果越好。多账号发布默认走“单并发、错峰启动、发布后冷却、连续失败熔断”的托底协议；验证码、登录异常、操作频繁会触发账号冷却。小红书为交付版半自动发布，遇到登录、验证码或风控必须人工处理。
        </div>
      </div>

      <template #footer>
        <div class="flex justify-end gap-3">
          <el-button @click="dispatchRuleVisible = false">取消</el-button>
          <el-button type="primary" :loading="ruleSaving" @click="saveDispatchRules">保存规则</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { apiFetch, withApiBase } from "../utils/api";

const props = withDefaults(
  defineProps<{
    embedded?: boolean;
  }>(),
  {
    embedded: false,
  },
);

interface TaskRecord {
  id: number;
  account_id: number | null;
  account_display_name: string | null;
  persona_snapshot: Record<string, unknown>;
  copy_id: string | null;
  script_variant_id: string | null;
  copy_performance: Record<string, unknown>;
  edit_settings: Record<string, unknown>;
  poi_locked: boolean;
  target_platform: string | null;
  status: string;
  target_city: string | null;
  target_zone_tag: string | null;
  target_poi_id: string | null;
  target_poi_name: string | null;
  target_poi_payload: Record<string, unknown>;
  original_video_path: string;
  obfuscated_video_path: string | null;
  fission_text: string;
  failure_reason: string | null;
  created_at: string;
  scheduled_at: string | null;
  published_at: string | null;
}

interface SystemStatusResponse {
  scheduler: { active: boolean };
  monitor: { active: boolean };
  queue: {
    total: number;
    pending: number;
    scheduled: number;
    publishing: number;
    waiting_manual_action: number;
    published: number;
    failed: number;
    cancelled: number;
  };
  recent_failures: FailureTaskSummary[];
  pending_task_warnings?: TaskReadinessWarning[];
}

interface ActiveTimeWindow {
  start: string;
  end: string;
}

interface DispatchRuleResponse {
  daily_account_limit: number;
  active_start: string;
  active_end: string;
  matrix_daily_publish_limit: number;
  max_warmup_concurrent: number;
  max_publish_concurrent: number;
  daily_publish_limit_per_account: number;
  new_account_daily_publish_limit: number;
  main_account_daily_publish_limit: number;
  min_publish_interval_minutes: number;
  new_account_min_publish_interval_minutes: number;
  main_account_min_publish_interval_minutes: number;
  risk_cooldown_minutes: number;
  account_failure_circuit_breaker_threshold: number;
  account_failure_circuit_breaker_cooldown_minutes: number;
  dispatch_start_gap_seconds: number;
  post_publish_cooldown_seconds_min: number;
  post_publish_cooldown_seconds_max: number;
  active_time_windows: ActiveTimeWindow[];
  warmup_daily_minutes_min: number;
  warmup_daily_minutes_max: number;
}

interface PlatformCapabilityItem {
  key: string;
  label: string;
  supports_publish: boolean;
  commercial_ready: boolean;
  experimental: boolean;
  geo_signal_only: boolean;
  auto_publish_supported: boolean;
  manual_publish_recommended: boolean;
  publish_mode: string;
  commercial_note: string;
  supports_login_hijack: boolean;
  supports_launch_environment: boolean;
  supports_warmup: boolean;
  supports_lead_monitoring: boolean;
}

interface FailureTaskSummary {
  id: number;
  account_id: number | null;
  status: string;
  failure_reason: string | null;
  target_city: string | null;
  target_zone_tag: string | null;
  created_at: string;
}

interface TaskReadinessWarning {
  id: number;
  account_id: number | null;
  target_platform: string | null;
  status: string;
  target_city: string | null;
  target_zone_tag: string | null;
  warning_codes: string[];
  message: string;
}

interface CommercialReadinessCheck {
  key: string;
  label: string;
  level: "ok" | "warning" | "error" | string;
  message: string;
}

interface CommercialAccountPoolSummary {
  total: number;
  connected: number;
  publishable: number;
  cooldown: number;
  invalid: number;
  new_account: number;
  normal_account: number;
  main_account: number;
  risk_account: number;
}

interface CommercialPoiPoolSummary {
  zone_count: number;
  deployable_zone_count: number;
  total_poi_count: number;
  deployable_poi_count: number;
  min_spacing_meters: number;
}

interface CommercialReadinessResponse {
  ready: boolean;
  level: "ok" | "warning" | "error" | string;
  message: string;
  checks: CommercialReadinessCheck[];
  account_pool: CommercialAccountPoolSummary;
  poi_pool: CommercialPoiPoolSummary;
  queue: SystemStatusResponse["queue"];
  recent_failures: FailureTaskSummary[];
  pending_task_warnings: TaskReadinessWarning[];
}

interface TaskRetryAfterPreflightResponse {
  task_id: number;
  ready: boolean;
  account_id: number | null;
  account_status: string | null;
  probe_status: string | null;
  message: string;
  task: TaskRecord;
}

interface PublishCheckItem {
  code: string;
  level: "error" | "warning" | "ok";
  message: string;
}

interface PublishCheckResponse {
  task_id: number;
  ready: boolean;
  errors: PublishCheckItem[];
  warnings: PublishCheckItem[];
  checks: PublishCheckItem[];
  preview_url: string | null;
  task: TaskRecord;
}

interface RepairPublishInputsResponse {
  task_id: number;
  ready: boolean;
  repaired_fields: string[];
  remaining_error_codes: string[];
  message: string;
  publish_check: PublishCheckResponse;
  task: TaskRecord;
}

interface CopyCleanupResponse {
  task_id: number;
  changed: boolean;
  original_text: string;
  cleaned_text: string;
  warning_codes: string[];
  message: string;
  publish_check: PublishCheckResponse;
  task: TaskRecord;
}

interface AccountOption {
  id: number;
  platform: string;
  account_uid: string;
  display_name: string | null;
  login_name: string | null;
  target_city: string | null;
  area_keyword: string | null;
  auth_status: string;
}

interface PoiOption {
  id: number;
  poi_id: string;
  name: string;
  city: string;
  zone_tag: string;
  address?: string | null;
  location?: string | null;
  deployable?: boolean;
}

interface PoiAssetResponse {
  poi_list: PoiOption[];
}

type EditFocusTarget = "account" | "video" | "poi" | "copy" | null;

const WAITING_MANUAL_ACTION = "waiting_manual_action";
const TASK_POLL_INTERVAL_MS = 10000;

const loading = ref(false);
const actionLoading = ref(false);
const diagnosticsExporting = ref(false);
const backupExporting = ref(false);
const editVisible = ref(false);
const publishCheckVisible = ref(false);
const publishChecking = ref(false);
const dispatchRuleVisible = ref(false);
const ruleSaving = ref(false);
const readinessLoading = ref(false);
const currentTaskId = ref<number | null>(null);
const currentEditTask = ref<TaskRecord | null>(null);
const publishCheckResult = ref<PublishCheckResponse | null>(null);
const editFocusTarget = ref<EditFocusTarget>(null);
const tasks = ref<TaskRecord[]>([]);
const accountOptions = ref<AccountOption[]>([]);
const poiOptions = ref<PoiOption[]>([]);
const poiLoading = ref(false);
const platformCapabilities = ref<PlatformCapabilityItem[]>([]);
const recentFailures = ref<FailureTaskSummary[]>([]);
const pendingTaskWarnings = ref<TaskReadinessWarning[]>([]);
const commercialReadiness = reactive<CommercialReadinessResponse>({
  ready: false,
  level: "warning",
  message: "",
  checks: [],
  account_pool: {
    total: 0,
    connected: 0,
    publishable: 0,
    cooldown: 0,
    invalid: 0,
    new_account: 0,
    normal_account: 0,
    main_account: 0,
    risk_account: 0,
  },
  poi_pool: {
    zone_count: 0,
    deployable_zone_count: 0,
    total_poi_count: 0,
    deployable_poi_count: 0,
    min_spacing_meters: 1000,
  },
  queue: {
    total: 0,
    pending: 0,
    scheduled: 0,
    publishing: 0,
    waiting_manual_action: 0,
    published: 0,
    failed: 0,
    cancelled: 0,
  },
  recent_failures: [],
  pending_task_warnings: [],
});
const systemStatus = reactive({ scheduler: false, monitor: false });
const runtimeQueue = reactive({
  total: 0,
  pending: 0,
  scheduled: 0,
  publishing: 0,
  waitingManualAction: 0,
  published: 0,
  failed: 0,
  cancelled: 0,
});
const dispatchRules = reactive({
  dailyAccountLimit: 2,
  activeStart: "09:30",
  activeEnd: "21:30",
  matrixDailyPublishLimit: 6,
  maxWarmupConcurrent: 3,
  maxPublishConcurrent: 1,
  dailyPublishLimitPerAccount: 2,
  newAccountDailyPublishLimit: 1,
  mainAccountDailyPublishLimit: 3,
  minPublishIntervalMinutes: 240,
  newAccountMinPublishIntervalMinutes: 360,
  mainAccountMinPublishIntervalMinutes: 180,
  riskCooldownMinutes: 720,
  accountFailureCircuitBreakerThreshold: 3,
  accountFailureCircuitBreakerCooldownMinutes: 720,
  dispatchStartGapSeconds: 180,
  postPublishCooldownSecondsMin: 300,
  postPublishCooldownSecondsMax: 900,
  activeTimeWindowsText: "09:30-11:30\n14:00-17:30\n19:00-21:30",
  warmupDailyMinutesMin: 10,
  warmupDailyMinutesMax: 20,
});

const filters = reactive({
  accountId: undefined as number | undefined,
  status: "",
});

const editForm = reactive({
  accountId: null as number | null,
  videoPath: "",
  selectedPoiKey: "",
  targetPoiId: "",
  fissionText: "",
  targetPoiName: "",
  status: "",
  failureReason: "",
});
const notifiedWaitingTaskIds = new Set<number>();
let waitingReminderVisible = false;
let taskPollingTimer: number | null = null;

const pendingCount = computed(() =>
  tasks.value.filter((task) => ["pending", "scheduled", "publishing"].includes(task.status)).length,
);
const waitingCount = computed(() => tasks.value.filter((task) => task.status === WAITING_MANUAL_ACTION).length);
const publishedCount = computed(() => tasks.value.filter((task) => task.status === "published").length);
const failedCount = computed(() => tasks.value.filter((task) => task.status === "failed").length);
const connectedAccountOptions = computed(() => accountOptions.value.filter((account) => account.auth_status === "connected"));
const accountUsageStats = computed(() =>
  countBy(tasks.value, (task) => taskAccountLabel(task)).slice(0, 8),
);
const poiUsageStats = computed(() =>
  countBy(tasks.value.filter((task) => Boolean(task.target_poi_name || task.target_poi_id)), (task) =>
    task.target_poi_name || task.target_poi_id || "未挂载POI",
  ).slice(0, 8),
);
const copyUsageStats = computed(() =>
  countBy(tasks.value, (task) => copyLabel(task))
    .slice(0, 8)
    .map((item) => ({
      ...item,
      performance: copyPerformanceLabel(tasks.value.find((task) => copyLabel(task) === item.label)),
    })),
);
const commercialReadinessLabel = computed(() => {
  if (commercialReadiness.level === "ok") return "可以小多条试跑";
  if (commercialReadiness.level === "error") return "暂不建议试跑";
  return "可试跑但需盯盘";
});
const commercialReadinessTagType = computed((): "success" | "warning" | "danger" => {
  if (commercialReadiness.level === "ok") return "success";
  if (commercialReadiness.level === "error") return "danger";
  return "warning";
});

const taskStatusOptions = [
  { value: "pending", label: "待发布" },
  { value: "scheduled", label: "已排期" },
  { value: "publishing", label: "发布中" },
  { value: WAITING_MANUAL_ACTION, label: "等待人工确认" },
  { value: "published", label: "已发布" },
  { value: "failed", label: "发布失败" },
  { value: "cancelled", label: "已取消" },
] as const;

function buildQuery(): string {
  const params = new URLSearchParams();
  if (filters.accountId) params.set("account_id", String(filters.accountId));
  if (filters.status.trim()) params.set("status_filter", filters.status.trim());
  return params.toString();
}

function routeLabel(task: TaskRecord): string {
  const platform = platformLabel(task.target_platform);
  if (task.target_city && task.target_zone_tag) {
    return `${platform} / ${task.target_city} / ${task.target_zone_tag}`;
  }
  if (task.target_city) {
    return `${platform} / ${task.target_city}`;
  }
  return `${platform} / 未配置区域`;
}

function countBy<T>(items: T[], getLabel: (item: T) => string): Array<{ key: string; label: string; count: number }> {
  const counter = new Map<string, { label: string; count: number }>();
  items.forEach((item) => {
    const label = getLabel(item) || "未命名";
    const current = counter.get(label) ?? { label, count: 0 };
    current.count += 1;
    counter.set(label, current);
  });
  return Array.from(counter.entries())
    .map(([key, value]) => ({ key, ...value }))
    .sort((left, right) => right.count - left.count || left.label.localeCompare(right.label, "zh-CN"));
}

function taskAccountLabel(task: TaskRecord): string {
  if (task.account_display_name) return task.account_display_name;
  if (task.account_id) return `账号 ${task.account_id}`;
  return "待调度分配";
}

function accountOptionLabel(account: AccountOption): string {
  const name = account.display_name || account.login_name || account.account_uid || `账号 ${account.id}`;
  const area = [account.target_city, account.area_keyword].filter(Boolean).join("/");
  return area ? `${name}（${platformLabel(account.platform)} / ${area}）` : `${name}（${platformLabel(account.platform)}）`;
}

function personaLabel(task: TaskRecord): string {
  const persona = task.persona_snapshot || {};
  const parts = [persona.role_identity, persona.industry_type, persona.speaking_tone]
    .map((item) => (typeof item === "string" ? item.trim() : ""))
    .filter(Boolean);
  return parts.length ? parts.join(" / ") : "通用人设";
}

function copyLabel(task: TaskRecord): string {
  return task.copy_id || task.script_variant_id || shortText(task.fission_text, 18);
}

function shortText(value: string, limit: number): string {
  const text = String(value || "").replace(/\s+/g, " ").trim();
  return text.length > limit ? `${text.slice(0, limit)}...` : text || "-";
}

function copyPerformanceLabel(task?: TaskRecord): string {
  if (!task) return "待发布";
  const performance = task.copy_performance || {};
  const views = Number(performance.views ?? performance.play_count ?? 0);
  const leads = Number(performance.leads ?? performance.lead_count ?? 0);
  if (views > 0 || leads > 0) {
    return `${views} 播放 / ${leads} 线索`;
  }
  if (task.status === "published") return "已发布，待回填";
  return "待发布";
}

function routeTagType(task: TaskRecord): "success" | "info" | "warning" {
  if (task.target_city && task.target_zone_tag) {
    return task.target_poi_name ? "success" : "info";
  }
  return "warning";
}

function platformLabel(platform: string | null | undefined): string {
  if (platform === "douyin") return "抖音";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "视频号";
  if (platform === "xiaohongshu") return "小红书";
  return "未指定平台";
}

function fallbackPoiText(task: TaskRecord): string {
  if (task.target_city && task.target_zone_tag) {
    return `${task.target_city} / ${task.target_zone_tag}（待抽地标）`;
  }
  return "-";
}

function poiLabel(task: TaskRecord): string {
  return task.target_poi_name || task.target_poi_id || fallbackPoiText(task);
}

function poiOptionKey(poi: PoiOption): string {
  return `${poi.id}:${poi.poi_id || poi.name}`;
}

function poiOptionLabel(poi: PoiOption): string {
  const area = [poi.city, poi.zone_tag].filter(Boolean).join("/");
  const address = poi.address ? ` / ${poi.address}` : "";
  return `${poi.name}${area ? `（${area}${address}）` : ""}`;
}

function applySelectedPoi(value: string): void {
  const selected = poiOptions.value.find((poi) => poiOptionKey(poi) === value);
  if (!selected) return;
  editForm.targetPoiId = selected.poi_id || selected.name;
  editForm.targetPoiName = selected.name;
}

async function autoFillCurrentTask(): Promise<void> {
  const task = currentEditTask.value;
  if (!task) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}/repair-publish-inputs`, { method: "POST" });
    const payload = (await response.json().catch(() => ({}))) as RepairPublishInputsResponse & { detail?: string };
    if (!response.ok) {
      throw new Error(payload.detail || "自动补齐失败");
    }

    const repairedTask = payload.task;
    currentEditTask.value = repairedTask;
    editForm.accountId = repairedTask.account_id;
    editForm.videoPath = repairedTask.obfuscated_video_path || "";
    editForm.targetPoiId = repairedTask.target_poi_id || "";
    editForm.targetPoiName = repairedTask.target_poi_name || "";
    editForm.fissionText = repairedTask.fission_text;
    editForm.status = repairedTask.status;
    editForm.failureReason = repairedTask.failure_reason || "";
    publishCheckResult.value = payload.publish_check;
    await loadTasks();

    if (!editForm.fissionText.trim()) {
      editFocusTarget.value = "copy";
      ElMessage.warning("文案没有可靠来源，仍需要人工补一句真实发布文案。");
      return;
    }

    if (payload.ready) {
      ElMessage.success(payload.message || "已自动补齐，保存前请确认视频、文案和 POI。");
    } else {
      ElMessage.warning(payload.message || "已补齐可补项，仍有项目需要人工处理。");
    }
    return;
  } catch (error) {
    ElMessage.warning(error instanceof Error ? error.message : "系统自动补齐失败，已切换备用匹配。");
  } finally {
    actionLoading.value = false;
  }

  const matchedAccount = findBestAccountForTask(task);
  if (!editForm.accountId && matchedAccount) {
    editForm.accountId = matchedAccount.id;
  }

  const existingVideoPath = String(task.obfuscated_video_path || task.original_video_path || "").trim();
  if (!editForm.videoPath && existingVideoPath) {
    editForm.videoPath = existingVideoPath;
  }

  if (!editForm.targetPoiName && poiOptions.value.length) {
    const selectedPoi = poiOptions.value[0];
    editForm.selectedPoiKey = poiOptionKey(selectedPoi);
    editForm.targetPoiId = selectedPoi.poi_id || selectedPoi.name;
    editForm.targetPoiName = selectedPoi.name;
  }

  if (!editForm.fissionText.trim()) {
    editFocusTarget.value = "copy";
    ElMessage.warning("文案没有可靠来源，仍需要人工补一句真实发布文案。");
    return;
  }

  ElMessage.success("已自动补齐可匹配的账号、视频路径和 POI。保存前请确认文案。");
}

function findBestAccountForTask(task: TaskRecord): AccountOption | undefined {
  const targetPlatform = task.target_platform || "";
  const targetCity = task.target_city || "";
  const targetZone = task.target_zone_tag || "";
  const candidates = connectedAccountOptions.value.filter((account) => {
    if (targetPlatform && account.platform !== targetPlatform) return false;
    if (targetCity && account.target_city && account.target_city !== targetCity) return false;
    if (targetZone && account.area_keyword && account.area_keyword !== targetZone) return false;
    return true;
  });
  return candidates[0] || connectedAccountOptions.value.find((account) => !targetPlatform || account.platform === targetPlatform);
}

function manualHint(task: TaskRecord): string | null {
  const payload = task.target_poi_payload ?? {};
  const hint = payload.manual_hint;
  return typeof hint === "string" && hint.trim() ? hint.trim() : null;
}

function checkedPreviewUrl(): string {
  return publishCheckResult.value?.preview_url ? withApiBase(publishCheckResult.value.preview_url) : "";
}

function publishCheckLevelLabel(level: PublishCheckItem["level"]): string {
  if (level === "error") return "阻断";
  if (level === "warning") return "提醒";
  return "通过";
}

function publishCheckTagType(level: PublishCheckItem["level"]): "danger" | "warning" | "success" {
  if (level === "error") return "danger";
  if (level === "warning") return "warning";
  return "success";
}

function publishCheckTarget(code: string): EditFocusTarget {
  if (code === "missing_account" || code === "account_not_connected") return "account";
  if (code === "missing_video") return "video";
  if (code === "missing_poi") return "poi";
  if (code === "missing_copy") return "copy";
  return null;
}

function publishCheckActionLabel(code: string): string {
  const target = publishCheckTarget(code);
  if (target === "account") return "补账号";
  if (target === "video") return "补视频";
  if (target === "poi") return "补POI";
  if (target === "copy") return "补文案";
  return "去补齐";
}

function isCopyWarning(code: string): boolean {
  return ["copy_too_long", "generic_marketing_copy", "repeated_punctuation"].includes(code);
}

function focusTargetCode(target: EditFocusTarget): string {
  if (target === "account") return "missing_account";
  if (target === "video") return "missing_video";
  if (target === "poi") return "missing_poi";
  if (target === "copy") return "missing_copy";
  return "";
}

function editFocusClass(target: Exclude<EditFocusTarget, null>): string {
  return editFocusTarget.value === target ? "edit-focus-ring" : "";
}

function capabilityState(value: boolean): string {
  return value ? "支持" : "未开放";
}

function capabilityTagType(value: boolean): "success" | "info" {
  return value ? "success" : "info";
}

function readinessLevelLabel(level: string): string {
  if (level === "ok") return "正常";
  if (level === "error") return "阻断";
  return "提醒";
}

function readinessLevelTagType(level: string): "success" | "warning" | "danger" {
  if (level === "ok") return "success";
  if (level === "error") return "danger";
  return "warning";
}

function readinessCheckClass(level: string): string {
  if (level === "error") return "border-red-100";
  if (level === "warning") return "border-amber-100";
  return "border-emerald-100";
}

function failureRouteLabel(task: FailureTaskSummary): string {
  if (task.target_city && task.target_zone_tag) {
    return `${task.target_city} / ${task.target_zone_tag}`;
  }
  return task.target_city || "-";
}

function warningRouteLabel(task: TaskReadinessWarning): string {
  const platform = platformLabel(task.target_platform);
  if (task.target_city && task.target_zone_tag) {
    return `${platform} / ${task.target_city} / ${task.target_zone_tag}`;
  }
  if (task.target_city) {
    return `${platform} / ${task.target_city}`;
  }
  return `${platform} / 未配置区域`;
}

function formatActiveTimeWindows(windows: ActiveTimeWindow[] | undefined, activeStart: string, activeEnd: string): string {
  const safeWindows = Array.isArray(windows) && windows.length ? windows : [{ start: activeStart, end: activeEnd }];
  return safeWindows
    .filter((item) => item.start && item.end)
    .map((item) => `${item.start}-${item.end}`)
    .join("\n");
}

function parseActiveTimeWindows(rawValue: string): ActiveTimeWindow[] {
  const parsed = rawValue
    .split(/\r?\n/g)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [start, end] = line.split("-").map((item) => item.trim());
      return { start, end };
    })
    .filter((item) => isValidHHMM(item.start) && isValidHHMM(item.end));
  return parsed.length ? parsed : [{ start: "09:30", end: "21:30" }];
}

function isValidHHMM(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(value);
}

async function loadSystemStatus(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/system/status");
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) return;
    const status = payload as SystemStatusResponse;
    systemStatus.scheduler = status.scheduler.active;
    systemStatus.monitor = status.monitor.active;
    runtimeQueue.total = status.queue?.total ?? 0;
    runtimeQueue.pending = status.queue?.pending ?? 0;
    runtimeQueue.scheduled = status.queue?.scheduled ?? 0;
    runtimeQueue.publishing = status.queue?.publishing ?? 0;
    runtimeQueue.waitingManualAction = status.queue?.waiting_manual_action ?? 0;
    runtimeQueue.published = status.queue?.published ?? 0;
    runtimeQueue.failed = status.queue?.failed ?? 0;
    runtimeQueue.cancelled = status.queue?.cancelled ?? 0;
    recentFailures.value = status.recent_failures ?? [];
    pendingTaskWarnings.value = status.pending_task_warnings ?? [];
  } catch {
    // keep page resilient
  }
}

async function loadCommercialReadiness(): Promise<void> {
  readinessLoading.value = true;
  try {
    const response = await apiFetch("/api/v1/system/commercial-readiness");
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) return;
    const data = payload as CommercialReadinessResponse;
    commercialReadiness.ready = data.ready;
    commercialReadiness.level = data.level;
    commercialReadiness.message = data.message;
    commercialReadiness.checks = data.checks || [];
    commercialReadiness.account_pool = data.account_pool || commercialReadiness.account_pool;
    commercialReadiness.poi_pool = data.poi_pool || commercialReadiness.poi_pool;
    commercialReadiness.queue = data.queue;
    commercialReadiness.recent_failures = data.recent_failures || [];
    commercialReadiness.pending_task_warnings = data.pending_task_warnings || [];
  } catch {
    commercialReadiness.level = "warning";
    commercialReadiness.message = "体检结果暂时不可用，请稍后重试。";
  } finally {
    readinessLoading.value = false;
  }
}

async function loadPlatformCapabilities(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/system/platform-capabilities");
    const payload = await response.json().catch(() => []);
    if (!response.ok) return;
    platformCapabilities.value = payload as PlatformCapabilityItem[];
  } catch {
    // keep page resilient
  }
}

async function loadAccountOptions(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/social-accounts");
    const payload = await response.json().catch(() => []);
    if (!response.ok) {
      throw new Error(payload.detail || "加载账号列表失败");
    }
    accountOptions.value = payload as AccountOption[];
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载账号列表失败");
  }
}

async function loadPoiOptions(task?: TaskRecord): Promise<void> {
  poiLoading.value = true;
  try {
    const params = new URLSearchParams();
    if (task?.target_city) params.set("city", task.target_city);
    if (task?.target_zone_tag) params.set("zone_tag", task.target_zone_tag);
    const response = await apiFetch(`/api/v1/business/poi/assets${params.toString() ? `?${params.toString()}` : ""}`);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "加载 POI 地标失败");
    }
    poiOptions.value = (payload as PoiAssetResponse).poi_list || [];
  } catch (error) {
    poiOptions.value = [];
    ElMessage.error(error instanceof Error ? error.message : "加载 POI 地标失败");
  } finally {
    poiLoading.value = false;
  }
}

async function loadDispatchRules(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/system/dispatch-rules");
    const payload = (await response.json().catch(() => null)) as DispatchRuleResponse | null;
    if (!response.ok || !payload) return;
    dispatchRules.dailyAccountLimit = payload.daily_account_limit;
    dispatchRules.matrixDailyPublishLimit = payload.matrix_daily_publish_limit ?? 6;
    dispatchRules.maxWarmupConcurrent = payload.max_warmup_concurrent ?? 3;
    dispatchRules.maxPublishConcurrent = payload.max_publish_concurrent ?? 1;
    dispatchRules.dailyPublishLimitPerAccount = payload.daily_publish_limit_per_account ?? payload.daily_account_limit;
    dispatchRules.newAccountDailyPublishLimit = payload.new_account_daily_publish_limit ?? 1;
    dispatchRules.mainAccountDailyPublishLimit = payload.main_account_daily_publish_limit ?? 3;
    dispatchRules.minPublishIntervalMinutes = payload.min_publish_interval_minutes ?? 240;
    dispatchRules.newAccountMinPublishIntervalMinutes = payload.new_account_min_publish_interval_minutes ?? 360;
    dispatchRules.mainAccountMinPublishIntervalMinutes = payload.main_account_min_publish_interval_minutes ?? 180;
    dispatchRules.riskCooldownMinutes = payload.risk_cooldown_minutes ?? 720;
    dispatchRules.accountFailureCircuitBreakerThreshold = payload.account_failure_circuit_breaker_threshold ?? 3;
    dispatchRules.accountFailureCircuitBreakerCooldownMinutes = payload.account_failure_circuit_breaker_cooldown_minutes ?? 720;
    dispatchRules.dispatchStartGapSeconds = payload.dispatch_start_gap_seconds ?? 180;
    dispatchRules.postPublishCooldownSecondsMin = payload.post_publish_cooldown_seconds_min ?? 300;
    dispatchRules.postPublishCooldownSecondsMax = payload.post_publish_cooldown_seconds_max ?? 900;
    dispatchRules.warmupDailyMinutesMin = payload.warmup_daily_minutes_min ?? 10;
    dispatchRules.warmupDailyMinutesMax = payload.warmup_daily_minutes_max ?? 20;
    dispatchRules.activeStart = payload.active_start;
    dispatchRules.activeEnd = payload.active_end;
    dispatchRules.activeTimeWindowsText = formatActiveTimeWindows(payload.active_time_windows, payload.active_start, payload.active_end);
  } catch {
    // keep page resilient
  }
}

function openDispatchRuleDialog(): void {
  dispatchRuleVisible.value = true;
}

async function saveDispatchRules(): Promise<void> {
  ruleSaving.value = true;
  try {
    const activeTimeWindows = parseActiveTimeWindows(dispatchRules.activeTimeWindowsText);
    const activeStart = activeTimeWindows[0]?.start || dispatchRules.activeStart;
    const activeEnd = activeTimeWindows[activeTimeWindows.length - 1]?.end || dispatchRules.activeEnd;
    const response = await apiFetch("/api/v1/system/dispatch-rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        daily_account_limit: dispatchRules.dailyPublishLimitPerAccount,
        matrix_daily_publish_limit: dispatchRules.matrixDailyPublishLimit,
        max_warmup_concurrent: dispatchRules.maxWarmupConcurrent,
        max_publish_concurrent: dispatchRules.maxPublishConcurrent,
        daily_publish_limit_per_account: dispatchRules.dailyPublishLimitPerAccount,
        new_account_daily_publish_limit: dispatchRules.newAccountDailyPublishLimit,
        main_account_daily_publish_limit: dispatchRules.mainAccountDailyPublishLimit,
        min_publish_interval_minutes: dispatchRules.minPublishIntervalMinutes,
        new_account_min_publish_interval_minutes: dispatchRules.newAccountMinPublishIntervalMinutes,
        main_account_min_publish_interval_minutes: dispatchRules.mainAccountMinPublishIntervalMinutes,
        risk_cooldown_minutes: dispatchRules.riskCooldownMinutes,
        account_failure_circuit_breaker_threshold: dispatchRules.accountFailureCircuitBreakerThreshold,
        account_failure_circuit_breaker_cooldown_minutes: dispatchRules.accountFailureCircuitBreakerCooldownMinutes,
        dispatch_start_gap_seconds: dispatchRules.dispatchStartGapSeconds,
        post_publish_cooldown_seconds_min: dispatchRules.postPublishCooldownSecondsMin,
        post_publish_cooldown_seconds_max: dispatchRules.postPublishCooldownSecondsMax,
        active_start: activeStart,
        active_end: activeEnd,
        active_time_windows: activeTimeWindows,
        warmup_daily_minutes_min: dispatchRules.warmupDailyMinutesMin,
        warmup_daily_minutes_max: dispatchRules.warmupDailyMinutesMax,
      }),
    });
    const payload = (await response.json().catch(() => ({}))) as Partial<DispatchRuleResponse> & { detail?: string };
    if (!response.ok) {
      throw new Error(payload.detail || "保存调度规则失败");
    }
    dispatchRules.dailyAccountLimit = payload.daily_account_limit ?? dispatchRules.dailyPublishLimitPerAccount;
    dispatchRules.dailyPublishLimitPerAccount = payload.daily_publish_limit_per_account ?? dispatchRules.dailyPublishLimitPerAccount;
    dispatchRules.matrixDailyPublishLimit = payload.matrix_daily_publish_limit ?? dispatchRules.matrixDailyPublishLimit;
    dispatchRules.maxWarmupConcurrent = payload.max_warmup_concurrent ?? dispatchRules.maxWarmupConcurrent;
    dispatchRules.maxPublishConcurrent = payload.max_publish_concurrent ?? dispatchRules.maxPublishConcurrent;
    dispatchRules.accountFailureCircuitBreakerThreshold =
      payload.account_failure_circuit_breaker_threshold ?? dispatchRules.accountFailureCircuitBreakerThreshold;
    dispatchRules.accountFailureCircuitBreakerCooldownMinutes =
      payload.account_failure_circuit_breaker_cooldown_minutes ?? dispatchRules.accountFailureCircuitBreakerCooldownMinutes;
    dispatchRules.dispatchStartGapSeconds = payload.dispatch_start_gap_seconds ?? dispatchRules.dispatchStartGapSeconds;
    dispatchRules.postPublishCooldownSecondsMin =
      payload.post_publish_cooldown_seconds_min ?? dispatchRules.postPublishCooldownSecondsMin;
    dispatchRules.postPublishCooldownSecondsMax =
      payload.post_publish_cooldown_seconds_max ?? dispatchRules.postPublishCooldownSecondsMax;
    dispatchRules.activeStart = payload.active_start || activeStart;
    dispatchRules.activeEnd = payload.active_end || activeEnd;
    dispatchRules.activeTimeWindowsText = formatActiveTimeWindows(payload.active_time_windows, dispatchRules.activeStart, dispatchRules.activeEnd);
    dispatchRuleVisible.value = false;
    ElMessage.success("全局调度规则已保存");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存调度规则失败");
  } finally {
    ruleSaving.value = false;
  }
}

async function loadTasks(): Promise<void> {
  loading.value = true;
  try {
    const query = buildQuery();
    const response = await apiFetch(`/api/v1/local-tasks${query ? `?${query}` : ""}`);
    const payload = await response.json().catch(() => []);
    if (!response.ok) {
      throw new Error(payload.detail || "加载任务列表失败");
    }
    tasks.value = payload as TaskRecord[];
    await loadSystemStatus();
    await loadCommercialReadiness();
    syncWaitingReminderCache();
    void maybeShowWaitingReminder();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载任务列表失败");
  } finally {
    loading.value = false;
  }
}

function syncWaitingReminderCache(): void {
  const currentWaitingIds = new Set(
    tasks.value.filter((task) => task.status === WAITING_MANUAL_ACTION).map((task) => task.id),
  );
  for (const taskId of Array.from(notifiedWaitingTaskIds)) {
    if (!currentWaitingIds.has(taskId)) {
      notifiedWaitingTaskIds.delete(taskId);
    }
  }
}

async function maybeShowWaitingReminder(): Promise<void> {
  if (waitingReminderVisible) return;

  const waitingTasks = tasks.value.filter(
    (task) => task.status === WAITING_MANUAL_ACTION && !notifiedWaitingTaskIds.has(task.id),
  );
  if (!waitingTasks.length) return;

  waitingReminderVisible = true;
  const lines = waitingTasks.slice(0, 3).map((task) => {
    const zone = routeLabel(task);
    const hint = manualHint(task) || "请检查平台发布页面，确认内容无误后完成发布或处理平台提示。";
    return `任务 #${task.id} / 区域 ${zone}\n${hint}`;
  });
  const suffix =
    waitingTasks.length > 3
      ? `\n\n另有 ${waitingTasks.length - 3} 条任务也在等待人工确认，可到发布调度中心继续处理。`
      : "";

  try {
    await ElMessageBox.alert(
      `以下任务已装填完成，正在等待老板手动点击发表：\n\n${lines.join("\n\n")}${suffix}`,
      "请人工确认平台发布",
      {
        confirmButtonText: "知道了",
        type: "warning",
        closeOnClickModal: false,
        closeOnPressEscape: true,
      },
    );
  } finally {
    waitingTasks.forEach((task) => notifiedWaitingTaskIds.add(task.id));
    waitingReminderVisible = false;
  }
}

async function openEditDialog(task: TaskRecord, focusTarget: EditFocusTarget = null): Promise<void> {
  currentTaskId.value = task.id;
  currentEditTask.value = task;
  editFocusTarget.value = focusTarget;
  editForm.accountId = task.account_id;
  editForm.videoPath = task.obfuscated_video_path || "";
  editForm.targetPoiId = task.target_poi_id || "";
  editForm.selectedPoiKey = "";
  editForm.fissionText = task.fission_text;
  editForm.targetPoiName = task.target_poi_name || "";
  editForm.status = task.status;
  editForm.failureReason = task.failure_reason || "";
  editVisible.value = true;
  if (!accountOptions.value.length) {
    await loadAccountOptions();
  }
  await loadPoiOptions(task);
  if (!editForm.targetPoiName && poiOptions.value.length && focusTarget === "poi") {
    autoFillCurrentTask();
  }
  if (focusTarget) {
    ElMessage.info(`请补齐：${publishCheckActionLabel(focusTargetCode(focusTarget))}`);
  }
}

function closeEditDialog(): void {
  editVisible.value = false;
  editFocusTarget.value = null;
  currentEditTask.value = null;
}

async function openPublishCheckDialog(task: TaskRecord): Promise<void> {
  publishCheckResult.value = null;
  publishCheckVisible.value = true;
  publishChecking.value = true;

  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}/publish-check`);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "发布前确认失败");
    }
    publishCheckResult.value = payload as PublishCheckResponse;
  } catch (error) {
    publishCheckVisible.value = false;
    ElMessage.error(error instanceof Error ? error.message : "发布前确认失败");
  } finally {
    publishChecking.value = false;
  }
}

async function repairPublishInputs(task: TaskRecord): Promise<void> {
  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}/repair-publish-inputs`, { method: "POST" });
    const payload = (await response.json().catch(() => ({}))) as RepairPublishInputsResponse & { detail?: string };
    if (!response.ok) {
      throw new Error(payload.detail || "自动补齐失败");
    }
    publishCheckResult.value = payload.publish_check;
    if (payload.ready) {
      ElMessage.success(payload.message || "已补齐可发布");
    } else {
      ElMessage.warning(payload.message || "已补齐可补项，仍有项目需要人工处理");
    }
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "自动补齐失败");
  } finally {
    actionLoading.value = false;
  }
}

async function cleanupCopy(task: TaskRecord): Promise<void> {
  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}/cleanup-copy`, { method: "POST" });
    const payload = (await response.json().catch(() => ({}))) as CopyCleanupResponse & { detail?: string };
    if (!response.ok) {
      throw new Error(payload.detail || "整理文案失败");
    }
    publishCheckResult.value = payload.publish_check;
    ElMessage.success(payload.message || "文案已整理");
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "整理文案失败");
  } finally {
    actionLoading.value = false;
  }
}

async function saveTaskEdit(): Promise<void> {
  if (!currentTaskId.value) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${currentTaskId.value}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        account_id: editForm.accountId,
        obfuscated_video_path: editForm.videoPath.trim() || undefined,
        fission_text: editForm.fissionText.trim(),
        target_poi_id: editForm.targetPoiId.trim() || editForm.targetPoiName.trim() || null,
        target_poi_name: editForm.targetPoiName.trim() || null,
        status: editForm.status.trim() || "pending",
        failure_reason: editForm.failureReason.trim() || null,
      }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "保存任务失败");
    }
    ElMessage.success("任务已更新");
    closeEditDialog();
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "保存任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function retryTask(task: TaskRecord): Promise<void> {
  const confirmed = window.confirm(
    `系统会先检查账号 ${task.account_id ?? "-"} 是否仍在线；账号掉线时不会强行发布。\n\n确定检查并重试任务 #${task.id} 吗？`,
  );
  if (!confirmed) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}/retry-after-preflight`, { method: "POST" });
    const payload = (await response.json().catch(() => ({}))) as Partial<TaskRetryAfterPreflightResponse> & { detail?: string };
    if (!response.ok) {
      throw new Error(payload.detail || "重试任务失败");
    }
    if (!payload.ready) {
      ElMessage.warning(payload.message || "账号状态不可用，请先重新登录账号后再重试。");
    } else {
      ElMessage.success(payload.message || "账号在线，任务已重新放回待发布队列");
    }
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "重试任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function toggleScheduler(active: boolean): Promise<void> {
  await toggleRuntimeService("scheduler", active);
}

async function toggleMonitor(active: boolean): Promise<void> {
  await toggleRuntimeService("monitor", active);
}

async function toggleRuntimeService(service: "scheduler" | "monitor", active: boolean): Promise<void> {
  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/system/${service}/toggle`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ active }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "切换运行状态失败");
    }
    ElMessage.success(payload.message || "运行状态已更新");
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "切换运行状态失败");
  } finally {
    actionLoading.value = false;
  }
}

async function cleanupReadinessWarnings(): Promise<void> {
  if (!pendingTaskWarnings.value.length) return;
  const previewIds = pendingTaskWarnings.value.map((item) => `#${item.id}`).join("、");
  if (!window.confirm(`将只清理体检标记为异常的待发布旧任务：${previewIds}\n\n不会删除已发布、失败或等待人工确认任务。确定继续吗？`)) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch("/api/v1/local-tasks/cleanup-readiness-warnings", { method: "DELETE" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "清理异常旧任务失败");
    }
    ElMessage.success(`已清理 ${payload.deleted_count ?? 0} 条异常旧任务`);
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "清理异常旧任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function resumeManualTask(task: TaskRecord): Promise<void> {
  const tip = manualHint(task) || "请确认你已经在页面里完成发布或处理平台提示，再执行恢复。";
  if (!window.confirm(`${tip}\n\n确认后系统会继续核验真实发表结果并完成运行环境清理。`)) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/tasks/${task.id}/resume`, { method: "POST" });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "恢复人工确认任务失败");
    }
    ElMessage.success("已通知系统继续核验发表结果，列表将自动刷新");
    await loadTasks();
    window.setTimeout(() => {
      void loadTasks();
    }, 1500);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "恢复人工确认任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function deleteTask(task: TaskRecord): Promise<void> {
  if (!window.confirm(`确定删除任务 #${task.id} 吗？`)) return;

  actionLoading.value = true;
  try {
    const response = await apiFetch(`/api/v1/local-tasks/${task.id}`, { method: "DELETE" });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "删除任务失败");
    }
    ElMessage.success("任务已删除");
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "删除任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function deleteTaskBatch(): Promise<void> {
  const scopeText = filters.accountId || filters.status.trim()
    ? "将删除当前筛选结果中的全部任务"
    : "将删除当前客户库中的全部任务";
  if (!window.confirm(`${scopeText}，确定继续吗？`)) return;

  actionLoading.value = true;
  try {
    const params = new URLSearchParams();
    if (filters.accountId) params.set("account_id", String(filters.accountId));
    if (filters.status.trim()) params.set("status_filter", filters.status.trim());

    const response = await apiFetch(`/api/v1/local-tasks/bulk-delete${params.toString() ? `?${params.toString()}` : ""}`, {
      method: "DELETE",
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "多条删除任务失败");
    }
    ElMessage.success(`已删除 ${payload.deleted_count ?? 0} 条任务`);
    await loadTasks();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "多条删除任务失败");
  } finally {
    actionLoading.value = false;
  }
}

async function exportDiagnostics(): Promise<void> {
  diagnosticsExporting.value = true;
  try {
    const response = await apiFetch("/api/v1/system/diagnostics/export", { method: "POST" }, 120000);
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "导出诊断包失败");
    }
    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") || "";
    const fileName = resolveDownloadFilename(disposition) || `matrix-diagnostics-${Date.now()}.zip`;
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
    ElMessage.success("诊断包已导出，可发给技术人员排查。");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "导出诊断包失败");
  } finally {
    diagnosticsExporting.value = false;
  }
}

async function exportDataBackup(): Promise<void> {
  backupExporting.value = true;
  try {
    const response = await apiFetch("/api/v1/system/backup/export", { method: "POST" }, 120000);
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || "导出数据备份失败");
    }
    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") || "";
    const fileName = resolveDownloadFilename(disposition) || `matrix-data-backup-${Date.now()}.zip`;
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
    ElMessage.success("数据备份已导出，请单独保存。");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "导出数据备份失败");
  } finally {
    backupExporting.value = false;
  }
}

function resolveDownloadFilename(contentDisposition: string): string {
  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    return decodeURIComponent(utf8Match[1].replace(/"/g, ""));
  }
  const asciiMatch = contentDisposition.match(/filename="?([^";]+)"?/i);
  return asciiMatch?.[1] || "";
}

function formatDate(value: string): string {
  if (!value) return "-";
  return new Date(value).toLocaleString("zh-CN", { hour12: false });
}

function statusLabel(status: string): string {
  switch (status) {
    case "pending":
      return "待发布";
    case "scheduled":
      return "已排期";
    case "publishing":
      return "发布中";
    case WAITING_MANUAL_ACTION:
      return "等待人工确认";
    case "published":
      return "已发布";
    case "failed":
      return "发布失败";
    case "cancelled":
      return "已取消";
    default:
      return status || "未知状态";
  }
}

function tagType(status: string): "info" | "success" | "warning" | "danger" {
  if (status === "pending" || status === "scheduled") return "warning";
  if (status === "publishing") return "info";
  if (status === WAITING_MANUAL_ACTION) return "warning";
  if (status === "published") return "success";
  if (status === "failed") return "danger";
  if (status === "cancelled") return "info";
  return "info";
}

onMounted(() => {
  void loadDispatchRules();
  void loadPlatformCapabilities();
  void loadAccountOptions();
  void loadCommercialReadiness();
  void loadTasks();
  taskPollingTimer = window.setInterval(() => {
    if (!loading.value && !actionLoading.value) {
      void loadTasks();
    }
  }, TASK_POLL_INTERVAL_MS);
});

onUnmounted(() => {
  if (taskPollingTimer !== null) {
    window.clearInterval(taskPollingTimer);
    taskPollingTimer = null;
  }
});
</script>

<style scoped>
.summary-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-radius: 10px;
  background: #fff;
  padding: 10px 12px;
  font-size: 13px;
  color: #4b5563;
}

.summary-row span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.summary-row strong {
  flex: 0 0 auto;
  color: #111827;
  font-weight: 600;
}

.publish-check-grid {
  display: grid;
  grid-template-columns: minmax(0, 0.9fr) minmax(0, 1.1fr);
  gap: 16px;
}

.publish-check-panel {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  background: #fff;
  padding: 16px;
}

.publish-check-section-title {
  font-size: 14px;
  font-weight: 700;
  color: #111827;
}

.publish-check-meta {
  margin-top: 12px;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  font-size: 13px;
  color: #6b7280;
}

.publish-check-meta strong {
  max-width: 62%;
  color: #111827;
  font-weight: 600;
  text-align: right;
  word-break: break-word;
}

.publish-check-video {
  margin-top: 14px;
  width: 100%;
  max-height: 360px;
  border-radius: 10px;
  background: #111827;
}

.publish-check-copy {
  margin-top: 12px;
  max-height: 220px;
  overflow: auto;
  white-space: pre-wrap;
  border-radius: 10px;
  background: #f9fafb;
  padding: 14px;
  font-size: 14px;
  line-height: 1.8;
  color: #374151;
}

.publish-check-list {
  display: grid;
  gap: 10px;
}

.publish-check-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border-radius: 10px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.7;
}

.publish-check-item--ok {
  background: #ecfdf5;
  color: #065f46;
}

.publish-check-item--warning {
  background: #fffbeb;
  color: #92400e;
}

.publish-check-item--error {
  background: #fef2f2;
  color: #991b1b;
}

.edit-focus-ring {
  border-radius: 8px;
  box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.18);
}

@media (max-width: 768px) {
  .publish-check-grid {
    grid-template-columns: 1fr;
  }

  .publish-check-meta {
    display: block;
  }

  .publish-check-meta strong {
    display: block;
    max-width: none;
    margin-top: 4px;
    text-align: left;
  }
}
</style>
