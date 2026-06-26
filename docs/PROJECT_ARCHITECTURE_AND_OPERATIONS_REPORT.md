# 梦未同城获客系统：完整架构与运维交付报告

> 本报告基于 2026-05-11 本轮源码扫描生成，面向运维、项目经理和后续接手工程师。结论只覆盖当前仓库中已验证的代码状态。

## 1. 系统定位

梦未同城获客系统是一个本地优先的桌面 SaaS 工作台，核心目标是让实体商家通过矩阵账号完成同城内容生产、视频裂变、POI 挂载、平台发布、账号养护、线索监控和 GEO 策略投喂。

当前运行形态是：

- 后端：FastAPI sidecar，本机 `127.0.0.1:8000`。
- 前端：Vue 3 + Element Plus 工作台。
- 桌面壳：Tauri 2，负责启动后端、设备指纹、桌面通知、退出时清理 sidecar。
- 自动化：Playwright 持久化浏览器 profile，每个矩阵账号一个隔离环境。
- 数据：SQLite 主库 + license 级租户库。
- AI：OpenAI-compatible LLM 接口，默认 DeepSeek 风格配置。

## 2. 总体架构图

```text
Tauri 桌面壳
  ├─ get_device_id() 读取设备指纹
  ├─ ensure_backend_started() 启动 FastAPI sidecar
  └─ sync_service_state() 同步调度/监控状态

Vue 前端工作台
  ├─ 登录与激活码校验
  ├─ 同城获客中心：裂变、商机监控
  ├─ GEO 策略库：账号级 GEO 档案与模拟
  ├─ 矩阵资产管理：账号、授权、养号
  └─ 系统调度配置：POI、任务队列、运行健康

FastAPI 后端
  ├─ API routes：账号、任务、视频、AI、GEO、线索、授权、系统状态
  ├─ RuntimeController：调度器与线索监控生命周期
  ├─ Scheduler：任务领取、账号匹配、POI 注入、发布执行
  ├─ ManualActionHub：视频号人工确认挂起/唤醒/真实核验
  ├─ WarmupEngine：多账号养号与实时动作日志
  ├─ Publisher：抖音、视频号网页版、小红书 Playwright 发布器
  ├─ LLMService：拓词、文案、导演脚本、人设脚本、GEO 模拟
  ├─ POIService：高德/代理 POI 抓取、降维清洗、区域部署
  └─ VideoEngine：FFmpeg/HyperFrames 视频混淆与批量变体

SQLite 数据层
  ├─ Master DB：license、管理后台、首次数据
  └─ Tenant DB：按 license_id 隔离业务数据
```

## 3. 技术栈

后端依赖来自 [backend/requirements.txt](../backend/requirements.txt)：

- `fastapi==0.136.0`：HTTP API 与 WebSocket。
- `SQLAlchemy==2.0.49`：ORM 与 SQLite 访问。
- `pydantic==2.13.3`：请求/响应 Schema。
- `playwright`：浏览器自动化、账号授权、发布、养号。
- `openai>=1,<2`：OpenAI-compatible LLM 客户端。
- `httpx==0.28.1`：POI 上游请求。
- `psutil`、`uvicorn[standard]`、`pytest`。

前端依赖来自 [frontend/package.json](../frontend/package.json)：

- `vue@3.5.32`
- `vue-router@5.0.4`
- `element-plus@2.13.7`
- `tailwindcss@4.2.3`
- `vite@8.0.9`
- `@tauri-apps/api@2.10.1`

桌面壳来自 [src-tauri](../src-tauri)，Tauri 2，窗口大小 `1280x800`，开发地址 `127.0.0.1:5187`，生产使用 `frontend/dist`。

## 4. 启动生命周期

入口：[backend/app/main.py](../backend/app/main.py)

1. `settings = get_settings()` 读取配置。
2. `lifespan()` 启动阶段调用 `init_db()`。
3. `service_runtime.configure(settings=settings)` 注入运行配置。
4. `service_runtime.apply_startup()` 执行冷启动逻辑。
5. FastAPI 挂载 `/api` 路由和 `/admin` 管理页。
6. 关闭阶段先 `log_distributor.shutdown()`，再 `service_runtime.shutdown()`。

