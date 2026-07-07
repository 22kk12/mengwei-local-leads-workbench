<template>
  <div class="fission-workstation-page">
    <el-card shadow="never" class="workflow-shell">
      <el-steps :active="currentStep" finish-status="success" align-center class="compact-steps">
        <el-step title="1. 策略与语料" description="先定义内容骨架" />
        <el-step title="2. AI 导演剧本" description="多条生成多套内容变体" />
        <el-step title="3. 自动渲染" description="每个视频绑定一套剧本渲染" />
        <el-step title="4. 任务装填发布" description="独立文案入全局池" />
      </el-steps>
    </el-card>

    <el-card v-show="currentStep === 0" shadow="hover" class="workflow-card">
      <template #header>
        <div class="card-header">
          <div>
            <h3>步骤 1：文案策略与五维语料</h3>
            <p>这里只负责“说什么、怎么开头、怎么转化”。剪辑参数放到第 3 步，避免文案设计和视频处理混在一起。</p>
          </div>
          <el-button plain @click="openAssistantDialog">AI 拓词助手</el-button>
        </div>
      </template>

      <div class="formula-panel">
        <div class="formula-panel__main">
          <strong>短视频爆款公式</strong>
          <span>路人钩子 -> 本地痛点 -> 判断标准 -> 可信证据 -> 低门槛 CTA</span>
        </div>
        <div class="formula-panel__grid">
          <div><b>0-2秒</b><span>人群点名或反常识提醒</span></div>
          <div><b>2-6秒</b><span>同城真实场景冲突</span></div>
          <div><b>6-15秒</b><span>给判断标准，不喊口号</span></div>
          <div><b>15-22秒</b><span>门店/案例/清单做证据</span></div>
          <div><b>22-30秒</b><span>评论关键词、私信、到店</span></div>
        </div>
      </div>

      <el-form label-position="top" class="strategy-form">
        <el-row :gutter="20">
          <el-col :xs="24" :md="10">
            <el-form-item label="行业关键词">
              <el-input v-model="strategyForm.keyword" placeholder="例如：紫砂茶器、婚礼策划、宠物服务" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="8">
            <el-form-item label="已扫描区县 / 商圈">
              <el-select v-model="selectedZoneKey" filterable clearable placeholder="请选择已扫描地址" @change="handleZoneChange">
                <el-option
                  v-for="option in zoneOptions"
                  :key="zoneKey(option)"
                  :label="zoneOptionLabel(option)"
                  :value="zoneKey(option)"
                />
              </el-select>
              <div class="inline-hint">
                {{ selectedZoneLabel ? `当前会自动使用 ${selectedZoneLabel} 作为同城路由` : "先选择已扫描区县，系统会自动带出城市和区域语境" }}
              </div>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="6">
            <el-form-item label="文案 / 剧本变体数量">
              <el-input-number v-model="strategyForm.scriptCount" :min="2" :max="24" class="full-width-number" />
              <div class="inline-hint">这个数量决定 AI 要生成几套正文、关键词、字幕和时间线方案。</div>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="20">
          <el-col :xs="24">
            <el-form-item label="SEO角色训练库">
              <el-select
                v-model="selectedTrainingProfileId"
                filterable
                clearable
                placeholder="选择老板真实资料；不选则使用当前输入的五维语料"
              >
                <el-option
                  v-for="profile in trainingProfiles"
                  :key="profile.id"
                  :label="trainingProfileLabel(profile)"
                  :value="profile.id"
                />
              </el-select>
              <div class="inline-hint">
                {{ selectedTrainingProfileHint }}
              </div>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="20">
          <el-col :xs="24">
            <el-form-item label="按哪些账号生成人设剧本">
              <el-select
                v-model="selectedAccountIds"
                multiple
                collapse-tags
                collapse-tags-tooltip
                filterable
                clearable
                placeholder="不选则走通用裂变；已选账号则按 persona_config 逐个生成"
              >
                <el-option
                  v-for="account in filteredAccountOptions"
                  :key="account.id"
                  :label="`${accountDisplayName(account)} / ${accountPersonaLabel(account)}`"
                  :value="account.id"
                />
              </el-select>
              <div class="inline-hint">{{ selectedAccountSummary }}</div>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="20">
          <el-col v-for="column in matrixColumns" :key="column.key" :xs="24" :sm="12" :xl="8">
            <el-form-item :label="column.label">
              <el-input
                v-model="matrixForm[column.key]"
                type="textarea"
                :rows="3"
                resize="none"
                :placeholder="column.placeholder"
              />
              <div class="inline-hint">{{ column.help }}</div>
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>

      <div class="wizard-footer">
        <el-button type="primary" :loading="isGeneratingScript" :disabled="!canGenerateScript" @click="handleStepOneNext">
          下一步：生成导演剧本
        </el-button>
      </div>
    </el-card>

    <el-card v-show="currentStep === 1" shadow="hover" class="workflow-card">
      <template #header>
        <div class="card-header">
          <div>
            <h3>步骤 2：AI 导演剧本</h3>
            <p>这里生成“视频里说的话”和“发布正文”：正文要路人化，字幕按爆款公式拆成钩子、价值、CTA，时间线只负责镜头提示。</p>
          </div>
          <el-button type="primary" :loading="isGeneratingScript" :disabled="!canGenerateScript" @click="handleGenerateDirectorScript">
            重新生成剧本
          </el-button>
        </div>
      </template>

      <div v-if="scriptVariants.length" class="step-grid">
        <el-card shadow="never" class="inner-panel">
          <div class="variant-toolbar">
            <el-tag type="success" round>共 {{ scriptVariants.length }} 套内容变体</el-tag>
            <el-tag type="info" round>当前查看 {{ selectedScriptVariant?.variant_id || "variant_01" }}</el-tag>
          </div>
          <div class="inline-hint">上面是全部内容变体列表，下面只显示当前选中的 1 套详情，包括正文、字幕和时间线。</div>
          <el-table :data="scriptVariants" highlight-current-row row-key="variant_id" @current-change="handleVariantSelect">
            <el-table-column prop="variant_id" label="变体" width="110" />
            <el-table-column label="绑定账号 / 人设" min-width="180">
              <template #default="{ row }">
                {{ row.account_id ? accountLabelById(row.account_id) : "通用内容变体" }}
              </template>
            </el-table-column>
            <el-table-column label="正文" min-width="280">
              <template #default="{ row }">{{ row.post_text }}</template>
            </el-table-column>
            <el-table-column label="关键词 / 标签" min-width="220">
              <template #default="{ row }">{{ row.seo_tags.map((tag: string) => `#${tag}`).join(" ") }}</template>
            </el-table-column>
          </el-table>
        </el-card>

        <el-card shadow="never" class="inner-panel" v-if="selectedScriptVariant">
          <el-alert
            type="info"
            show-icon
            :closable="false"
            title="这里展示的是当前选中剧本的完整细节。第 3 步渲染时，系统会按轮询方式把不同变体绑定给视频。"
            class="detail-alert"
          />
          <div class="inline-hint">当前账号：{{ selectedScriptAccountLabel }}</div>
          <div class="field-block">
            <label>发布正文（给平台正文区）</label>
            <el-input :model-value="selectedScriptVariant.post_text" type="textarea" :rows="4" readonly />
          </div>
          <div class="field-block">
            <label>视频口播/字幕（给视频画面）</label>
            <el-input :model-value="selectedScriptVariant.subtitle_text" type="textarea" :rows="4" readonly />
          </div>
          <div class="tag-wrap">
            <el-tag v-for="tag in selectedScriptVariant.seo_tags" :key="tag" round>#{{ tag }}</el-tag>
          </div>
          <div class="seo-score-panel">
            <el-tag type="success" round>SEO 内容质量 {{ selectedScriptVariant.seo_quality_score ?? 0 }} 分</el-tag>
            <el-tag v-if="selectedScriptVariant.seo_decision_keywords?.length" type="warning" round>
              关键词 {{ selectedScriptVariant.seo_decision_keywords.join(" / ") }}
            </el-tag>
            <el-tag v-if="selectedScriptVariant.seo_action_entry" type="info" round>
              行动入口 {{ selectedScriptVariant.seo_action_entry }}
            </el-tag>
          </div>
          <el-table :data="timelineRows" class="timeline-table">
            <el-table-column prop="timeRange" label="时间轴" width="150" />
            <el-table-column prop="actionLabel" label="动作" width="160" />
            <el-table-column prop="content" label="内容" min-width="280" />
          </el-table>
        </el-card>
      </div>
      <el-empty v-else description="请先生成导演剧本" />

      <div class="wizard-footer">
        <el-button @click="currentStep = 0">上一步</el-button>
        <el-button type="primary" :disabled="!scriptVariants.length" @click="handleStepTwoNext">下一步：确认剧本并渲染</el-button>
      </div>
    </el-card>

    <el-card v-show="currentStep === 2" shadow="hover" class="workflow-card">
      <template #header>
        <div class="card-header">
          <div>
            <h3>步骤 3：自动渲染</h3>
            <p>这里才是剪辑和成片处理：每个视频按轮询方式绑定一套剧本，独立渲染字幕、字卡与时间线。</p>
          </div>
          <div class="render-config-toolbar">
            <el-select v-model="renderForm.rendererMode" class="renderer-select">
              <el-option label="普通渲染（稳定快速）" value="ffmpeg" />
              <el-option label="高级渲染（去重增强）" value="hyperframes" />
            </el-select>
            <el-input-number v-model="renderForm.variantPerVideo" :min="1" :max="10" />
            <el-select v-model="renderForm.editStyle" class="edit-style-select">
              <el-option label="保留原比例" value="keep_original" />
              <el-option label="9:16 黑边适配" value="portrait_fit" />
              <el-option label="9:16 裁剪填满" value="portrait_crop" />
            </el-select>
          </div>
        </div>
      </template>

      <div class="render-dropzone">
        <el-upload drag multiple :auto-upload="false" :show-file-list="false" accept="video/*" :on-change="handleVideoSelected">
          <el-icon class="upload-icon"><UploadFilled /></el-icon>
          <p class="upload-title">点击或拖拽上传视频</p>
          <p class="upload-desc">上传后不会立刻乱剪，系统会根据导演剧本为每个渲染计划绑定一套内容变体。</p>
        </el-upload>
      </div>

      <div class="render-meta">
        <el-tag round>源视频 {{ uploadedVideos.length }} 个</el-tag>
        <el-tag v-if="uploadingVideoCount > 0" type="danger" round>上传中 {{ uploadingVideoCount }} 个</el-tag>
        <el-tag type="success" round>导演剧本 {{ scriptVariants.length }} 套</el-tag>
        <el-tag type="warning" round>目标成片 {{ totalVariantTarget }} 条</el-tag>
        <el-tag type="info" round>已渲染 {{ renderedVideos.length }} 条</el-tag>
        <el-tag type="primary" round>{{ renderPlanFormulaText }}</el-tag>
      </div>

      <el-alert
        :type="renderForm.rendererMode === 'hyperframes' ? 'success' : 'info'"
        show-icon
        :closable="false"
        :title="renderModeNotice"
        class="render-mode-alert"
      />

      <el-card shadow="never" class="clip-settings-panel">
        <template #header>
          <div class="clip-settings-header">
            <div>
              <h4>视频剪辑参数</h4>
              <p>这里不改文案逻辑，只处理画面和成片：比例、字幕、粗剪、音色预览和配乐。音色克隆走可插拔 sidecar，不塞进主客户端。</p>
            </div>
            <el-tag type="warning" round>安全边界：不承诺规避平台风控</el-tag>
          </div>
        </template>
        <div class="clip-settings-grid">
          <el-form-item label="成片时长（秒）">
            <el-input-number v-model="renderForm.targetDurationSeconds" :min="3" :max="180" class="full-width-number" />
          </el-form-item>
          <el-form-item label="画面处理">
            <div class="clip-switch-row">
              <el-switch v-model="renderForm.mirrorEnabled" active-text="镜像" />
              <el-switch v-model="renderForm.randomScaleEnabled" active-text="轻微缩放" />
            </div>
          </el-form-item>
          <el-form-item label="字幕样式">
            <el-select v-model="renderForm.subtitleStyle" class="full-width">
              <el-option label="清爽字幕" value="clean" />
              <el-option label="重点加粗" value="bold" />
              <el-option label="信任感说明" value="trust" />
            </el-select>
          </el-form-item>
          <el-form-item label="本地配乐路径">
            <el-input v-model="renderForm.musicPoolText" type="textarea" :rows="2" placeholder="每行一个本地音频路径，渲染时自动混入第一条可用配乐" />
          </el-form-item>
          <el-form-item label="音乐库">
            <el-upload multiple :auto-upload="false" :show-file-list="false" accept="audio/*" :on-change="handleMusicSelected">
              <el-button plain :loading="uploadingMusicCount > 0">导入本地音乐</el-button>
            </el-upload>
            <div class="inline-hint">已导入 {{ musicLibrary.length }} 首；渲染时每条成片随机抽一首。</div>
          </el-form-item>
          <el-form-item label="配乐音量">
            <el-slider v-model="renderForm.musicVolume" :min="0" :max="0.6" :step="0.01" show-input size="small" />
          </el-form-item>
          <el-form-item label="原声音量">
            <el-slider v-model="renderForm.originalAudioVolume" :min="0" :max="1" :step="0.01" show-input size="small" />
          </el-form-item>
          <el-form-item label="转场">
            <el-select v-model="renderForm.transitionStyle" class="full-width">
              <el-option label="不加转场" value="none" />
              <el-option label="轻微淡入淡出" value="fade" />
              <el-option label="轻推切换" value="slide" />
            </el-select>
          </el-form-item>
          <el-form-item label="文案处理">
            <el-switch v-model="renderForm.smartRewriteEnabled" active-text="智能改句" />
          </el-form-item>
          <el-form-item label="音色模式">
            <el-select v-model="renderForm.voiceMode" class="full-width">
              <el-option label="保留原声" value="original" />
              <el-option label="TTS 预览占位" value="tts_preview" />
              <el-option label="音色克隆 Sidecar" value="voice_clone_sidecar" />
            </el-select>
          </el-form-item>
          <el-form-item label="智能粗剪">
            <el-button plain :loading="isPreviewingSmartCut" :disabled="!uploadedVideos.length" @click="handlePreviewSmartCut">
              预览粗剪片段
            </el-button>
            <el-switch v-model="renderForm.useSmartCutSegments" :disabled="!smartCutPreview" active-text="用于渲染" />
          </el-form-item>
        </div>
        <el-alert
          v-if="smartCutPreview"
          type="success"
          show-icon
          :closable="false"
          class="smart-cut-alert"
          :title="smartCutPreviewTitle"
        />
        <div v-if="smartCutPreview?.warnings?.length" class="smart-cut-warnings">
          <el-tag v-for="warning in smartCutPreview.warnings" :key="warning" type="warning" effect="plain">{{ warning }}</el-tag>
        </div>
      </el-card>

      <el-alert
        type="info"
        show-icon
        :closable="false"
        :title="renderStatusTitle"
      />

      <el-table :data="renderPlanPreview" empty-text="请先上传视频" class="preview-table">
        <el-table-column prop="index" label="序号" width="72" />
        <el-table-column prop="videoName" label="源视频" min-width="260" />
        <el-table-column prop="variantId" label="绑定剧本" width="120" />
        <el-table-column prop="title" label="绑定文案" min-width="280" />
        <el-table-column prop="tags" label="绑定关键词" min-width="220" />
        <el-table-column prop="zone" label="目标区域" width="160" />
      </el-table>

      <div v-if="renderedVideos.length" class="rendered-video-grid">
        <el-card v-for="(item, index) in renderedVideos" :key="item.output_path" shadow="never" class="rendered-video-card">
          <video
            v-if="item.preview_url"
            class="rendered-video-player"
            controls
            preload="metadata"
            :src="videoPreviewUrl(item)"
          />
          <el-alert
            v-else
            type="warning"
            show-icon
            :closable="false"
            title="该视频暂未返回可预览地址，请重新渲染到默认输出目录后预览。"
          />
          <div class="rendered-video-meta">
            <strong>成片 {{ index + 1 }}：{{ item.file_name || outputFileName(item.output_path) }}</strong>
            <span>{{ formatFileSize(item.file_size) }}</span>
            <span class="rendered-video-state">{{ voiceStatusText(item) }}</span>
            <span class="rendered-video-state">{{ item.preview_url ? "可在线预览" : "等待预览地址" }}</span>
          </div>
          <el-alert v-if="item.warnings?.length" type="warning" show-icon :closable="false" :title="item.warnings.join('；')" />
          <div class="rendered-video-actions">
            <el-button size="small" @click="copyVideoFileName(item)">复制文件名</el-button>
            <el-button v-if="item.preview_url" size="small" type="primary" @click="openVideoPreview(item)">打开预览</el-button>
          </div>
        </el-card>
      </div>

      <div class="wizard-footer">
        <el-button @click="currentStep = 1">上一步</el-button>
        <el-button type="primary" :loading="isRenderingVideo" :disabled="!canRenderVideo" @click="handleRenderVideos">
          开始渲染视频
        </el-button>
        <el-button type="success" :disabled="!canProceedStepFour" @click="handleStepThreeNext">
          下一步：封装发布任务
        </el-button>
      </div>
    </el-card>

    <el-card v-show="currentStep === 3" shadow="hover" class="workflow-card">
      <template #header>
        <div class="card-header">
          <div>
            <h3>步骤 4：任务装填发布</h3>
            <p>这里已经是独立任务视角，每一条任务都会带自己的正文、关键词、字幕和时间线。</p>
          </div>
        </div>
      </template>

      <el-alert
        type="success"
        show-icon
        :closable="false"
        title="任务入池后会按账号负责区域派发，每条任务各自保留绑定的导演剧本和字幕脚本。"
      />

      <div class="render-meta">
        <el-tag round>{{ selectedZoneLabel || "未选择区域" }}</el-tag>
        <el-tag type="success" round>导演剧本 {{ scriptVariants.length }} 套</el-tag>
          <el-tag type="warning" round>渲染素材 {{ renderedVideos.length }} 条</el-tag>
          <el-tag type="info" round>待提交任务 {{ taskPreviewRowsV2.length }} 条</el-tag>
          <el-tag type="primary" round>可投放 POI {{ selectedZoneAssets.length }} 个</el-tag>
          <el-tag type="success" round>{{ matrixDistributionSummary }}</el-tag>
        </div>

      <el-alert
        type="info"
        show-icon
        :closable="false"
        :title="zoneAssignmentNotice"
        class="detail-alert"
      />

      <div v-if="selectedZoneAssets.length" class="candidate-preview">
        <div class="candidate-header">
          <strong>铜山区候选地址预览</strong>
          <span>调度发布时会从当前区县资产池中随机抽取一个具体地标挂载到任务。</span>
        </div>
        <div class="candidate-list">
          <el-tag
            v-for="asset in zoneCandidatePreview"
            :key="asset.poi_id"
            type="warning"
            round
          >
            {{ asset.name }}
          </el-tag>
        </div>
      </div>

      <div class="delivery-panel">
        <div class="delivery-panel__header">
          <div>
            <h4>投放策略</h4>
            <p>{{ deliveryStrategyHint }}</p>
          </div>
          <el-tag type="primary" round>{{ selectedDeliveryPlatformSummary }}</el-tag>
        </div>

        <el-radio-group v-model="deliveryStrategy" class="delivery-strategy-group">
          <el-radio-button label="single_platform">单平台批次</el-radio-button>
          <el-radio-button label="dual_platform_copy">双平台复制批次</el-radio-button>
          <el-radio-button label="account_directed">账号级定向投放</el-radio-button>
        </el-radio-group>

        <div v-if="deliveryStrategy !== 'account_directed'" class="delivery-panel__section">
          <div class="delivery-panel__label">目标平台</div>
          <el-checkbox-group v-model="selectedDeliveryPlatforms" class="delivery-checkbox-group">
            <el-checkbox
              v-for="option in deliveryPlatformOptions"
              :key="option.value"
              :label="option.value"
            >
              {{ option.label }}
            </el-checkbox>
          </el-checkbox-group>
          <div class="inline-hint">{{ selectedDeliveryPlatformSummary }}</div>
        </div>

        <div v-else class="delivery-panel__section">
          <div class="delivery-panel__label">定向发布账号</div>
          <el-select
            v-model="selectedDeliveryAccountIds"
            multiple
            collapse-tags
            collapse-tags-tooltip
            filterable
            clearable
            placeholder="请选择最终负责发布的账号"
            class="delivery-account-select"
          >
            <el-option
              v-for="account in publishableAccountOptions"
              :key="account.id"
              :label="`${accountDisplayName(account)} / ${platformLabel(account.platform)}`"
              :value="account.id"
            />
          </el-select>
          <div class="inline-hint">{{ selectedDeliveryAccountSummary }}</div>
        </div>

        <div class="delivery-panel__section">
          <div class="delivery-panel__label">视频号发布确认</div>
          <el-switch
            v-model="autoClickChannelsPublish"
            active-text="尝试自动发布"
            inactive-text="人工确认发布"
          />
          <div class="inline-hint">仅视频号任务生效；遇到登录、验证码、风控或发布结果无法验证时会转人工确认。</div>
        </div>

        <div class="delivery-panel__section">
          <div class="delivery-panel__label">发布日期</div>
          <el-date-picker
            v-model="scheduledAt"
            type="datetime"
            value-format="YYYY-MM-DDTHH:mm:ss"
            format="YYYY-MM-DD HH:mm"
            placeholder="不选择则立即进入待发布"
            class="delivery-date-picker"
          />
          <div class="inline-hint">定时发布只控制任务最早进入调度的时间，仍会受账号限流、POI锁定和平台状态影响。</div>
        </div>
      </div>

      <el-table :data="taskPreviewRowsV2" empty-text="请先完成剧本生成和视频渲染" class="preview-table">
        <el-table-column prop="index" label="序号" width="72" />
        <el-table-column prop="variantId" label="剧本" width="120" />
        <el-table-column prop="platformLabel" label="投放平台" min-width="140" />
        <el-table-column prop="accountLabel" label="绑定账号 / 人设" min-width="180" />
        <el-table-column prop="copyLabel" label="绑定文案" min-width="140" />
        <el-table-column prop="poiLabel" label="POI分配" min-width="220" />
        <el-table-column prop="title" label="标题 / 文案" min-width="260" />
        <el-table-column prop="tags" label="关键词 / 话题" min-width="240" />
        <el-table-column prop="subtitle" label="字幕脚本" min-width="240" />
        <el-table-column prop="zone" label="目标区域" width="160" />
        <el-table-column prop="assignmentStrategy" label="预计地址分配策略" min-width="260" />
      </el-table>

      <div class="wizard-footer">
        <el-button @click="currentStep = 2">上一步</el-button>
        <el-button type="primary" size="large" :loading="isQueueingTasks" :disabled="!canQueueTasks" @click="handleStepFourFinish">
          完成并提交全局池
        </el-button>
      </div>
    </el-card>

    <el-dialog v-model="assistantVisible" title="AI 拓词助手" width="760px">
      <div class="dialog-input">
        <el-input
          v-model="assistantKeyword"
          size="large"
          placeholder="输入行业词，例如：紫砂茶器、婚礼策划、宠物服务"
          @keyup.enter="fetchAssistantSuggestions"
        />
        <el-button type="primary" :loading="assistantLoading" @click="fetchAssistantSuggestions">开始拓词</el-button>
      </div>
      <div v-if="assistantSections.length" class="assistant-grid">
        <el-card v-for="section in assistantSections" :key="section.key" shadow="never">
          <h4>{{ section.label }}</h4>
          <div class="tag-wrap">
            <el-tag v-for="item in section.items" :key="item" round>{{ item }}</el-tag>
          </div>
        </el-card>
      </div>
      <el-empty v-else description="还没有生成拓词结果" />
      <template #footer>
        <div class="wizard-footer">
          <el-button @click="assistantVisible = false">取消</el-button>
          <el-button type="primary" :disabled="assistantSections.length === 0" @click="applyAssistantSuggestions">填充到五维语料</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { UploadFilled } from "@element-plus/icons-vue";
