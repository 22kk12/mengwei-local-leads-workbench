# 云端同步设计文档

## 用途

本目录用于记录“梦未同城增长系统”的云端同步边界和后续云端接口草案。当前阶段只做设计文件，不开发云端服务，不修改本地业务链路。

系统定位：

- 云端轻，客户端重。
- 执行在本地，控制在云端。
- 客户的策略和模板可以上云，客户的账号和执行必须留本地。

## 架构边界

客户本地负责执行：

- Tauri 桌面壳。
- FastAPI 本地后端。
- SQLite 本地数据库。
- Playwright 浏览器环境。
- 抖音、视频号、小红书的登录态。
- Cookie、browser profile、Playwright user data dir。
- 视频处理、上传发布、POI 挂载、任务调度。
- 线索本地管理和人工确认。

服务器负责管理：

- 授权、设备绑定摘要、版本更新。
- 行业模板、GEO/SEO 模板、内容模板、POI 规则模板。
- AI 网关和远程配置开关。
- 客户确认上传的模板备份。
- 运行摘要、错误摘要、POI 质量摘要、发布统计摘要。

## 文档索引

- `DATA_BOUNDARY.md`：本地和云端数据边界。
- `UPLOADABLE_DATA_SPEC.md`：允许上传的数据类型和字段。
- `FORBIDDEN_DATA_SPEC.md`：禁止上传的数据清单。
- `CLOUD_SYNC_PAYLOADS.md`：客户端上传 JSON payload 草案。
- `SERVER_TABLES_DRAFT.md`：未来云端 PostgreSQL 表结构草案。
- `API_DRAFT.md`：未来云端 API 草案。
- `PRIVACY_AND_REDACTION_RULES.md`：脱敏和最小化上传规则。
- `SYNC_FLOW.md`：启动同步、保存同步、备份、错误上报、模板下发流程。
- `IMPLEMENTATION_TODO.md`：后续开发任务清单。

## 当前阶段不做

- 不新增云端服务。
- 不迁移本地 SQLite。
- 不上传 Cookie、browser profile 或任何可接管客户账号的凭证。
- 不上传完整私信、完整聊天记录、客户线索明文或视频原素材。
- 不改变抖音/视频号发布器、scheduler、GEO、POI、Tauri 启动逻辑。