运行时控制：[backend/app/runtime_control.py](../backend/app/runtime_control.py)

- `ServiceRuntimeController.apply_startup()`：启动时回收遗留人工确认任务，再按配置启动 scheduler/monitor。
- `_sweep_orphaned_manual_tasks()`：把重启前残留的 `waiting_manual_action` 任务改为 `failed`，失败原因写入 `Process terminated during manual action session`。
- `toggle_scheduler()` / `toggle_monitor()`：前端可启停后台调度与线索监控。
- `get_status()`：返回 scheduler、monitor、任务队列统计、最近失败任务。
- `_await_task_shutdown()`：服务关闭最多等待 5 秒，超时则取消任务。

桌面启动：[src-tauri/src/main.rs](../src-tauri/src/main.rs)

1. 前端调用 `ensure_backend_started`。
2. Rust 先访问 `/api/v1/health`。
3. 若后端未启动，则执行 `backend/.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`。
4. stdout/stderr 写入 `backend/tauri-backend.log`。
5. Tauri 退出时调用 `taskkill /PID /T /F` 清理后端子进程。

## 5. 配置与运行目录

配置文件：[backend/app/core/config.py](../backend/app/core/config.py)

- `.env` 读取顺序：项目根目录 `.env`，再读取 `backend/.env`。
- 主库默认：`backend/data/matrix_local_workbench.db`。
- Runtime 目录：`%LOCALAPPDATA%/matrix-local-workbench`。
- 视频输出：`%LOCALAPPDATA%/matrix-local-workbench/media/videos`。
- 浏览器 profile：`%LOCALAPPDATA%/matrix-local-workbench/browser_profiles`。
- 日志目录：`%LOCALAPPDATA%/matrix-local-workbench/logs`。
- FFmpeg 查找：`FFMPEG_BINARY`、项目 `bin`、系统 PATH。
- Node 查找：`NODE_BINARY` 或系统 PATH。
- LLM：`LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL_NAME`。
- 高德：`AMAP_API_KEY` 或 `AMAP_PROXY_KEY`。
- 调度：`SCHEDULER_AUTOSTART`、`SCHEDULER_POLL_INTERVAL_SECONDS`、`SCHEDULER_BATCH_SIZE`。
- 监控：`MONITOR_AUTOSTART`、`MONITOR_INTERVAL_SECONDS`。

## 6. 数据库与租户隔离

数据库会话：[backend/app/db/session.py](../backend/app/db/session.py)

- `MasterSessionLocal`：主库会话。
- `ensure_license_database(license_id)`：为 license 创建租户 DB。
- `get_session_factory_for_license()`：获取租户库 sessionmaker。
- `resolve_session(path, license_id)`：根据 path、请求头或本地 active license 决定主库/租户库。
- `get_db(request)`：FastAPI 依赖，优先读取 `X-License-Id`。
- 主库固定路径前缀：`/admin`、`/api/v1/auth/`、`/api/v1/licenses`。

授权上下文：[backend/app/services/license_context.py](../backend/app/services/license_context.py)

- `save_active_license_context()` 写入 `%LOCALAPPDATA%/matrix-local-workbench/active_license.json`。
- `get_active_license_id()` 为未显式带 `X-License-Id` 的请求兜底。
- `clear_active_license_context()` 退出登录时清理。

风险提示：当前前端通用 `apiFetch()` 没有自动注入 `X-License-Id`，运行依赖后端 active license 文件兜底。单机单客户可用，多客户并行或同机切换账号时有串上下文风险。

## 7. 核心数据模型

模型集中在 [backend/app/models.py](../backend/app/models.py)。