import type { UploadFile } from "element-plus";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onActivated, onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { apiFetch, getJson, postJson, withApiBase } from "../utils/api";
import { getRuntimePolicy, updateRuntimeLocalOverrides } from "../utils/runtimePolicy";

defineOptions({ name: "FissionWorkstation" });

type MatrixKey = "scene" | "subject" | "suffix" | "advantage" | "call_to_action";
type DirectorAction = "add_text_card" | "add_subtitle" | "add_cta" | "highlight_product" | "add_price_hint" | "add_location_badge";

interface UploadedVideo {
  id: string;
  originalName: string;
  storedPath: string;
}

interface MusicLibraryItem {
  id: string;
  originalName: string;
  storedPath: string;
}

interface PersonaConfig {
  role_identity: string;
  speaking_tone: string;
  visual_style: string;
  catchphrase: string;
  industry_type?: string;
  target_audience?: string;
  store_features?: string;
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
  persona_config: PersonaConfig | null;
}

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
  is_active: boolean;
}

interface ZoneOption {
  city: string;
  zone_tag: string;
  count: number;
  deployable_count?: number;
}

interface ZonePoiAsset {
  poi_id: string;
  name: string;
  address?: string | null;
  location?: string | null;
  city: string;
  zone_tag: string;
  deployable?: boolean;
}

