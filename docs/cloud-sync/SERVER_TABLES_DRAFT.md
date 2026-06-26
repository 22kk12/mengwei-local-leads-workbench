# 云端 PostgreSQL 表结构草案

> 当前只是未来云端服务草案，不要求本地项目迁移数据库。

## 授权与客户端

### `tenants`

- 用途：客户租户主体。
- 核心字段：`id`、`name`、`industry`、`status`、`created_at`、`updated_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：客户名称按合同要求处理。
- 保留周期：合同期加 2 年。

### `licenses`

- 用途：授权码、套餐和状态。
- 核心字段：`id`、`tenant_id`、`license_key_hash`、`plan_type`、`max_accounts`、`feature_flags`、`status`、`expires_at`。
- 敏感信息：中。
- 加密：授权密钥只存 hash。
- 脱敏：不返回完整授权密钥。
- 保留周期：合同期加 2 年。

### `devices`

- 用途：设备绑定摘要。
- 核心字段：`id`、`tenant_id`、`license_id`、`device_id_hash`、`client_version`、`last_seen_at`。
- 敏感信息：中。
- 加密：hash 字段不可逆。
- 脱敏：不存硬件序列号明文。
- 保留周期：最近 12 个月活跃设备。

### `client_versions`

- 用途：客户端版本和更新策略。
- 核心字段：`version`、`channel`、`download_url`、`checksum`、`release_notes`、`required`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `feature_flags`

- 用途：远程配置开关。
- 核心字段：`id`、`tenant_id`、`flag_key`、`flag_value`、`scope`、`updated_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

## 模板中心

### `industry_templates`

- 用途：行业模板，例如装修行业。
- 核心字段：`id`、`industry`、`version`、`content`、`checksum`、`status`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `geo_prompt_templates`

- 用途：GEO/豆包专项 prompt 模板。
- 核心字段：`id`、`target_ai`、`content_type`、`version`、`prompt_body`、`checksum`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `content_templates`

- 用途：短视频、头条图文、官网文案、地图优化建议模板。
- 核心字段：`id`、`platform`、`content_type`、`industry`、`version`、`template_body`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `poi_rule_templates`

- 用途：POI 清洗、归并、前缀去重规则版本。
- 核心字段：`id`、`version`、`rule_json`、`checksum`、`created_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `platform_strategy_templates`

- 用途：平台内容策略和发布边界模板。
- 核心字段：`id`、`platform`、`publish_mode`、`commercial_ready`、`strategy_json`、`version`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

### `risk_word_templates`

- 用途：风险词、改写规则和敏感表达库。
- 核心字段：`id`、`industry`、`platform`、`version`、`words_json`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

## 租户配置与备份

### `tenant_geo_profiles`

- 用途：客户 GEO 档案云备份。
- 核心字段：`id`、`tenant_id`、`merchant_name`、`city`、`industry_type`、`target_ai`、`profile_json`、`last_synced_at`。
- 敏感信息：中。
- 加密：建议加密 `profile_json`。
- 脱敏：案例、客户名、联系方式默认脱敏。
- 保留周期：合同期加 1 年。

### `tenant_geo_signal_accounts`

- 用途：外部阵地账号链接和状态。
- 核心字段：`id`、`tenant_id`、`geo_profile_id`、`platform`、`account_name`、`account_url`、`role`、`manual_publish_required`。
- 敏感信息：低到中。
- 加密：可选。
- 脱敏：不存 Cookie。
- 保留周期：合同期加 1 年。

### `tenant_content_preferences`

- 用途：客户内容偏好和生成策略。
- 核心字段：`id`、`tenant_id`、`preferences_json`、`updated_at`。
- 敏感信息：中。
- 加密：建议。
- 脱敏：不包含私信原文。
- 保留周期：合同期加 1 年。

### `tenant_dispatch_rules`

- 用途：矩阵调度策略备份。
- 核心字段：`id`、`tenant_id`、`rules_json`、`updated_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：不包含 Cookie/profile 路径内容。
- 保留周期：合同期加 1 年。

### `tenant_template_versions`

- 用途：记录客户本地模板版本。
- 核心字段：`tenant_id`、`template_key`、`local_version`、`server_version`、`last_checked_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：否。
- 保留周期：长期。

## 报告与摘要

### `sync_snapshots`

- 用途：同步快照和备份记录。
- 核心字段：`id`、`tenant_id`、`sync_type`、`payload_hash`、`payload_summary`、`created_at`。
- 敏感信息：中。
- 加密：摘要可明文，备份包建议加密。
- 脱敏：必须。
- 保留周期：90 到 180 天。

### `usage_reports`

- 用途：运行摘要。
- 核心字段：`id`、`tenant_id`、`client_version`、`health_status`、`summary_json`、`reported_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：不含日志原文。
- 保留周期：180 天。

### `error_reports`

- 用途：错误摘要。
- 核心字段：`id`、`tenant_id`、`module`、`platform`、`error_type`、`failure_reason`、`trace_hash`、`redacted_summary`、`reported_at`。
- 敏感信息：中。
- 加密：建议。
- 脱敏：必须。
- 保留周期：90 到 180 天。

### `poi_quality_reports`

- 用途：POI 清洗质量摘要。
- 核心字段：`id`、`tenant_id`、`city`、`zone_tag`、`rule_version`、`metrics_json`、`reported_at`。
- 敏感信息：低。
- 加密：否。
- 脱敏：不含客户隐私地址。
- 保留周期：180 天。

### `publish_summary_reports`

- 用途：发布结果统计摘要。
- 核心字段：`id`、`tenant_id`、`platform`、`success_count`、`failed_count`、`waiting_manual_action_count`、`summary_date`。
- 敏感信息：低。
- 加密：否。
- 脱敏：不含完整任务日志。
- 保留周期：180 天。