| 模型 | 表 | 用途 |
|---|---|---|
| `Merchant` | `merchants` | 商户主体、联系人、行业、状态 |
| `SocialAccount` | `social_accounts` | 平台账号、license、授权状态、人设、目标城市、POI 数据 |
| `LocalPOIAsset` | `local_poi_assets` | 本地地标资产池，按 city/zone_tag 管理 |
| `AccountPOILock` | `account_poi_locks` | 账号与 POI 锁定，避免频繁换点 |
| `LicenseCode` | `license_codes` | 激活码、客户、设备绑定、角色、状态 |
| `FissionTemplate` | `fission_templates` | 裂变模板与维度矩阵 |
| `GeoAdvancedStrategy` | `geo_advanced_strategies` | 账号级 GEO 策略：决策词、信任锚点、比较场、行动点 |
| `GeoSimulationUsage` | `geo_simulation_usage` | GEO 模拟每日次数限制 |
| `LocalTask` | `local_tasks` | 发布任务队列，绑定账号、平台、视频、文案、POI、状态 |
| `LocalLead` | `local_leads` | 商机线索、意向等级、跟进状态 |

任务状态：

- `pending`：待发布。
- `scheduled`：已排期。
- `publishing`：发布中。
- `waiting_manual_action`：等待人工确认。
- `published`：已发布。
- `failed`：发布失败。

授权状态主要使用：

- `pending`：待授权。
- `connected`：已连接。
- `warming_up`：养号中。
- `login_failed`：授权失败。
- `check_timeout`：探针超时但不一定掉线。

## 8. API 路由总览

路由聚合：[backend/app/api/router.py](../backend/app/api/router.py)

注意：当前存在兼容路径混用。部分 router 自带 `/v1`，部分由聚合器加 `/v1`，`tasks_router` 同时挂载 `/api/tasks` 与 `/api/v1/tasks`。运维和前端需要以源码实际路径为准。

| 模块 | 主要接口 | 核心函数 |
|---|---|---|
| 健康检查 | `GET /api/v1/health` | `health_check()` |
| 授权 | `POST /api/v1/auth/verify`、`POST /api/v1/auth/logout-local` | `verify_auth_license()`、`logout_local_license()` |
| 账号环境 | `/api/accounts/{id}/login_hijack`、`launch_environment`、`refresh_status` | `login_hijack_account()`、`launch_account_environment()`、`refresh_account_status()` |
| 养号 | `/api/v1/warmup/start`、`/api/accounts/warmup/status` | `start_warmup_plan()`、`get_account_warmup_status()` |
| 社交账号 CRUD | `/api/v1/social-accounts` | `list_social_accounts()`、`create_social_account()`、`patch_social_account()` |
| 任务批量创建 | `/api/tasks/create_batch`、`/api/v1/tasks/create_batch` | `create_task_batch()` |
| 人工确认恢复 | `/api/v1/tasks/{task_id}/resume` | `resume_waiting_manual_task()` |
| 本地任务 CRUD | `/api/v1/local-tasks` | `list_local_tasks()`、`patch_local_task()`、`remove_local_tasks()` |
| 视频处理 | `/api/video/obfuscate`、`/api/video/upload-local` | `obfuscate_video()`、`upload_local_video()` |
| AI 创意 | `/api/v1/ai/generate_stream` | `generate_stream()` |
| 裂变 | `/api/fission/*` | `generate_fission_copy()`、`generate_director_script()` |
| GEO | `/api/v1/geo/accounts/{id}`、`/api/v1/geo/simulate` | `get_geo_strategy()`、`upsert_geo_strategy()`、`simulate_geo_strategy()` |
| POI | `/api/v1/business/poi/fetch`、`/api/v1/business/city/deploy-plan` | `fetch_business_poi()`、`build_city_deploy_plan()` |
| 系统状态 | `/api/v1/system/status`、`dispatch-rules`、`platform-capabilities` | `get_runtime_status()`、`save_dispatch_rules()` |
| 实时日志 | `WS /api/v1/ws/logs/{client_id}` | `stream_action_logs()` |
| 线索 | `/api/v1/leads`、`/api/v1/local-leads` | `list_leads()`、`patch_local_lead()` |
| 激活码管理 | `/api/v1/licenses` | `create_license_code()`、`patch_license_code()`、`unbind_license_devices()` |