interface ZoneAssetResponse {
  zone_options: ZoneOption[];
  poi_list: ZonePoiAsset[];
  raw_count?: number;
  deployable_count?: number;
  min_spacing_meters?: number;
}

interface AssistantResponse {
  keyword: string;
  scene: string[];
  subject: string[];
  suffix: string[];
  advantage: string[];
  call_to_action: string[];
}

interface DirectorTimelineItem {
  start_sec: number;
  end_sec: number;
  action: DirectorAction;
  content: string;
}

interface DirectorScriptVariant {
  variant_id: string;
  account_id?: number | null;
  post_text: string;
  seo_tags: string[];
  subtitle_text: string;
  timeline_script: DirectorTimelineItem[];
  seo_decision_keywords?: string[];
  seo_action_entry?: string;
  seo_quality_score?: number;
}

interface DirectorScriptBatchResponse {
  keyword: string;
  city: string;
  zone_tag: string;
  script_variants: DirectorScriptVariant[];
}

interface RenderedVideoItem {
  input_path: string;
  output_path: string;
  obfuscated_video_md5?: string | null;
  script_variant_id?: string | null;
  file_name?: string | null;
  file_size?: number | null;
  preview_url?: string | null;
  voice_mode?: string;
  voice_audio_path?: string | null;
  voice_applied?: boolean;
  warnings?: string[];
}

interface SmartCutPreviewResponse {
  input_path: string;
  duration_seconds?: number | null;
  estimated_output_seconds?: number | null;
  segments: Array<{ start_sec: number; end_sec: number; keep: boolean; reason: string }>;
  aspect_recommendation: string;
  subtitle_recommendation: string;
  voice_mode: string;
  music_candidates: string[];
  warnings: string[];
}

type DeliveryStrategy = "single_platform" | "dual_platform_copy" | "account_directed";
type PublishPlatformKey = "douyin" | "wechat_channels_web" | "xiaohongshu";
type TaskSubmissionDraft = {
  item: RenderedVideoItem;
  variant: DirectorScriptVariant | undefined;
  targetPlatform: PublishPlatformKey | null;
  accountId: number | null;
};

interface BatchTaskPreviewResponse {
  ready: boolean;
  planned_count: number;
  account_count: number;
  copy_count: number;
  video_count: number;
  available_poi_count: number;
  missing: string[];
  warnings: string[];
}

const router = useRouter();
const currentStep = ref(0);
const deliveryPlatformOptions: Array<{ value: PublishPlatformKey; label: string }> = [
  { value: "douyin", label: "抖音内容组" },
  { value: "wechat_channels_web", label: "视频号内容组" },
  { value: "xiaohongshu", label: "小红书内容组" },
];
const COPIES_PER_ACCOUNT = 2;

const matrixColumns = [
  {
    key: "scene",
    label: "1. 路人场景词",
    placeholder: "例如：刚拿到新房、路过门店、准备比价、第一次买壶",
    help: "对应爆款公式 0-2 秒：让路人马上觉得“这说的是我”。",
  },
  {
    key: "subject",
    label: "2. 用户问题词",
    placeholder: "例如：同城门店怎么选、预算怎么判断、泥料怎么看",
    help: "对应 2-6 秒：把用户正在纠结的问题说出来。",
  },
  {
    key: "suffix",
    label: "3. 爆点尾词",
    placeholder: "例如：别急着买、先看这3点、价格差在这里",
    help: "对应开头收口：把标题和第一句做成能停留的钩子。",
  },
  {
    key: "advantage",
    label: "4. 可信证据词",
    placeholder: "例如：实体店可看样、真实案例、报价透明、售后承接",
    help: "对应 6-22 秒：讲判断标准和证据，不写空泛广告词。",
  },
  {
    key: "call_to_action",
    label: "5. 低门槛转化词",
    placeholder: "例如：评论区留词发清单、私信小区名、到店看样",
    help: "对应 22-30 秒：引导评论、私信、到店，不能硬喊成交。",
  },
] as const;

