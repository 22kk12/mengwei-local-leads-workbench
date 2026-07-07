# 允许上传数据规范

## 1. 授权与设备数据

允许上传：

- `tenant_id`
- `license_id`
- `device_id_hash`
- `client_version`
- `activated_at`
- `last_seen_at`
- `plan_type`
- `max_accounts`
- `feature_flags`
- `license_status`

不要上传：

- 设备真实硬件序列号明文。
- 本机用户名明文，除非明确必要。
- 完整机器指纹原文。

## 2. 客户 GEO 档案

允许上传：

- `geo_profile_id`
- `tenant_id`
- `merchant_name`
- `brand_name`
- `city`
- `service_areas`
- `industry_type`
- `target_audience`
- `customer_personas`
- `decision_keywords`
- `trust_anchors`
- `comparison_frameworks`
- `action_entries`
- `service_boundaries`
- `faq_pairs`
- `real_case_summaries`
- `geo_signal_accounts`
- `target_ai`，例如 `doubao`
- `ai_source_strategy`
- `updated_at`

注意：

- 真实案例默认上传摘要。
- 不默认上传客户隐私图片、合同、客户姓名、手机号、详细地址。

## 3. 豆包 GEO 信息源配置

允许上传：

- `target_ai = doubao`
- `primary_sources`
- `secondary_sources`
- `source_status`

默认一级信号源：

- `toutiao`
- `website_landing_page`
- `public_webpage`

默认二级信号源：

- `maps`
- `dianping`
- `meituan`
- `xiaohongshu`
- `zhihu`
- `baijiahao`
- `wechat_official_account`
- `douyin_baike`

说明：抖音账号、抖音短视频 SEO、同城 POI 和矩阵发布结果属于 SEO/同城增长执行链路，不进入 GEO 自动发布目标。

`source_status` 字段：

- `platform`
- `account_name`
- `account_url`
- `opened_status`
- `manual_publish_required`
- `auto_publish_supported`
- `latest_published_url`
- `notes`

## 4. 内容模板与生成策略

允许上传：

- `tenant_content_preferences`
- `industry_template_version`
- `prompt_template_version`
- `preferred_tone`
- `anti_ai_style_rules`
- `content_types_enabled`
- `platform_content_strategy`
- `risk_words_version`
- `rewrite_rules`

不要上传：

- 完整未授权客户素材。
- 大量原始视频文案私密数据。
- 私信对话原文。

## 5. 调度策略

允许上传：

- `matrix_daily_publish_limit`
- `max_warmup_concurrent`
- `max_publish_concurrent`
- `daily_publish_limit_per_account`
- `min_publish_interval_minutes`
- `active_time_windows`
- `risk_cooldown_minutes`
- `account_level_strategy`
- `scheduler_enabled`
- `platform_capability_overrides`

不要上传：

- 账号 Cookie。
- browser profile 路径下的敏感内容。

## 6. POI 规则和质量摘要

允许上传：

- `poi_cleaning_rule_version`
- `city`
- `zone_tag`
- `raw_poi_count`
- `cleaned_poi_count`
- `duplicate_removed_count`
- `fine_grained_removed_count`
- `parent_poi_count`
- `prefix_dedupe_count`
- `poi_failure_reason_summary`
- `last_fetch_at`

可选上传：

- `cleaned_parent_poi_names`

注意：

- 普通公开地标可上传，但 v0.1 建议先上传统计摘要。
- 不上传客户自有隐私地址和门牌号。

## 7. 运行摘要

允许上传：

- `client_version`
- `health_status`
- `scheduler_active`
- `monitor_active`
- `connected_account_count_by_platform`
- `geo_profile_count`
- `today_generated_count`
- `today_publish_success_count`
- `today_publish_failed_count`
- `waiting_manual_action_count`
- `failed_backlog_count`
- `last_error_summary`
- `last_sync_at`

不要上传：

- 完整任务日志原文。
- 平台页面截图，除非脱敏且用户同意。

## 8. 错误摘要

允许上传：

- `error_code`
- `error_type`
- `occurred_at`
- `module`
- `platform`
- `task_status`
- `failure_reason`
- `stack_trace_hash`
- `redacted_trace_summary`
- `client_version`
- `license_id`

不要上传：

- Cookie。
- token。
- 完整账号昵称，如敏感。
- 完整网页 HTML。
- 完整截图。
- 客户线索明文。