## 9. 后端核心服务与函数逻辑

### 9.1 平台能力

文件：[backend/app/platform_capabilities.py](../backend/app/platform_capabilities.py)

- `normalize_platform()`：把历史 `wechat_channels` 归一为 `wechat_channels_web`。
- `get_platform_capability()`：读取平台能力配置。
- `platform_supports()`：检查 publish、login_hijack、launch_environment、warmup、lead_monitoring。
- 当前源码能力：抖音支持发布/授权/环境/养号/线索；视频号网页版支持发布/授权/环境；小红书支持发布/授权/环境，不支持养号和线索。

风险提示：README 仍写“小红书未开放商用”，但源码能力已标记 `supports_publish=True`。项目经理对外口径必须统一，否则销售、运维和前端提示会冲突。

### 9.2 账号授权与独立环境

文件：[backend/app/api/v1/routes/accounts.py](../backend/app/api/v1/routes/accounts.py)

- `login_hijack_account()`：打开持久化浏览器，等待用户扫码/登录成功，成功后写 `connected`。
- `launch_account_environment()`：异步拉起账号独立环境，不阻塞 API。
- `_run_account_environment()`：打开目标平台页面，等待用户关闭页面，再清理 context。
- `_refresh_account_status_after_environment()`：用户关闭环境后触发真实 profile 探针，修正“前端显示掉线但真实浏览器在线”的两本账。
- `refresh_account_status()`：前端“强制刷新状态”入口。
- `_schedule_warmup_job()`：校验账号是否支持 warmup，后台启动养号。

### 9.3 账号状态探针

文件：[backend/app/services/account_status_checker.py](../backend/app/services/account_status_checker.py)

- `refresh_account_auth_status()`：用真实账号 profile 探测平台登录态。
- `probe_account_auth_state()`：委托 publisher 探针。
- `_build_probe_publisher()`：按平台构造探针发布器。
- 探针超时时若账号原本是 `connected`，应避免直接打成 `login_failed`，使用 `check_timeout` 或保持原状态。

### 9.4 发布调度器

文件：[backend/app/services/scheduler.py](../backend/app/services/scheduler.py)

主流程：

1. `start_loop()` 循环运行。
2. `activate_scheduled_tasks()` 把到时间的 `scheduled` 激活为 `pending`。
3. `fetch_pending_tasks()` 拉取待发布任务。
4. `_launch_task()` 创建异步任务。
5. `_run_dispatched_task()` 包裹执行并在结束时释放并发占用。
6. `execute_task()` 完成账号匹配、状态切换、POI 注入、publisher 发布。
7. 若 publisher 返回 `waiting_manual_action`，调用 `_mark_task_waiting_manual_sync()`；否则成功写 `published`，失败写 `failed`。

关键函数：

- `_mark_task_publishing_sync()`：抢占任务和账号，避免并发重复发布。
- `_choose_available_account()`：按平台、城市、区域、授权状态、每日上限、人工挂起状态选择账号。
- `_inject_lbs_poi_sync()`：从账号/区域 POI 候选中选择本次挂载地标。
- `_can_account_publish()`：检查账号是否可用、是否达到日发布上限、是否在活跃时间窗口。
- `_load_task_zone_candidates()`：读取目标区域 POI。
- `_choose_weighted_candidate()`：按权重抽取 POI。
- `_sleep_with_account_cooldown()` / `_sleep_with_jitter()`：降低连续动作风险。

### 9.5 人工确认状态机

文件：[backend/app/services/manual_action_hub.py](../backend/app/services/manual_action_hub.py)

- `register()`：发布器进入人工确认时注册 session，内部持有 `asyncio.Event`。
- `resume(task_id)`：前端点击“我已手动发表完成”后 set event。
- `_wait_and_finalize()`：等待 resume 或超时，随后执行 finalize 回调。
- `reset()`：冷启动或 shutdown 时清空 session。