const actionLabelMap: Record<DirectorAction, string> = {
  add_text_card: "片头字卡",
  add_subtitle: "常规字幕",
  add_cta: "尾部转化",
  highlight_product: "主体高亮",
  add_price_hint: "价格提示",
  add_location_badge: "位置徽标",
};

const strategyForm = reactive({
  keyword: "",
  city: "",
  scriptCount: 6,
  videoDurationHint: 12,
});

const matrixForm = reactive<Record<MatrixKey, string>>({
  scene: "",
  subject: "",
  suffix: "",
  advantage: "",
  call_to_action: "",
});

const renderForm = reactive({
  rendererMode: "ffmpeg",
  variantPerVideo: 2,
  autoEditEnabled: true,
  editStyle: "keep_original",
  trimHeadMaxSeconds: 0.6,
  trimTailMaxSeconds: 0.6,
  burnSubtitles: true,
  targetDurationSeconds: 18,
  mirrorEnabled: false,
  randomScaleEnabled: true,
  subtitleStyle: "clean",
  musicPoolText: "",
  musicSelectionMode: "random",
  musicVolume: 0.18,
  originalAudioVolume: 1,
  transitionStyle: "none",
  smartRewriteEnabled: false,
  voiceMode: "original",
  useSmartCutSegments: false,
});

const assistantVisible = ref(false);
const assistantKeyword = ref("");
const assistantLoading = ref(false);
const assistantMatrix = ref<AssistantResponse | null>(null);
const zoneOptions = ref<ZoneOption[]>([]);
const selectedZoneAssets = ref<ZonePoiAsset[]>([]);
const accountOptions = ref<AccountOption[]>([]);
const trainingProfiles = ref<SeoTrainingProfile[]>([]);
const selectedTrainingProfileId = ref<number | null>(null);
const selectedZoneKey = ref("");
const selectedAccountIds = ref<number[]>([]);
const deliveryStrategy = ref<DeliveryStrategy>("single_platform");
const selectedDeliveryPlatforms = ref<PublishPlatformKey[]>(["douyin"]);
const selectedDeliveryAccountIds = ref<number[]>([]);
const autoClickChannelsPublish = ref(false);
const scheduledAt = ref("");
const uploadedVideos = ref<UploadedVideo[]>([]);
const uploadingVideoCount = ref(0);
const musicLibrary = ref<MusicLibraryItem[]>([]);
const uploadingMusicCount = ref(0);
const directorScriptBatch = ref<DirectorScriptBatchResponse | null>(null);
const selectedVariantId = ref("");
const renderedVideos = ref<RenderedVideoItem[]>([]);
const smartCutPreview = ref<SmartCutPreviewResponse | null>(null);
const isGeneratingScript = ref(false);
const isRenderingVideo = ref(false);
const isPreviewingSmartCut = ref(false);
const isQueueingTasks = ref(false);
const isApplyingRuntimePolicy = ref(false);

async function applyRuntimePolicy(): Promise<void> {
  const policy = await getRuntimePolicy();
  isApplyingRuntimePolicy.value = true;
  try {
    renderForm.subtitleStyle = policy.video_policy.subtitle_style || renderForm.subtitleStyle;
    renderForm.musicSelectionMode = policy.video_policy.music_selection_mode || renderForm.musicSelectionMode;
    renderForm.musicVolume = policy.video_policy.music_volume;
    renderForm.originalAudioVolume = policy.video_policy.original_audio_volume;
    renderForm.voiceMode = policy.video_policy.voice_mode || renderForm.voiceMode;
    autoClickChannelsPublish.value = policy.feature_flags.wechat_channels_auto_submit_enabled;
  } finally {
    window.setTimeout(() => {
      isApplyingRuntimePolicy.value = false;
    }, 0);
  }
}

function persistVideoRuntimeOverrides(): void {
  if (isApplyingRuntimePolicy.value) {
    return;
  }
  updateRuntimeLocalOverrides({
    video_policy: {
      subtitle_style: renderForm.subtitleStyle,
      music_selection_mode: renderForm.musicSelectionMode,
      music_volume: renderForm.musicVolume,
      original_audio_volume: renderForm.originalAudioVolume,
      voice_mode: renderForm.voiceMode,
    },
  });
}

const selectedZoneLabel = computed(() => {
  const selected = parseZoneKey(selectedZoneKey.value);
  return selected ? `${selected.city} / ${selected.zone_tag}` : "";
});

const filteredAccountOptions = computed(() => {
  const selected = parseZoneKey(selectedZoneKey.value);
  if (!selected) {
    return accountOptions.value;
  }
  const sameZone: AccountOption[] = [];
  const otherZone: AccountOption[] = [];
  accountOptions.value.forEach((account) => {
    if (account.target_city === selected.city && account.area_keyword === selected.zone_tag) {
      sameZone.push(account);
    } else {
      otherZone.push(account);
    }
  });
  return [...sameZone, ...otherZone];
});

const publishableAccountOptions = computed(() =>
  filteredAccountOptions.value.filter(
    (account) =>
      account.auth_status === "connected" &&
      ["douyin", "wechat_channels_web", "wechat_channels", "xiaohongshu"].includes(account.platform),
  ),
);

const selectedAccountSummary = computed(() => {
  if (!filteredAccountOptions.value.length) {
    return "当前没有可用账号，请先到账号管理添加并连接抖音、视频号或小红书账号。";
  }
  if (!selectedAccountIds.value.length) {
    return "未选择账号，当前会按通用策略多条裂变文案。";
  }
  return `已选择 ${selectedAccountIds.value.length} 个账号，导演剧本会按账号人设逐个生成。`;
});

const selectedTrainingProfile = computed(
  () => trainingProfiles.value.find((profile) => profile.id === selectedTrainingProfileId.value) || null,
);
const selectedTrainingProfileHint = computed(() => {
  const profile = selectedTrainingProfile.value;
  if (!profile) {
    return "未选择训练库时，只按当前五维语料和账号人设生成；不会自动引用老板资料。";
  }
  const services = profile.core_services?.slice(0, 3).join("、") || "未填服务";
  const pains = profile.pain_points?.slice(0, 2).join("、") || "未填痛点";
  return `已绑定 ${profile.brand_name || profile.name}：${profile.city || "本地"} / ${services} / 痛点 ${pains}`;
});

const scriptVariants = computed(() => directorScriptBatch.value?.script_variants ?? []);
const scriptVariantMap = computed(() => new Map(scriptVariants.value.map((item) => [item.variant_id, item])));
const selectedScriptVariant = computed(() => scriptVariantMap.value.get(selectedVariantId.value) ?? scriptVariants.value[0] ?? null);
const selectedScriptAccountLabel = computed(() =>
  selectedScriptVariant.value?.account_id ? accountLabelById(selectedScriptVariant.value.account_id) : "通用内容变体",
);
const totalVariantTarget = computed(() => uploadedVideos.value.length * renderForm.variantPerVideo);
const hasMatrixContent = computed(() => Object.values(buildMatrixPayload()).some((items) => items.length > 0));
const canGenerateScript = computed(() =>
  Boolean(strategyForm.keyword.trim() && selectedZoneKey.value && (hasMatrixContent.value || selectedTrainingProfile.value)),
);
const canRenderVideo = computed(() => Boolean(scriptVariants.value.length && uploadedVideos.value.length && uploadingVideoCount.value === 0));
const canProceedStepFour = computed(() => Boolean(renderedVideos.value.length));
const canQueueTasks = computed(() => {
  if (!renderedVideos.value.length || !selectedZoneKey.value) {
    return false;
  }
  if (deliveryStrategy.value === "account_directed") {
    return (
      selectedDeliveryAccountIds.value.length > 0 &&
      selectedDeliveryAccountIds.value.every((accountId) => {
        const account = accountOptions.value.find((item) => item.id === accountId);
        return normalizePublishPlatform(account?.platform || "") !== null;
      })
    );
  }
  if (deliveryStrategy.value === "dual_platform_copy") {
    return selectedDeliveryPlatforms.value.length === 2;
  }
  return selectedDeliveryPlatforms.value.length === 1 && selectedDeliveryPlatforms.value.every(Boolean);
});
const deliveryStrategyHint = computed(() => {
  if (deliveryStrategy.value === "single_platform") {
    return "同一批成片只进入一个平台内容组，适合当前最稳的商业投放。";
  }
  if (deliveryStrategy.value === "dual_platform_copy") {
    return "同一份成片复制到两个平台内容组，适合先打通小红书和视频号，或复制到抖音加视频号。";
  }
  return "每条任务按你选定的发布账号定向入池，不再走混合账号池。";
});
const selectedDeliveryPlatformSummary = computed(() => {
  if (deliveryStrategy.value === "account_directed") {
    return "账号级定向时，平台由所选账号自动决定。";
  }
  if (!selectedDeliveryPlatforms.value.length) {
    return "请至少选择一个实际投放平台。";
  }
  return `当前投放到 ${selectedDeliveryPlatforms.value.map((platform) => platformLabel(platform)).join(" + ")}。`;
});
const selectedDeliveryAccountSummary = computed(() => {
  if (deliveryStrategy.value !== "account_directed") {
    return "非定向模式下，系统会按目标平台和区域自动分配可发布账号。";
  }
  if (!selectedDeliveryAccountIds.value.length) {
    return "请至少选择一个最终负责发布的账号。";
  }
  const total = selectedDeliveryAccountIds.value.length * COPIES_PER_ACCOUNT;
  return `当前会生成 ${total} 条发布任务：每个账号绑定 ${COPIES_PER_ACCOUNT} 篇文案，POI 从今日池中逐条锁定。`;
});
const matrixDistributionSummary = computed(() => {
  const accountCount = deliveryStrategy.value === "account_directed" ? selectedDeliveryAccountIds.value.length : 0;
  if (!accountCount) {
    return "非定向模式：由调度器按可用账号派发";
  }
  return `${accountCount} 个账号 × 每号 ${COPIES_PER_ACCOUNT} 篇文案，POI同轮不重复`;
});

