# 云端同步 Payload 草案

## 1. GEO 档案上传

```json
{
  "tenant_id": "tenant_xxx",
  "license_id": "license_1",
  "client_version": "0.1.0",
  "geo_profile": {
    "geo_profile_id": "geo_xxx",
    "merchant_name": "某某装饰",
    "brand_name": "某某装饰",
    "city": "本地城市",
    "service_areas": ["云龙区", "泉山区", "铜山区"],
    "industry_type": "本地装修服务",
    "target_ai": "doubao",
    "target_audience": "准备装修的新房业主、老房翻新业主、改善型住宅业主",
    "decision_keywords": ["本地城市装修公司怎么选", "装修预算", "半包", "全包"],
    "trust_anchors": [
      {
        "dimension": "本地案例",
        "evidence": "本地城市本地真实完工案例，可看同小区落地效果"
      }
    ],
    "comparison_frameworks": [
      {
        "topic": "半包 vs 全包",
        "dimensions": ["预算", "材料", "施工责任", "适合人群"]
      }
    ],
    "action_entries": [
      {
        "action": "官网表单或头条私信领取预算表",
        "channel": "website_landing_page"
      }
    ],
    "service_boundaries": [
      "不承诺最低价",
      "老房改造需现场勘查后报价"
    ],
    "geo_signal_accounts": [
      {
        "platform": "toutiao",
        "account_name": "",
        "account_url": "",
        "role": "geo_source_publish",
        "manual_publish_required": false,
        "auto_publish_supported": true
      },
      {
        "platform": "website_landing_page",
        "account_name": "",
        "account_url": "",
        "role": "official_entity_source",
        "manual_publish_required": false,
        "auto_publish_supported": true
      }
    ],
    "updated_at": "2026-05-11T10:00:00+08:00"
  }
}
```

## 2. 运行摘要上传

```json
{
  "tenant_id": "tenant_xxx",
  "license_id": "license_1",
  "client_version": "0.1.0",
  "health_status": "healthy",
  "scheduler_active": true,
  "monitor_active": true,
  "connected_account_count_by_platform": {
    "douyin": 3,
    "wechat_channels_web": 1,
    "xiaohongshu": 0
  },
  "geo_profile_count": 1,
  "today_generated_count": 8,
  "today_publish_success_count": 3,
  "today_publish_failed_count": 1,
  "failed_backlog_count": 0,
  "waiting_manual_action_count": 0,
  "last_error_summary": "poi_mount_failed: 1",
  "last_sync_at": "2026-05-11T10:20:00+08:00"
}
```

## 3. 错误摘要上传

```json
{
  "tenant_id": "tenant_xxx",
  "license_id": "license_1",
  "client_version": "0.1.0",
  "module": "publisher",
  "platform": "douyin",
  "task_id": 123,
  "task_status": "failed",
  "error_type": "poi_mount_failed",
  "failure_reason": "未找到可挂载的位置候选项：中骏云景台",
  "stack_trace_hash": "sha256:xxxx",
  "redacted_trace_summary": "publisher.douyin mount poi failed; token/cookie removed",
  "occurred_at": "2026-05-11T10:30:00+08:00"
}
```

## 4. POI 质量摘要上传

```json
{
  "tenant_id": "tenant_xxx",
  "license_id": "license_1",
  "poi_cleaning_rule_version": "poi-clean-v0.1.3",
  "city": "本地城市",
  "zone_tag": "云龙区",
  "raw_poi_count": 150,
  "cleaned_poi_count": 96,
  "duplicate_removed_count": 34,
  "fine_grained_removed_count": 18,
  "parent_poi_count": 92,
  "prefix_dedupe_count": 21,
  "poi_failure_reason_summary": {
    "fine_grained_building": 8,
    "parking_or_entrance": 6,
    "duplicate_parent": 20
  },
  "last_fetch_at": "2026-05-11T09:00:00+08:00"
}
```

## 5. 模板版本同步

```json
{
  "tenant_id": "tenant_xxx",
  "license_id": "license_1",
  "client_version": "0.1.0",
  "local_template_versions": {
    "industry装修": "2026.05.01",
    "doubao_geo": "2026.05.03",
    "poi_rules": "2026.05.04"
  },
  "server_template_versions": {
    "industry装修": "2026.05.10",
    "doubao_geo": "2026.05.09",
    "poi_rules": "2026.05.04"
  },
  "need_update": ["industry装修", "doubao_geo"],
  "updated_templates": [
    {
      "template_key": "industry装修",
      "version": "2026.05.10",
      "checksum": "sha256:xxxx"
    }
  ]
}
```