边界：前端 resume 不代表发布成功；视频号发布器必须继续做真实 DOM/URL 成功核验，失败要落库 `failed`。

### 9.6 平台发布器

公共基类：

- [backend/app/publisher/base.py](../backend/app/publisher/base.py)：`BasePublisher`、`MockPublisher`。
- [backend/app/publisher/playwright_base.py](../backend/app/publisher/playwright_base.py)：持久化 profile 登录接管基础能力。
- [backend/app/publisher/browser_manager.py](../backend/app/publisher/browser_manager.py)：按账号隔离 browser context。

抖音：[backend/app/publisher/douyin.py](../backend/app/publisher/douyin.py)

- `ensure_login()`：校验创作者后台登录。
- `publish()` / `publish_video()`：上传视频、填标题/描述、挂位置、可选音乐、发布、等待完成。
- `_attach_location()`：读取位置候选，调用 POI 清洗后选母级地标。
- `_wait_for_publish_completion()`：等待发布完成。

视频号网页版：[backend/app/publisher/channels_web_publisher.py](../backend/app/publisher/channels_web_publisher.py)

- `publish()`：打开发布页、注入视频、填描述、挂 POI，然后进入人工确认。
- `_inject_video()`：`input[type='file']` 注入视频。
- `_inject_description()`：按占位文案填描述。
- `_inject_poi()`：搜索位置候选，使用 `clean_poi_list()` 降维。
- `_verify_manual_publish_success()`：resume 后等待 URL 改变或成功标识，拒绝假阳性。
- `_mark_task_published_after_manual()` / `_mark_task_failed_after_manual()`：人工确认后的最终落库。

小红书：[backend/app/publisher/xiaohongshu.py](../backend/app/publisher/xiaohongshu.py)

- `ensure_login()`：小红书创作者登录校验。
- `publish()`：上传、描述、位置、发布完成等待。
- `_inject_location()`：位置搜索与候选选择。
- `_wait_for_publish_completion()`：等待 URL/成功标识。

### 9.7 POI 与地标清洗

文件：

- [backend/app/services/poi_service.py](../backend/app/services/poi_service.py)
- [backend/app/utils/poi_filter.py](../backend/app/utils/poi_filter.py)

核心函数：

- `AmapPOIService.fetch_pois()`：按城市、区域关键词、半径抓取 POI。
- `build_city_deploy_plan()`：生成核心区、高净值区、游击区部署建议。
- `_resolve_anchor()`：搜索区域锚点。
- `_search_text_via_official()` / `_search_text_via_proxy()`：高德官方/代理文本搜索。
- `_search_around_pages()`：周边分页抓取。
- `clean_poi_list()`：过滤 `期/栋/幢/单元/室/号楼/门/停车场/地下` 等过细地标，并优先 `商圈/广场/步行街/中心/小区/街道`。

### 9.8 视频处理

文件：[backend/app/services/video_engine.py](../backend/app/services/video_engine.py)

- `VideoObfuscator.process_video()`：单视频混淆。
- `process_batch()`：批量变体。
- `build_command()`：生成 FFmpeg 命令。
- `_build_auto_edit_plan()`：自动裁剪、变速、缩放、字幕等计划。
- `_probe_video_meta()`：读取视频时长/尺寸/FPS。
- `_run_ffmpeg()`：执行 FFmpeg，失败清理部分输出。
- `_build_subtitle_filter()`、`_build_timeline_filters()`：字幕与导演脚本可视化。

HyperFrames：[backend/app/services/hyperframes_renderer.py](../backend/app/services/hyperframes_renderer.py)

- 使用 Node worker 生成模板化视频画面。
- 依赖 `renderers/hyperframes-worker` 和本机 Node。

### 9.9 LLM 与内容生成

文件：[backend/app/services/llm_service.py](../backend/app/services/llm_service.py)