const timelineRows = computed(() =>
  (selectedScriptVariant.value?.timeline_script ?? []).map((item) => ({
    timeRange: `${item.start_sec}-${item.end_sec} 秒`,
    actionLabel: actionLabelMap[item.action],
    content: item.content,
  })),
);

const renderPlanFormulaText = computed(
  () => `${uploadedVideos.value.length} 个源视频 × 每视频 ${renderForm.variantPerVideo} 条 = ${totalVariantTarget.value} 条成片计划`,
);

const renderAssignments = computed(() => buildRenderAssignments(uploadedVideos.value, scriptVariants.value, renderForm.variantPerVideo));
const taskSubmissionDrafts = computed(() => buildTaskSubmissionDrafts());

const renderPlanPreview = computed(() =>
  renderAssignments.value.map((item, index) => ({
    index: index + 1,
    videoName: item.video.originalName,
    variantId: item.variant.variant_id,
    title: item.variant.post_text.slice(0, 36),
    tags: buildTagText(item.variant.seo_tags),
    zone: selectedZoneLabel.value || "-",
  })),
);

const smartCutPreviewTitle = computed(() => {
  if (!smartCutPreview.value) {
    return "";
  }
  const duration = smartCutPreview.value.duration_seconds ? `${smartCutPreview.value.duration_seconds.toFixed(1)} 秒` : "未知时长";
  const output = smartCutPreview.value.estimated_output_seconds ? `${smartCutPreview.value.estimated_output_seconds.toFixed(1)} 秒` : "待确认";
  return `粗剪预览：源视频 ${duration}，预计保留 ${output}，片段 ${smartCutPreview.value.segments.length} 段`;
});

const taskPreviewRows = computed(() =>
  renderedVideos.value.map((item, index) => {
    const variant = scriptVariantMap.value.get(item.script_variant_id || "") ?? scriptVariants.value[0];
    return {
      index: index + 1,
      variantId: variant?.variant_id ?? "-",
      accountLabel: variant?.account_id ? accountLabelById(variant.account_id) : "通用内容变体",
      title: variant?.post_text ?? "-",
      tags: buildTagText(variant?.seo_tags ?? []),
      subtitle: variant?.subtitle_text ?? "-",
      zone: selectedZoneLabel.value || "-",
      assignmentStrategy: selectedZoneAssets.value.length
        ? `${selectedZoneLabel.value || "-"} 1公里可投放池抽取（${selectedZoneAssets.value.length} 个）`
        : `${selectedZoneLabel.value || "-"} 暂无地标候选，发布时会跳过位置挂载`,
    };
  }),
);

const zoneCandidatePreview = computed(() => selectedZoneAssets.value.slice(0, 8));

const taskPreviewRowsV2 = computed(() =>
  taskSubmissionDrafts.value.map((draft, index) => {
    const account = draft.accountId ? accountOptions.value.find((item) => item.id === draft.accountId) : null;
    const poi = selectedZoneAssets.value[index % selectedZoneAssets.value.length];
    return {
      index: index + 1,
      variantId: draft.variant?.variant_id ?? "-",
      platformLabel: draft.targetPlatform ? platformLabel(draft.targetPlatform) : "平台未识别",
      accountLabel: account
        ? `${accountDisplayName(account)} / ${platformLabel(account.platform)}`
        : draft.variant?.account_id
          ? accountLabelById(draft.variant.account_id)
          : "通用内容变体",
      copyLabel: draft.variant?.variant_id ? `文案 ${draft.variant.variant_id}` : `文案 ${index + 1}`,
      poiLabel: poi ? `${poi.name}（本轮锁定一次）` : "暂无可用POI，发布时不挂载",
      title: draft.variant?.post_text ?? "-",
      tags: buildTagText(draft.variant?.seo_tags ?? []),
      subtitle: draft.variant?.subtitle_text ?? "-",
      zone: selectedZoneLabel.value || "-",
      assignmentStrategy: selectedZoneAssets.value.length
        ? `${selectedZoneLabel.value || "-"} 1公里可投放池抽取（${selectedZoneAssets.value.length} 个）`
        : `${selectedZoneLabel.value || "-"} 暂无地标候选，发布时会跳过位置挂载`,
    };
  }),
);

const zoneAssignmentNotice = computed(() => {
  if (!selectedZoneLabel.value) {
    return "请先选择已扫描的区县或商圈，任务入池后才会按区县资产池分配具体地址。";
  }
  if (!selectedZoneAssets.value.length) {
    return `${selectedZoneLabel.value} 当前还没有满足1公里间隔的可投放 POI，发布时会跳过位置挂载。`;
  }
  return `${selectedZoneLabel.value} 当前共有 ${selectedZoneAssets.value.length} 个可投放 POI，系统已按同区县至少1公里间隔筛选。任务入池后只会从这些 POI 中分配地址。`;
});

const renderModeNotice = computed(() =>
  renderForm.rendererMode === "hyperframes"
    ? "高级渲染（去重增强）：会优先尝试高级 worker；worker 不可用时自动回退普通渲染，不影响任务继续。"
    : editStyleNotice.value,
);

const editStyleNotice = computed(() => {
  if (renderForm.editStyle === "portrait_fit") {
    return "剪辑样式：9:16 黑边适配。横版素材会完整保留画面，但上下/左右可能出现黑边。";
  }
  if (renderForm.editStyle === "portrait_crop") {
    return "剪辑样式：9:16 裁剪填满。画面铺满竖屏，但边缘可能被裁掉。";
  }
  return "剪辑样式：保留原比例。适合先看真实成片效果，不会把原视频缩成竖屏画布。";
});

const renderStatusTitle = computed(() => {
  if (isRenderingVideo.value) {
    return "FFmpeg 正在逐条渲染视频，请先等待完成，再进入下一步封装发布。";
  }
  if (uploadingVideoCount.value > 0) {
    return `还有 ${uploadingVideoCount.value} 个视频正在上传入库，请等待全部完成后再开始渲染。`;
  }
  if (!uploadedVideos.value.length) {
    return "先上传源视频，系统会为每个视频按轮询方式绑定导演剧本。";
  }
  if (!renderedVideos.value.length) {
    return `当前已准备 ${renderAssignments.value.length} 条渲染计划，请先点击“开始渲染视频”。`;
  }
  return `渲染已完成 ${renderedVideos.value.length} 条，可继续进入“任务装填发布”查看关键词、字幕和区域任务。`;
});

const renderRequestTimeoutMs = computed(() => {
  const baseMs = 180000;
  const perPlanMs = 45000;
  return Math.max(baseMs, renderAssignments.value.length * perPlanMs);
});

const assistantSections = computed(() =>
  assistantMatrix.value
    ? matrixColumns.map((column) => ({
        key: column.key,
        label: column.label,
        items: assistantMatrix.value?.[column.key] ?? [],
      }))
    : [],
);

function splitLines(value: string): string[] {
  return value
    .split(/\r?\n/g)
    .map((item) => item.trim())
    .filter(Boolean);
}

function buildEditSettingsPayload(): Record<string, unknown> {
  const smartCutSegments = renderForm.useSmartCutSegments && smartCutPreview.value ? smartCutPreview.value.segments.filter((segment) => segment.keep) : [];
  const musicPaths = musicLibrary.value.length ? musicLibrary.value.map((item) => item.storedPath) : splitLines(renderForm.musicPoolText);
  return {
    renderer_mode: renderForm.rendererMode,
    edit_style: renderForm.editStyle,
    duration_seconds: renderForm.targetDurationSeconds,
    mirror_enabled: renderForm.mirrorEnabled,
    random_scale_enabled: renderForm.randomScaleEnabled,
    subtitle_style: renderForm.subtitleStyle,
    music_pool: musicLibrary.value.length ? musicLibrary.value.map((item) => item.originalName) : splitLines(renderForm.musicPoolText),
    music_paths: musicPaths,
    music_selection_mode: renderForm.musicSelectionMode,
    music_volume: renderForm.musicVolume,
    original_audio_volume: renderForm.originalAudioVolume,
    transition_style: renderForm.transitionStyle,
    smart_rewrite_enabled: renderForm.smartRewriteEnabled,
    voice_mode: renderForm.voiceMode,
    smart_cut_segments: smartCutSegments,
    auto_click_publish: autoClickChannelsPublish.value,
  };
}

function buildMatrixPayload(): Record<MatrixKey, string[]> {
  return {
    scene: splitLines(matrixForm.scene),
    subject: splitLines(matrixForm.subject),
    suffix: splitLines(matrixForm.suffix),
    advantage: splitLines(matrixForm.advantage),
    call_to_action: splitLines(matrixForm.call_to_action),
  };
}

function zoneKey(option: ZoneOption): string {
  return `${option.city}||${option.zone_tag}`;
}

function zoneOptionLabel(option: ZoneOption): string {
  const deployableCount = option.deployable_count ?? option.count;
  return `${option.city} / ${option.zone_tag}（可投放 ${deployableCount} / 原始 ${option.count}）`;
}

function parseZoneKey(value: string): { city: string; zone_tag: string } | null {
  const [city, zone_tag] = value.split("||");
  return city && zone_tag ? { city, zone_tag } : null;
}

function buildTagText(tags: string[]): string {
  return tags.map((tag) => `#${String(tag).replace(/^#/, "")}`).join(" ");
}

function outputFileName(path: string): string {
  return String(path || "").split(/[\\/]/).pop() || "rendered-video.mp4";
}

function formatFileSize(value?: number | null): string {
  if (!value || value <= 0) {
    return "文件大小未知";
  }
  if (value < 1024 * 1024) {
    return `${(value / 1024).toFixed(1)} KB`;
  }
  return `${(value / 1024 / 1024).toFixed(2)} MB`;
}

