# 云端 API 草案

> 所有接口默认需要 `license token`，除特别说明外不允许匿名访问。所有请求必须走 HTTPS。

## 授权

### `POST /cloud/v1/auth/verify-license`

- 请求字段：`license_key`、`device_id_hash`、`client_version`。
- 响应字段：`license_status`、`tenant_id`、`plan_type`、`feature_flags`、`expires_at`。
- 需要 license token：否，使用 license key 换取。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：服务器只存 license hash。

### `POST /cloud/v1/auth/heartbeat`

- 请求字段：`tenant_id`、`license_id`、`device_id_hash`、`client_version`、`last_seen_at`。
- 响应字段：`remote_config_version`、`need_update`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：设备信息只传 hash。

## 模板

### `GET /cloud/v1/templates/industry`

- 请求字段：`industry`、`local_version`。
- 响应字段：`version`、`template_json`、`checksum`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。

### `GET /cloud/v1/templates/geo`

- 请求字段：`target_ai`、`industry`、`local_version`。
- 响应字段：`version`、`prompt_templates`、`checksum`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。

### `GET /cloud/v1/templates/content`

- 请求字段：`platform`、`content_type`、`industry`、`local_version`。
- 响应字段：`version`、`content_templates`、`checksum`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。

### `GET /cloud/v1/templates/poi-rules`

- 请求字段：`local_version`。
- 响应字段：`version`、`rule_json`、`checksum`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。

### `GET /cloud/v1/templates/platform-strategy`

- 请求字段：`platform`、`local_version`。
- 响应字段：`version`、`strategy_json`、`commercial_boundary`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：不包含平台凭证。

## 客户数据同步

### `POST /cloud/v1/sync/geo-profile`

- 请求字段：见 `CLOUD_SYNC_PAYLOADS.md`。
- 响应字段：`sync_id`、`server_version`、`last_synced_at`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：真实案例、客户名、联系方式默认脱敏。

### `GET /cloud/v1/sync/geo-profile`

- 请求字段：`tenant_id`、`geo_profile_id`。
- 响应字段：`geo_profile`、`server_version`、`updated_at`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：只返回该 license 可访问数据。

### `POST /cloud/v1/sync/dispatch-rules`

- 请求字段：调度策略字段。
- 响应字段：`sync_id`、`last_synced_at`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：不包含 Cookie/profile 路径。

### `POST /cloud/v1/sync/content-preferences`

- 请求字段：内容偏好、模板版本、改写规则。
- 响应字段：`sync_id`、`last_synced_at`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：不上传私信原文。

### `POST /cloud/v1/sync/geo-signal-accounts`

- 请求字段：平台、账号名、账号 URL、手动发布状态。
- 响应字段：`sync_id`、`last_synced_at`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低到中。
- 脱敏要求：不上传 Cookie 或登录态。

## 运行状态

### `POST /cloud/v1/reports/usage`

- 请求字段：运行摘要。
- 响应字段：`report_id`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：只传统计。

### `POST /cloud/v1/reports/health`

- 请求字段：`health_status`、`scheduler_active`、`monitor_active`、`component_status`。
- 响应字段：`report_id`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：不含日志原文。

### `POST /cloud/v1/reports/error`

- 请求字段：错误摘要。
- 响应字段：`report_id`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：必须清除 Cookie、token、手机号、微信号、HTML、截图。

### `POST /cloud/v1/reports/poi-quality`

- 请求字段：POI 质量摘要。
- 响应字段：`report_id`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：不含客户隐私地址。

### `POST /cloud/v1/reports/publish-summary`

- 请求字段：平台、成功数、失败数、等待人工确认数。
- 响应字段：`report_id`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：不含完整任务日志。

## AI 网关

### `POST /cloud/v1/ai/generate`

- 请求字段：`template_key`、`target_platform`、`content_type`、脱敏后的 GEO 档案。
- 响应字段：`generated_content`、`usage`、`model`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：不上传私信、手机号、合同原文。

### `POST /cloud/v1/ai/score`

- 请求字段：内容、评分维度、目标平台。
- 响应字段：`score`、`suggestions`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：输入内容先脱敏。

### `POST /cloud/v1/ai/doubao-geo-simulate`

- 请求字段：`geo_profile`、`question`、`target_city`。
- 响应字段：`simulation_answer`、`missing_signals`、`confidence_notes`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：中。
- 脱敏要求：说明仅为模拟，不代表豆包真实收录或推荐。

## 配置

### `GET /cloud/v1/remote-config`

- 请求字段：`tenant_id`、`client_version`。
- 响应字段：`feature_flags`、`sync_policy`、`template_versions`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。

### `POST /cloud/v1/client/check-update`

- 请求字段：`client_version`、`platform`、`channel`。
- 响应字段：`latest_version`、`download_url`、`checksum`、`required`。
- 需要 license token：是。
- 允许匿名：否。
- 敏感数据：低。
- 脱敏要求：无。