- `stream_generate_copy()`：AI 拓词/文案流式输出。
- `generate_fission_matrix()`：裂变维度矩阵。
- `generate_subtitle_script()`：字幕脚本。
- `generate_director_script_batch()`：导演脚本批量变体。
- `generate_persona_director_script_batch()`：按账号人设生成脚本，使用 `industry_type`、`target_audience`、`store_features`。
- `simulate_geo_reply()`：GEO 检出率模拟。
- `_parse_*()`：解析模型返回 JSON，保证输出结构化。

### 9.10 养号与实时日志

文件：

- [backend/app/services/account_warmup.py](../backend/app/services/account_warmup.py)
- [backend/app/services/log_distributor.py](../backend/app/services/log_distributor.py)
- [backend/app/api/v1/routes/logs.py](../backend/app/api/v1/routes/logs.py)

养号流程：

1. 前端选择账号和参数。
2. `start_warmup_plan()` 启动后台任务。
3. `AccountWarmupEngine.run_batch()` 按 `max_concurrent` 并发。
4. `run_for_account()` 为每个账号创建独立 Playwright context。
5. `_apply_search_strategy()` 搜索本地关键词。
6. `_resolve_search_result_surface()` 判断视频流、验证码、空结果，避免搜索页异构卡死。
7. `_run_warmup_loop()` 执行观看、滑动、点赞、评论、关注。
8. `_guard_against_risk_control()` 检测验证码/操作频繁。
9. `my_click()`、`my_fill()`、`my_press()`、`my_wheel()` 自动上报动作日志。

日志分发：

- `LogDistributor.report_action()`：非阻塞入队。
- `_put_nowait_drop_oldest()`：队列满时丢弃最旧日志，避免拖死 Playwright。
- `_dispatch_loop()`：后台 worker 广播。
- `stream_action_logs()`：前端 WebSocket 订阅。

### 9.11 线索监控与 SCRM

文件：

- [backend/app/services/lead_monitor.py](../backend/app/services/lead_monitor.py)
- [backend/app/scraper/douyin.py](../backend/app/scraper/douyin.py)
- [backend/app/services/scrm_engine.py](../backend/app/services/scrm_engine.py)

逻辑：

- `LeadMonitor.start_loop()` 周期扫描可监控账号。
- 当前源码里抖音支持 lead_monitoring。
- `DouyinPlaywrightScraper` 抓取评论/互动线索。
- `IntentAnalyzer` 做意向等级识别。
- `LeadCatcher` 写入 `LocalLead`。

## 10. 核心业务流程

### 10.1 首次启动与激活

1. 用户打开 Tauri 客户端。
2. `frontend/src/desktop/runtime.ts` 调用 Tauri `ensure_backend_started`。
3. Rust 检查 `/api/v1/health`，必要时启动 FastAPI。
4. 前端路由守卫检查 `localStorage` 授权 session。
5. 用户输入 license。
6. `POST /api/v1/auth/verify` 调用 `verify_license_device()`。
7. 后端绑定设备指纹，创建/同步租户库，保存 active license context。
8. 前端保存授权 session，进入工作台。

### 10.2 账号接管

1. 前端账号管理创建 `SocialAccount`。
2. 调用 `/api/accounts/{id}/login_hijack`。
3. 后端按平台创建 publisher。
4. Playwright 打开持久化 profile 浏览器。
5. 用户扫码/登录。
6. 登录成功后写 `auth_status=connected`。
7. 后续调度、养号、发布都复用该 profile。

### 10.3 同城区域与 POI

1. 前端输入城市、区域关键词、部署半径。
2. 后端 `AmapPOIService` 通过高德官方或代理获取 POI。
3. 写入 `LocalPOIAsset`。
4. 调度器按任务 `target_city/target_zone_tag` 选 POI。
5. 发布器在平台位置框内搜索并挂载母级 POI。

### 10.4 人设、脚本、视频

1. 账号页维护 `persona_config`：身份、语气、视觉风格、行业、受众、门店特色。
2. 裂变工作台选择账号、平台、城市和区域。
3. LLM 生成裂变矩阵/字幕/导演脚本。
4. `VideoObfuscator` 或 HyperFrames 生成视频变体。
5. `create_task_batch()` 根据账号/平台/文本/视频组合生成 `LocalTask`。