function videoPreviewUrl(item: RenderedVideoItem): string {
  return item.preview_url ? withApiBase(item.preview_url) : "";
}

function voiceStatusText(item: RenderedVideoItem): string {
  if (!item.voice_mode || item.voice_mode === "original") {
    return "音色：原声";
  }
  if (item.voice_applied) {
    return item.voice_mode === "tts_preview" ? "音色：TTS已混入" : "音色：克隆已混入";
  }
  return item.voice_mode === "tts_preview" ? "音色：TTS未应用" : "音色：克隆未应用";
}

async function copyVideoFileName(item: RenderedVideoItem): Promise<void> {
  const fileName = item.file_name || outputFileName(item.output_path);
  try {
    await navigator.clipboard.writeText(fileName);
    ElMessage.success("视频文件名已复制");
  } catch {
    ElMessage.warning("复制失败，请手动复制文件名");
  }
}

function openVideoPreview(item: RenderedVideoItem): void {
  if (!item.preview_url) {
    ElMessage.warning("该视频暂无可访问预览地址");
    return;
  }
  window.open(videoPreviewUrl(item), "_blank", "noopener,noreferrer");
}

function normalizePersonaConfig(value?: PersonaConfig | null): PersonaConfig {
  return {
    role_identity: value?.role_identity || "",
    speaking_tone: value?.speaking_tone || "",
    visual_style: value?.visual_style || "default",
    catchphrase: value?.catchphrase || "",
    industry_type: value?.industry_type || "",
    target_audience: value?.target_audience || "",
    store_features: value?.store_features || "",
  };
}

function accountDisplayName(account: AccountOption): string {
  return account.display_name || account.login_name || account.account_uid;
}

function platformLabel(platform: string): string {
  if (platform === "douyin") return "抖音内容组";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "视频号内容组";
  if (platform === "xiaohongshu") return "小红书内容组";
  return platform;
}

function accountPersonaLabel(account: AccountOption): string {
  const persona = normalizePersonaConfig(account.persona_config);
  return [persona.role_identity, persona.industry_type, persona.speaking_tone].filter(Boolean).join(" / ") || "未配置人设";
}

function trainingProfileLabel(profile: SeoTrainingProfile): string {
  return `${profile.is_active ? "默认 / " : ""}${profile.name} · ${profile.city || "本地"} · ${profile.brand_name || "未填门店"}`;
}

function accountLabelById(accountId: number): string {
  const account = accountOptions.value.find((item) => item.id === accountId);
  return account ? accountDisplayName(account) : `账号 ${accountId}`;
}

function syncSelectedAccountIds(force = false): void {
  const availableIds = filteredAccountOptions.value.map((account) => account.id);
  if (!availableIds.length) {
    selectedAccountIds.value = [];
    return;
  }
  const nextSelected = selectedAccountIds.value.filter((accountId) => availableIds.includes(accountId));
  if (nextSelected.length && !force) {
    selectedAccountIds.value = nextSelected;
    return;
  }
  selectedAccountIds.value = [...availableIds];
}

function syncSelectedDeliveryAccounts(force = false): void {
  const availableIds = publishableAccountOptions.value.map((account) => account.id);
  if (!availableIds.length) {
    selectedDeliveryAccountIds.value = [];
    return;
  }
  const nextSelected = selectedDeliveryAccountIds.value.filter((accountId) => availableIds.includes(accountId));
  if (nextSelected.length && !force) {
    selectedDeliveryAccountIds.value = nextSelected;
    return;
  }
  if (deliveryStrategy.value === "account_directed") {
    selectedDeliveryAccountIds.value = [...availableIds];
  }
}

function normalizePublishPlatform(platform: string): PublishPlatformKey | null {
  if (platform === "douyin") return "douyin";
  if (platform === "wechat_channels_web" || platform === "wechat_channels") return "wechat_channels_web";
  if (platform === "xiaohongshu") return "xiaohongshu";
  return null;
}

function openAssistantDialog(): void {
  assistantVisible.value = true;
  if (!assistantKeyword.value.trim()) {
    assistantKeyword.value = strategyForm.keyword.trim();
  }
}

