# API Route Migration

v0.1 正式接口统一为 `/api/v1/*`。旧路径仅保留本地桌面端兼容，不作为新开发入口，不出现在正式 OpenAPI 合同中。

| 旧路径 | 新路径 | 是否保留兼容 | 前端是否已替换 |
| --- | --- | --- | --- |
| `/api/health` | `/api/v1/health` | 否 | 是 |
| `/api/auth/*` | `/api/v1/auth/*` | 否 | 是 |
| `/api/accounts/*` | `/api/v1/accounts/*` | 是，deprecated | 是 |
| `/api/accounts/warmup/start` | `/api/v1/warmup/start` | 是，deprecated | 是 |
| `/api/accounts/warmup/status` | `/api/v1/warmup/status` | 是，deprecated | 是 |
| `/api/social-accounts/*` | `/api/v1/social-accounts/*` | 否 | 是 |
| `/api/tasks/create_batch` | `/api/v1/tasks/create_batch` | 是，deprecated | 是 |
| `/api/tasks/{task_id}/resume` | `/api/v1/tasks/{task_id}/resume` | 是，deprecated | 是 |
| `/api/local-tasks/*` | `/api/v1/local-tasks/*` | 否 | 是 |
| `/api/video/upload-local` | `/api/v1/video/upload-local` | 是，deprecated | 是 |
| `/api/video/obfuscate` | `/api/v1/video/obfuscate` | 是，deprecated | 是 |
| `/api/fission/assist` | `/api/v1/fission/assist` | 是，deprecated | 是 |
| `/api/fission/director-script` | `/api/v1/fission/director-script` | 是，deprecated | 是 |
| `/api/geo/*` | `/api/v1/geo/*` | 否 | 是 |
| `/api/business/poi/*` | `/api/v1/business/poi/*` | 否 | 是 |
| `/api/system/*` | `/api/v1/system/*` | 否 | 是 |
| `/api/leads/*` | `/api/v1/leads/*` | 否 | 是 |
| `/api/licenses/*` | `/api/v1/licenses/*` | 否 | 是 |
| `/api/ws/logs/{client_id}` | `/api/v1/ws/logs/{client_id}` | 否 | 是 |

## 前端请求规则

- 业务接口必须走 `frontend/src/utils/api.ts` 中的 `apiFetch/getJson/postJson`。
- `apiFetch` 会自动从本地授权 session 读取 `licenseId`，并注入 `X-License-Id`。
- 以下接口不注入 license header：`/api/v1/auth/*`、`/api/v1/licenses/*`、`/api/v1/health`。

## 后端路由规则

- `backend/app/api/router.py` 统一把正式 router 挂到 `/v1`。
- deprecated 旧路径通过 `include_in_schema=False` 保留。
- 新增正式接口时必须先确认是否属于 `/api/v1` 合同，不允许再新增裸 `/api/*` 业务路径。

## 风险与边界

- 旧路径兼容只为已有本地桌面包兜底，不建议在新页面继续使用。
- 如果未来要移除旧路径，需要先发一个版本记录 warning，再在下一个版本删除。
- 当前不是云端多租户 SaaS，`X-License-Id` 用于本地客户库隔离，不等同于云端租户安全模型。