### 10.5 发布调度

1. 调度器读取 `pending` 任务。
2. 检查账号平台是否支持 publish。
3. 检查账号授权、区域匹配、当日上限、活跃时间。
4. 注入 POI。
5. 标记 `publishing`。
6. 调用对应 publisher。
7. 抖音/小红书自动等待发布成功；视频号进入人工确认。
8. 成功写 `published/published_at`，失败写 `failed/failure_reason`。

### 10.6 视频号人工确认

1. 视频号 publisher 自动装填视频、描述、POI。
2. 任务状态写 `waiting_manual_action`。
3. 前端任务队列和 Tauri 通知提醒用户。
4. 用户在真实页面手动点击发表。
5. 前端点击“我已手动发表完成”。
6. `/api/v1/tasks/{task_id}/resume` 唤醒 `ManualActionHub`。
7. publisher 执行 URL/成功标识核验。
8. 核验成功才写 `published`；失败写 `failed`。

### 10.7 养号实时日志

1. 前端养号页建立 WebSocket。
2. 后端 `LogDistributor` 接收动作事件。
3. 每个 Playwright 封装动作上报账号、动作、状态、消息。
4. 前端只保留有限日志行，避免高频日志拖慢页面。

### 10.8 GEO 策略库

1. 前端 `/geo-strategy` 先选择账号。
2. 用户填写四大支柱：决策词、信任锚点、比较场、行动点。
3. `PUT /api/v1/geo/accounts/{account_id}` 保存 `GeoAdvancedStrategy`。
4. `POST /api/v1/geo/simulate` 用当前表单内容模拟平台 AI 回答。
5. 后端按账号每日限制 10 次模拟。

## 11. 前端模块

路由：[frontend/src/router/index.ts](../frontend/src/router/index.ts)

- `/login`：登录激活。
- `/fission`：SEO 与裂变工作台。
- `/geo-strategy`：GEO 优化引擎。
- `/accounts`：矩阵账号管理。
- `/warmup`：自动化养号引擎。
- `/creative`：AI 创意中心。
- `/dispatch`：发布调度中心。
- `/leads`：矩阵客服与商机监控。
- `/config`：同城区域与地标库。

菜单：[frontend/src/layout/MainLayout.vue](../frontend/src/layout/MainLayout.vue)

- 同城获客中心：裂变工作台、商机监控。
- GEO 策略库：GEO 优化引擎。
- 矩阵资产管理：账号管理、养号。
- 系统与调度配置：POI、任务队列。

关键页面：

- `AccountManagerView.vue`：账号 CRUD、扫码接管、独立环境、强制刷新状态、人设配置。
- `AccountWarmupView.vue`：养号计划、并发配置、实时日志。
- `FissionWorkstation.vue`：素材上传、账号/平台选择、AI 脚本、视频生成、任务创建。
- `TaskQueueView.vue`：任务状态、调度规则、人工确认恢复、失败队列。
- `StoreConfigView.vue`：城市区域与 POI 资产抓取。
- `LeadDashboardView.vue`：高价值线索与跟进。
- `GeoStrategyView.vue`：GEO 四大支柱、保存、模拟。
- `LoginView.vue`：设备指纹 + license 验证。

## 12. 运维启动与常用命令

开发后端：