function normalizeDirectorScriptBatch(payload: unknown, fallback: { keyword: string; city: string; zoneTag: string }): DirectorScriptBatchResponse {
  const raw = (payload && typeof payload === "object" ? payload : {}) as Record<string, unknown>;
  const rawVariants = Array.isArray(raw.script_variants)
    ? raw.script_variants
    : raw.post_text
      ? [
          {
            variant_id: "variant_01",
            account_id: raw.account_id ?? null,
            post_text: raw.post_text,
            seo_tags: Array.isArray(raw.seo_tags) ? raw.seo_tags : [],
            subtitle_text: raw.subtitle_text ?? "",
            timeline_script: Array.isArray(raw.timeline_script) ? raw.timeline_script : [],
          },
        ]
      : [];

  const script_variants = rawVariants
    .map((item, index) => {
      const variant = (item && typeof item === "object" ? item : {}) as Record<string, unknown>;
      const timeline_script = Array.isArray(variant.timeline_script)
        ? variant.timeline_script
            .map((segment) => {
              const node = (segment && typeof segment === "object" ? segment : {}) as Record<string, unknown>;
              return {
                start_sec: Number(node.start_sec ?? 0),
                end_sec: Number(node.end_sec ?? 0),
                action: String(node.action ?? "add_subtitle") as DirectorAction,
                content: String(node.content ?? "").trim(),
              };
            })
            .filter((segment) => segment.content)
        : [];

      return {
        variant_id: String(variant.variant_id || `variant_${String(index + 1).padStart(2, "0")}`),
        account_id: variant.account_id == null ? null : Number(variant.account_id),
        post_text: String(variant.post_text ?? "").trim(),
        seo_tags: Array.isArray(variant.seo_tags)
          ? variant.seo_tags.map((tag) => String(tag).replace(/^#/, "").trim()).filter(Boolean)
          : [],
        subtitle_text: String(variant.subtitle_text ?? "").trim(),
        timeline_script,
        seo_decision_keywords: Array.isArray(variant.geo_decision_keywords_hit)
          ? variant.geo_decision_keywords_hit.map((item) => String(item).trim()).filter(Boolean)
          : [],
        seo_action_entry: String(variant.geo_action_entry_used ?? "").trim(),
        seo_quality_score: Number(variant.geo_completeness_score ?? 0),
      };
    })
    .filter((variant) => variant.post_text && variant.seo_tags.length > 0 && variant.timeline_script.length > 0);

  if (!script_variants.length) {
    throw new Error("AI 返回的导演剧本数据不完整，请重新生成导演剧本");
  }

  return {
    keyword: String(raw.keyword || fallback.keyword).trim(),
    city: String(raw.city || fallback.city).trim(),
    zone_tag: String(raw.zone_tag || fallback.zoneTag).trim(),
    script_variants,
  };
}

function buildRenderAssignments(videos: UploadedVideo[], variants: DirectorScriptVariant[], variantPerVideo: number) {
  if (!videos.length || !variants.length) {
    return [];
  }
  const slots = videos.flatMap((video) =>
    Array.from({ length: variantPerVideo }, (_, index) => ({
      video,
      slotIndex: index,
    })),
  );
  return slots.map((slot, index) => ({
    video: slot.video,
    slotIndex: slot.slotIndex,
    variant: variants[index % variants.length],
  }));
}

function handleVariantSelect(row?: DirectorScriptVariant | null): void {
  selectedVariantId.value = row?.variant_id || scriptVariants.value[0]?.variant_id || "";
}

function clearWorkflow(): void {
  strategyForm.keyword = "";
  strategyForm.city = "";
  strategyForm.scriptCount = 6;
  strategyForm.videoDurationHint = 12;
  matrixForm.scene = "";
  matrixForm.subject = "";
  matrixForm.suffix = "";
  matrixForm.advantage = "";
  matrixForm.call_to_action = "";
  uploadedVideos.value = [];
  directorScriptBatch.value = null;
  selectedVariantId.value = "";
  renderedVideos.value = [];
  assistantMatrix.value = null;
  assistantKeyword.value = "";
  selectedTrainingProfileId.value = trainingProfiles.value.find((profile) => profile.is_active)?.id ?? null;
  selectedZoneKey.value = "";
  selectedAccountIds.value = [];
  deliveryStrategy.value = "single_platform";
  selectedDeliveryPlatforms.value = ["douyin"];
  selectedDeliveryAccountIds.value = [];
  autoClickChannelsPublish.value = false;
  scheduledAt.value = "";
  selectedZoneAssets.value = [];
  musicLibrary.value = [];
  uploadingMusicCount.value = 0;
  renderForm.musicPoolText = "";
  renderForm.musicSelectionMode = "random";
  void applyRuntimePolicy();
  currentStep.value = 0;
}

async function loadZoneOptions(): Promise<void> {
  try {
    const payload = await getJson<ZoneAssetResponse>("/api/v1/business/poi/assets");
    zoneOptions.value = payload.zone_options || [];
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载区县资产失败");
  }
}

async function loadAccountOptions(): Promise<void> {
  try {
    const payload = await getJson<AccountOption[]>("/api/v1/social-accounts");
    accountOptions.value = payload || [];
    syncSelectedAccountIds();
    syncSelectedDeliveryAccounts();
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载账号列表失败");
  }
}

async function loadTrainingProfiles(): Promise<void> {
  try {
    const payload = await getJson<SeoTrainingProfile[]>("/api/v1/seo-training/profiles");
    trainingProfiles.value = payload || [];
    if (!selectedTrainingProfileId.value) {
      selectedTrainingProfileId.value = trainingProfiles.value.find((profile) => profile.is_active)?.id ?? null;
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载SEO角色训练库失败");
  }
}

async function handleZoneChange(value: string | undefined): Promise<void> {
  selectedZoneAssets.value = [];
  const selected = value ? parseZoneKey(value) : null;
  if (!selected) {
    selectedAccountIds.value = [];
    selectedDeliveryAccountIds.value = [];
    return;
  }
  strategyForm.city = selected.city;
  syncSelectedAccountIds(true);
  syncSelectedDeliveryAccounts(true);
  try {
    const params = new URLSearchParams({ city: selected.city, zone_tag: selected.zone_tag });
    const payload = await getJson<ZoneAssetResponse>(`/api/v1/business/poi/assets?${params.toString()}`);
    selectedZoneAssets.value = (payload.poi_list || []).filter((item) => item.deployable !== false);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "加载区县地标失败");
  }
}

async function handleVideoSelected(file: UploadFile): Promise<void> {
  if (!file.raw) {
    return;
  }
  uploadingVideoCount.value += 1;
  try {
    const response = await apiFetch("/api/v1/video/upload-local", {
      method: "POST",
      headers: {
        "Content-Type": file.raw.type || "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name),
      },
      body: file.raw,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      if (response.status === 404 && (!payload.detail || payload.detail === "Not Found")) {
        throw new Error("系统视频上传接口暂不可用，请点击修复或重新启动软件。");
      }
      throw new Error(payload.detail || "源视频上传失败");
    }
    uploadedVideos.value.push({
      id: crypto.randomUUID(),
      originalName: payload.original_filename || file.name,
      storedPath: payload.stored_path,
    });
    renderedVideos.value = [];
    ElMessage.success(`素材 ${payload.original_filename || file.name} 已入库`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "源视频上传失败");
  } finally {
    uploadingVideoCount.value = Math.max(0, uploadingVideoCount.value - 1);
  }
}

async function handleMusicSelected(file: UploadFile): Promise<void> {
  if (!file.raw) {
    return;
  }
  uploadingMusicCount.value += 1;
  try {
    const response = await apiFetch("/api/v1/video/music/upload-local", {
      method: "POST",
      headers: {
        "Content-Type": file.raw.type || "application/octet-stream",
        "X-File-Name": encodeURIComponent(file.name),
      },
      body: file.raw,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.detail || "本地音乐导入失败");
    }
    musicLibrary.value.push({
      id: crypto.randomUUID(),
      originalName: payload.original_filename || file.name,
      storedPath: payload.stored_path,
    });
    renderForm.musicPoolText = musicLibrary.value.map((item) => item.storedPath).join("\n");
    ElMessage.success(`音乐 ${payload.original_filename || file.name} 已导入音乐库`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "本地音乐导入失败");
  } finally {
    uploadingMusicCount.value = Math.max(0, uploadingMusicCount.value - 1);
  }
}

async function fetchAssistantSuggestions(): Promise<void> {
  const keyword = assistantKeyword.value.trim() || strategyForm.keyword.trim();
  if (!keyword) {
    ElMessage.warning("请先输入行业关键词");
    return;
  }
  assistantLoading.value = true;
  try {
    assistantMatrix.value = await postJson<AssistantResponse>(
      "/api/v1/fission/assist",
      {
        keyword,
        training_profile_id: selectedTrainingProfileId.value || null,
      },
      45000,
    );
    ElMessage.success("AI 拓词结果已生成");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "AI 拓词失败");
  } finally {
    assistantLoading.value = false;
  }
}

function applyAssistantSuggestions(): void {
  if (!assistantMatrix.value) {
    return;
  }
  matrixForm.scene = assistantMatrix.value.scene.join("\n");
  matrixForm.subject = assistantMatrix.value.subject.join("\n");
  matrixForm.suffix = assistantMatrix.value.suffix.join("\n");
  matrixForm.advantage = assistantMatrix.value.advantage.join("\n");
  matrixForm.call_to_action = assistantMatrix.value.call_to_action.join("\n");
  if (!strategyForm.keyword.trim()) {
    strategyForm.keyword = assistantMatrix.value.keyword;
  }
  assistantVisible.value = false;
}

async function handleGenerateDirectorScript(): Promise<void> {
  const selected = parseZoneKey(selectedZoneKey.value);
  if (!selected || !canGenerateScript.value) {
    ElMessage.warning("请先补齐行业词、区县和五维语料");
    return;
  }
  isGeneratingScript.value = true;
  try {
    const payload = await postJson<DirectorScriptBatchResponse>(
      "/api/v1/fission/director-script",
      {
        keyword: strategyForm.keyword.trim(),
        city: selected.city,
        zone_tag: selected.zone_tag,
        account_ids: selectedAccountIds.value,
        video_duration_hint: strategyForm.videoDurationHint,
        script_count: strategyForm.scriptCount,
        training_profile_id: selectedTrainingProfileId.value || null,
        ...buildMatrixPayload(),
      },
      60000,
    );
    directorScriptBatch.value = normalizeDirectorScriptBatch(payload, {
      keyword: strategyForm.keyword.trim(),
      city: selected.city,
      zoneTag: selected.zone_tag,
    });
    selectedVariantId.value = directorScriptBatch.value.script_variants[0]?.variant_id || "";
    renderedVideos.value = [];
    ElMessage.success(`已生成 ${directorScriptBatch.value.script_variants.length} 套导演剧本`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "导演剧本生成失败");
  } finally {
    isGeneratingScript.value = false;
  }
}

async function handleRenderVideos(): Promise<void> {
  if (!canRenderVideo.value) {
    ElMessage.warning("请先生成导演剧本并上传视频");
    return;
  }
  isRenderingVideo.value = true;
  try {
    const editSettings = buildEditSettingsPayload();
    const payload = await postJson<{ items: RenderedVideoItem[] }>(
      "/api/v1/video/obfuscate",
      {
        renderer_mode: renderForm.rendererMode,
        render_plans: renderAssignments.value.map((item) => ({
          input_path: item.video.storedPath,
          script_variant_id: item.variant.variant_id,
          subtitle_text: renderForm.burnSubtitles ? item.variant.subtitle_text : null,
          voice_text: item.variant.subtitle_text,
          intro_text: item.variant.timeline_script.find((segment) => segment.action === "add_text_card")?.content || null,
          timeline_script: item.variant.timeline_script,
          smart_cut_segments: editSettings.smart_cut_segments,
        })),
        total_variants: totalVariantTarget.value,
        burn_subtitles: renderForm.burnSubtitles,
        auto_edit_enabled: renderForm.autoEditEnabled,
        edit_style: renderForm.editStyle,
        normalize_portrait: renderForm.editStyle !== "keep_original",
        trim_head_max_seconds: renderForm.trimHeadMaxSeconds,
        trim_tail_max_seconds: renderForm.trimTailMaxSeconds,
        target_duration_seconds: renderForm.targetDurationSeconds,
        mirror_enabled: renderForm.mirrorEnabled,
        random_scale_enabled: renderForm.randomScaleEnabled,
        subtitle_style: renderForm.subtitleStyle,
        music_pool: editSettings.music_pool,
        music_paths: editSettings.music_paths,
        music_selection_mode: editSettings.music_selection_mode,
        music_volume: renderForm.musicVolume,
        original_audio_volume: renderForm.originalAudioVolume,
        transition_style: renderForm.transitionStyle,
        smart_rewrite_enabled: renderForm.smartRewriteEnabled,
        voice_mode: renderForm.voiceMode,
        smart_cut_segments: editSettings.smart_cut_segments,
      },
      renderRequestTimeoutMs.value,
    );
    renderedVideos.value = payload.items || [];
    ElMessage.success(`已渲染 ${renderedVideos.value.length} 条可发布素材`);
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "视频渲染失败");
  } finally {
    isRenderingVideo.value = false;
  }
}

async function handlePreviewSmartCut(): Promise<void> {
  if (!uploadedVideos.value.length) {
    ElMessage.warning("请先上传一个源视频");
    return;
  }
  isPreviewingSmartCut.value = true;
  try {
    smartCutPreview.value = await postJson<SmartCutPreviewResponse>("/api/v1/video/smart-cut/preview", {
      input_path: uploadedVideos.value[0].storedPath,
      target_aspect: renderForm.editStyle,
      subtitle_style: renderForm.subtitleStyle,
      voice_mode: renderForm.voiceMode,
      music_paths: musicLibrary.value.length ? musicLibrary.value.map((item) => item.storedPath) : splitLines(renderForm.musicPoolText),
    });
    renderForm.useSmartCutSegments = smartCutPreview.value.segments.length > 0;
    ElMessage.success("粗剪预览已生成");
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "粗剪预览失败");
  } finally {
    isPreviewingSmartCut.value = false;
  }
}

async function handleQueueTasks(): Promise<void> {
  const selected = parseZoneKey(selectedZoneKey.value);
  if (!selected || !renderedVideos.value.length) {
    ElMessage.warning("请先完成导演剧本和视频渲染");
    return;
  }
  isQueueingTasks.value = true;
  try {
    const taskDrafts = buildTaskSubmissionDrafts();
    const editSettings = buildEditSettingsPayload();
    const batchPayload = {
      account_id: null,
      content_quality_mode: "seo",
      seo_training_profile_id: selectedTrainingProfileId.value || null,
      city: selected.city,
      zone_tag: selected.zone_tag,
      target_account_ids: deliveryStrategy.value === "account_directed" ? selectedDeliveryAccountIds.value : [],
      edit_settings: editSettings,
      scheduled_at: scheduledAt.value || null,
      task_items: taskDrafts.map((draft) => buildTaskItemPayload(draft, selected.city, selected.zone_tag, editSettings)),
    };
    const preview = await postJson<BatchTaskPreviewResponse>("/api/v1/tasks/preview_batch", batchPayload);
    if (!preview.ready) {
      ElMessage.error(`任务还不能装填：${preview.missing.join("；") || "请检查账号、文案、视频和 POI"}`);
      return;
    }
    if (preview.warnings.length) {
      await ElMessageBox.confirm(
        `本次将生成 ${preview.planned_count} 条任务。\n\n${preview.warnings.join("\n")}\n\n确认继续装填吗？`,
        "发布任务预检提醒",
        {
          confirmButtonText: "继续装填",
          cancelButtonText: "返回检查",
          type: "warning",
        },
      );
    }
    const payload = await postJson<{ created_count: number }>("/api/v1/tasks/create_batch", batchPayload);
    clearWorkflow();
    ElMessage.success(`已封装 ${payload.created_count} 条任务并同步到全局池`);
    await router.replace({ name: "dispatch", query: { queuedAt: String(Date.now()) } });
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : "任务装填失败");
  } finally {
    isQueueingTasks.value = false;
  }
}