```powershell
cd backend
.\.venv\Scripts\python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

开发前端：

```powershell
cd frontend
npm run dev
```

桌面开发：

```powershell
.\run-tauri-dev.cmd
```

生产构建前端：

```powershell
cd frontend
npm run build
```

后端测试：

```powershell
cd backend
.\.venv\Scripts\python -m pytest -q
```

商用前冒烟：

```powershell
cd backend
.\.venv\Scripts\python scripts\release_smoke_check.py --strict
```

## 13. 待完善事项

高优先级：

- 统一 API prefix。当前 `/api/accounts`、`/api/v1/*`、`/api/tasks` 并存，长期会造成前后端调用混乱。
- 明确小红书商用口径。源码已开启 publish，README 和前端提示仍有历史冲突。
- 前端 API 层统一注入 `X-License-Id`，减少 active license 文件兜底带来的租户错读风险。
- 给每个平台 publisher 建立真实账号 E2E 脚本和失败率看板。
- 发布器 DOM selector 需要平台改版监控，避免页面改版后静默失败。
- GEO 档案目前可维护和模拟，但还未完全接入发布时文案/脚本生成链路。

中优先级：

- `models.py` 已变成单文件大模型层，建议拆成 `models/merchant.py`、`models/account.py`、`models/task.py`、`models/geo.py`。
- SQLite 适合单机 local-first，不适合多人并发写或云端多租户扩展。
- HyperFrames worker 依赖 Node 和 worker `node_modules`，打包时需显式检查。
- `AmapPOIService` 仍是同步 httpx 请求，若进入 async 热路径要改为 AsyncClient。
- 管理后台默认 secret、salt、hash 必须生产替换。

低优先级：

- 前端部分页面直接 `fetch()`，部分使用 `apiFetch()`，建议统一。
- 旧文档 README 与当前能力不完全一致，需要更新。
- Tauri CSP 当前为 `null`，桌面环境可运行，但生产安全建议收敛。

## 14. 风险提示与适用边界

| 等级 | 风险 | 影响 | 建议 |
|---|---|---|---|
| 高 | Playwright DOM 改版 | 发布/养号直接失败 | 建立平台 selector 冒烟测试 |
| 高 | 租户上下文依赖 active license 文件 | 多客户切换可能串库 | 前端统一传 `X-License-Id` |
| 高 | 视频号人工确认无人处理 | 队列积压 `waiting_manual_action` | 运维值守或设置超时告警 |
| 高 | 平台风控/验证码 | 单账号任务中断 | 降并发、养号冷却、失败隔离 |
| 中 | SQLite 写并发有限 | 大批量任务可能锁库 | 单机控制并发，后续迁 PostgreSQL |
| 中 | LLM 成本 | GEO 模拟/脚本批量消耗 token | 限流、VIP 权限、缓存 |
| 中 | 小红书口径不一致 | 交付预期偏差 | 产品/销售/源码同步定义 |
| 中 | FFmpeg/Node 环境缺失 | 视频生成失败 | 安装包内置或启动前检测 |
| 低 | 前端日志量过大 | 页面卡顿 | 保持最大行数与虚拟滚动 |

## 15. 商用验收 Checklist

上线前必须确认：

- `/api/v1/health` 返回 healthy。
- `npm run build` 通过。
- 后端 `pytest -q` 通过或明确豁免失败项。
- license 激活、退出、重新登录正常。
- 至少一个抖音账号真实扫码授权成功。
- 至少一个视频号账号真实扫码授权成功。
- 账号独立环境关闭后状态会回写。
- POI 抓取成功，且没有挂载到“地下停车场/几号楼/几栋”等细粒度点位。
- 抖音发布 E2E 成功。
- 视频号半自动发布：等待人工确认、resume、真实核验闭环成功。
- 小红书若对外承诺，必须做真实账号 E2E。
- 养号并发 2 以上时，单账号失败不拖垮其他账号。
- WebSocket 实时日志在养号页可见，且无英文客户不可读文案。
- 任务队列失败原因可读，不出现大量空白 failure_reason。

## 16. 当前总体判断

系统已经具备本地商用试运行的骨架：授权、账号、POI、裂变、视频处理、任务调度、平台发布、人工确认、养号日志、线索监控、GEO 策略库均已形成闭环。

适用边界：

- 更适合单客户、本机私有化、低到中等并发的商业试运行。
- 不适合直接作为云端多租户高并发 SaaS 上线。
- 平台发布成功率高度依赖真实账号质量、浏览器 profile、平台 DOM、验证码风控。
- 运维必须把“任务失败率、人工挂起量、账号授权状态、POI 命中质量”作为核心值班指标。