function buildTaskItemPayload(
  draft: TaskSubmissionDraft,
  city: string,
  zoneTag: string,
  editSettings: Record<string, unknown>,
): Record<string, unknown> {
  const account = draft.accountId ? accountOptions.value.find((item) => item.id === draft.accountId) : null;
  return {
    account_id: draft.accountId,
    target_platform: draft.targetPlatform,
    original_video_path: draft.item.input_path,
    obfuscated_video_path: draft.item.output_path,
    obfuscated_video_md5: draft.item.obfuscated_video_md5 || null,
    fission_text: draft.variant?.post_text || "",
    local_tags: buildTagText(draft.variant?.seo_tags || []),
    script_variant_id: draft.variant?.variant_id || null,
    subtitle_text: draft.variant?.subtitle_text || null,
    account_display_name: account ? accountDisplayName(account) : null,
    persona_snapshot: account ? normalizePersonaConfig(account.persona_config) : {},
    copy_id: draft.variant?.variant_id || null,
    edit_settings: editSettings,
    scheduled_at: scheduledAt.value || null,
    timeline_script_payload: draft.variant?.timeline_script || [],
    city,
    zone_tag: zoneTag,
  };
}

async function handleStepOneNext(): Promise<void> {
  await handleGenerateDirectorScript();
  if (scriptVariants.value.length) {
    currentStep.value = 1;
  }
}

function handleStepTwoNext(): void {
  if (!scriptVariants.value.length) {
    ElMessage.warning("请先生成导演剧本");
    return;
  }
  currentStep.value = 2;
}

function handleStepThreeNext(): void {
  if (!renderedVideos.value.length) {
    ElMessage.warning("请先完成视频渲染");
    return;
  }
  currentStep.value = 3;
}

async function handleStepFourFinish(): Promise<void> {
  await handleQueueTasks();
}

function buildTaskSubmissionDrafts(): Array<{
  item: RenderedVideoItem;
  variant: DirectorScriptVariant | undefined;
  targetPlatform: PublishPlatformKey | null;
  accountId: number | null;
}> {
  const baseDrafts = renderedVideos.value.map((item) => ({
    item,
    variant: scriptVariantMap.value.get(item.script_variant_id || "") ?? scriptVariants.value[0],
  }));
  if (!baseDrafts.length) {
    return [];
  }

  if (deliveryStrategy.value === "account_directed") {
    return selectedDeliveryAccountIds.value.flatMap((accountId, accountIndex) => {
      const account = accountOptions.value.find((item) => item.id === accountId);
      return Array.from({ length: COPIES_PER_ACCOUNT }, (_, copyIndex) => {
        const draftIndex = (accountIndex * COPIES_PER_ACCOUNT + copyIndex) % baseDrafts.length;
        const draft = baseDrafts[draftIndex];
        return {
          ...draft,
          targetPlatform: normalizePublishPlatform(account?.platform || ""),
          accountId,
        };
      });
    });
  }

  return baseDrafts.flatMap((draft) =>
    selectedDeliveryPlatforms.value.map((platform) => ({
      ...draft,
      targetPlatform: platform,
      accountId: null,
    })),
  );
}

// Keep strategy-specific selections valid so the preview and submission payload stay aligned.
watch(deliveryStrategy, (strategy) => {
  if (strategy === "single_platform") {
    selectedDeliveryPlatforms.value = [selectedDeliveryPlatforms.value[0] || "douyin"];
    selectedDeliveryAccountIds.value = [];
    return;
  }
  if (strategy === "dual_platform_copy") {
    selectedDeliveryPlatforms.value = ["wechat_channels_web", "xiaohongshu"];
    selectedDeliveryAccountIds.value = [];
    return;
  }
  syncSelectedDeliveryAccounts(true);
});

watch(
  publishableAccountOptions,
  () => {
    syncSelectedDeliveryAccounts();
  },
  { deep: false },
);

watch(
  () => [
    renderForm.subtitleStyle,
    renderForm.musicSelectionMode,
    renderForm.musicVolume,
    renderForm.originalAudioVolume,
    renderForm.voiceMode,
  ],
  () => {
    persistVideoRuntimeOverrides();
  },
);

onMounted(() => {
  void applyRuntimePolicy();
  void loadZoneOptions();
  void loadAccountOptions();
  void loadTrainingProfiles();
});

onActivated(() => {
  void loadZoneOptions();
  void loadAccountOptions();
  void loadTrainingProfiles();
});
</script>

<style scoped>
.fission-workstation-page{height:calc(100vh - 80px);overflow-y:auto;padding-right:4px;display:flex;flex-direction:column;gap:16px}
.workflow-shell,.workflow-card{border-radius:20px;border-color:#e5e7eb}
.workflow-shell :deep(.el-card__body){padding:20px 24px}.workflow-card :deep(.el-card__body){padding:24px}
.compact-steps{padding:20px 0;--el-step-icon-size:30px}
.card-header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}
.card-header h3{margin:0;font-size:18px;font-weight:600;color:#111827}.card-header p{margin:6px 0 0;color:#6b7280;font-size:13px;line-height:1.7}
.formula-panel{margin:0 0 18px;padding:14px 16px;border:1px solid #e5e7eb;border-radius:8px;background:#f8fafc;display:flex;flex-direction:column;gap:12px}
.formula-panel__main{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:13px;color:#374151}
.formula-panel__main strong{font-size:14px;color:#111827}.formula-panel__main span{color:#4b5563}
.formula-panel__grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}
.formula-panel__grid div{min-height:58px;padding:9px 10px;border:1px solid #e5e7eb;border-radius:6px;background:#fff;display:flex;flex-direction:column;gap:4px}
.formula-panel__grid b{font-size:12px;color:#111827}.formula-panel__grid span{font-size:12px;line-height:1.5;color:#6b7280}
.strategy-form :deep(.el-form-item){margin-bottom:18px}.full-width-number{width:100%}
.step-grid,.assistant-grid{display:grid;gap:16px}.assistant-grid{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}
.inner-panel{border-color:#eef2f7;background:#f9fafb}.variant-toolbar,.render-meta,.tag-wrap,.dialog-input,.wizard-footer,.seo-score-panel{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.render-dropzone :deep(.el-upload),.render-dropzone :deep(.el-upload-dragger){width:100%}
.render-dropzone :deep(.el-upload-dragger){border:1px dashed #dcdfe6;border-radius:18px;background:#f7f8fa;padding:32px 18px}
.upload-icon{font-size:36px;color:#409eff;margin-bottom:12px}.upload-title{margin:0;font-size:16px;font-weight:600;color:#111827}.upload-desc{margin:8px 0 0;color:#6b7280;font-size:13px;line-height:1.7}
.field-block{display:flex;flex-direction:column;gap:8px}.field-block label,.assistant-grid h4{font-size:14px;font-weight:600;color:#111827}.field-block :deep(.el-textarea__inner){white-space:pre-wrap}
.hint-text,.inline-hint{font-size:12px;color:#6b7280;line-height:1.6}.timeline-table,.preview-table{margin-top:16px}.render-meta,.seo-score-panel{margin:16px 0}.wizard-footer{justify-content:flex-end;margin-top:24px}
.render-config-toolbar{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.renderer-select{width:220px}.edit-style-select{width:180px}.render-mode-alert{margin-bottom:16px}
.rendered-video-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px;margin-top:18px}
.rendered-video-card{border-color:#e5e7eb;background:#fbfdff}
.rendered-video-player{width:100%;max-height:260px;border-radius:14px;background:#0f172a;display:block}
.rendered-video-meta{display:flex;flex-direction:column;gap:6px;margin-top:12px;font-size:13px;color:#4b5563}
.rendered-video-state{font-size:12px;color:#2563eb}
.rendered-video-actions{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}
.delivery-panel{margin-top:16px;padding:18px 20px;border:1px solid #e5e7eb;border-radius:18px;background:#f8fafc;display:flex;flex-direction:column;gap:16px}
.delivery-panel__header{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}
.delivery-panel__header h4{margin:0;font-size:15px;font-weight:600;color:#111827}
.delivery-panel__header p{margin:6px 0 0;font-size:12px;line-height:1.7;color:#6b7280;max-width:720px}
.delivery-panel__section{display:flex;flex-direction:column;gap:10px}
.delivery-panel__label{font-size:13px;font-weight:600;color:#111827}
.delivery-strategy-group{display:flex;flex-wrap:wrap;gap:8px}
.delivery-checkbox-group{display:flex;flex-wrap:wrap;gap:16px}
.delivery-account-select{width:100%}
.delivery-date-picker,.full-width{width:100%}
.clip-settings-panel{margin:16px 0;border-color:#e5e7eb;background:#fbfdff}
.clip-settings-header{display:flex;justify-content:space-between;align-items:flex-start;gap:14px;flex-wrap:wrap}
.clip-settings-header h4{margin:0;font-size:15px;font-weight:600;color:#111827}
.clip-settings-header p{margin:6px 0 0;font-size:12px;line-height:1.7;color:#6b7280;max-width:820px}
.clip-settings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}
.clip-settings-grid :deep(.el-form-item){margin-bottom:0}
.clip-switch-row{display:flex;align-items:center;gap:18px;min-height:32px;flex-wrap:wrap}
.smart-cut-alert{margin-top:16px}
.smart-cut-warnings{display:flex;gap:8px;flex-wrap:wrap;margin-top:10px}
</style>
