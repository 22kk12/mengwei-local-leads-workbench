from __future__ import annotations

import importlib.util
from pathlib import Path
import sys


_SCRIPT_PATH = Path(__file__).resolve().parent.parent / "scripts" / "seo_delivery_acceptance_check.py"
_SPEC = importlib.util.spec_from_file_location("seo_delivery_acceptance_check", _SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
acceptance_check = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = acceptance_check
_SPEC.loader.exec_module(acceptance_check)


def test_seo_delivery_acceptance_builds_channels_xhs_preview_payload(workspace_tmp_path, monkeypatch) -> None:
    video_path = workspace_tmp_path / "delivery.mp4"
    video_path.write_bytes(b"delivery-video")
    preview_bodies: list[dict[str, object]] = []

    def fake_request_json(base_url, path, *, method="GET", params=None, body=None):
        assert base_url == "http://testserver/api"
        if path == "/v1/health":
            return {"status": "ok"}
        if path == "/v1/system/platform-capabilities":
            return [
                {
                    "key": "wechat_channels_web",
                    "supports_publish": True,
                    "commercial_ready": True,
                    "experimental": False,
                },
                {
                    "key": "xiaohongshu",
                    "supports_publish": True,
                    "commercial_ready": True,
                    "experimental": False,
                },
            ]
        if path == "/v1/social-accounts":
            assert params == {"limit": 500}
            return [
                {"id": 11, "platform": "wechat_channels_web", "auth_status": "connected"},
                {"id": 12, "platform": "xiaohongshu", "auth_status": "connected"},
            ]
        if path == "/v1/tasks/preview_batch":
            assert method == "POST"
            assert body is not None
            preview_bodies.append(body)
            return {"ready": True, "planned_count": 2, "missing": []}
        raise AssertionError(f"Unexpected request: {path}")

    monkeypatch.setattr(acceptance_check, "_request_json", fake_request_json)
    findings: list[acceptance_check.Finding] = []
    platforms = ("wechat_channels_web", "xiaohongshu")

    acceptance_check._check_health("http://testserver/api", findings)
    acceptance_check._check_platform_capabilities("http://testserver/api", platforms, findings)
    accounts = acceptance_check._check_connected_accounts("http://testserver/api", platforms, findings)
    acceptance_check._check_preview_contract(
        "http://testserver/api",
        accounts=accounts,
        platforms=platforms,
        video_path=video_path,
        city="本地城市",
        zone_tag="云龙区",
        poi_name="万达广场",
        auto_click_channels=True,
        findings=findings,
    )

    assert any("Task preview can build" in item.message for item in findings)
    assert len(preview_bodies) == 1
    task_items = preview_bodies[0]["task_items"]
    assert [item["target_platform"] for item in task_items] == ["wechat_channels_web", "xiaohongshu"]
    assert [item["account_id"] for item in task_items] == [11, 12]
    assert task_items[0]["edit_settings"] == {"auto_click_publish": True}
    assert task_items[1]["edit_settings"] == {}


def test_seo_delivery_acceptance_checks_matrix_script_video_and_task_creation(workspace_tmp_path, monkeypatch) -> None:
    source_video = workspace_tmp_path / "source.mp4"
    source_video.write_bytes(b"source-video")
    rendered_video = workspace_tmp_path / "rendered.mp4"
    rendered_video.write_bytes(b"rendered-video")
    created_bodies: list[dict[str, object]] = []

    def fake_request_json(base_url, path, *, method="GET", params=None, body=None):
        if path == "/v1/fission/assist":
            assert method == "POST"
            return {
                "keyword": "本地城市装修",
                "scene": ["刚拿房怕踩坑"],
                "subject": ["本地城市装修公司怎么选"],
                "suffix": ["预算怎么看"],
                "advantage": ["实体店能看样"],
                "call_to_action": ["评论区留词领清单"],
            }
        if path == "/v1/fission/director-script":
            assert body is not None
            assert body["account_ids"] == [11, 12]
            return {
                "keyword": "本地城市装修",
                "city": "本地城市",
                "zone_tag": "云龙区",
                "script_variants": [
                    {
                        "variant_id": "variant_01",
                        "post_text": "本地城市云龙区装修先看工地，再看报价。",
                        "seo_tags": ["本地城市装修", "云龙区装修"],
                        "subtitle_text": "先看工地\n再看报价",
                        "timeline_script": [{"start_sec": 0, "end_sec": 2, "action": "add_text_card", "content": "先看工地"}],
                    }
                ],
            }
        if path == "/v1/video/obfuscate":
            assert body is not None
            assert body["video_paths"] == [str(source_video.resolve())]
            return {"items": [{"output_path": str(rendered_video)}]}
        if path == "/v1/tasks/preview_batch":
            assert body is not None
            return {"ready": True, "planned_count": len(body["task_items"]), "missing": []}
        if path == "/v1/tasks/create_batch":
            assert method == "POST"
            assert body is not None
            created_bodies.append(body)
            return {"created_count": len(body["task_items"]), "task_ids": [101, 102]}
        if path in {"/v1/local-tasks/101/publish-check", "/v1/local-tasks/102/publish-check"}:
            return {"ready": True, "errors": [], "warnings": []}
        if path == "/v1/system/scheduler/toggle":
            assert method == "POST"
            assert body == {"active": True}
            return {"active": True, "task_running": True}
        raise AssertionError(f"Unexpected request: {path}")

    monkeypatch.setattr(acceptance_check, "_request_json", fake_request_json)
    findings: list[acceptance_check.Finding] = []
    accounts = {
        "wechat_channels_web": {"id": 11, "platform": "wechat_channels_web"},
        "xiaohongshu": {"id": 12, "platform": "xiaohongshu"},
    }
    platforms = ("wechat_channels_web", "xiaohongshu")

    matrix = acceptance_check._check_fission_assist_contract("http://testserver/api", keyword="本地城市装修", findings=findings)
    script = acceptance_check._check_director_script_contract(
        "http://testserver/api",
        keyword="本地城市装修",
        matrix=matrix,
        accounts=accounts,
        city="本地城市",
        zone_tag="云龙区",
        findings=findings,
    )
    output_video = acceptance_check._check_video_obfuscation_contract(
        "http://testserver/api",
        source_video_path=source_video,
        script_variant=script,
        findings=findings,
    )
    task_items = acceptance_check._check_preview_contract(
        "http://testserver/api",
        accounts=accounts,
        platforms=platforms,
        video_path=output_video,
        city="本地城市",
        zone_tag="云龙区",
        poi_name="万达广场",
        post_text=str(script["post_text"]),
        seo_tags=script["seo_tags"],
        auto_click_channels=True,
        findings=findings,
    )
    task_ids = acceptance_check._create_delivery_tasks(
        "http://testserver/api",
        task_items=task_items,
        city="本地城市",
        zone_tag="云龙区",
        poi_name="万达广场",
        findings=findings,
    )
    acceptance_check._check_created_tasks_publish_ready("http://testserver/api", task_ids=task_ids, findings=findings)
    acceptance_check._start_scheduler("http://testserver/api", findings)

    assert len(created_bodies) == 1
    assert task_ids == [101, 102]
    created_items = created_bodies[0]["task_items"]
    assert [item["target_platform"] for item in created_items] == ["wechat_channels_web", "xiaohongshu"]
    assert {item["fission_text"] for item in created_items} == {"本地城市云龙区装修先看工地，再看报价。"}
    assert {item["local_tags"] for item in created_items} == {"#本地城市装修 #云龙区装修"}
    assert any("SEO matrix created pending delivery tasks" in item.message for item in findings)
    assert any("Created SEO delivery tasks passed publish-check" in item.message for item in findings)
    assert any("Scheduler started" in item.message for item in findings)


def test_seo_delivery_acceptance_blocks_scheduler_when_publish_check_fails(monkeypatch) -> None:
    started_scheduler = False

    def fake_request_json(base_url, path, *, method="GET", params=None, body=None):
        nonlocal started_scheduler
        if path == "/v1/local-tasks/101/publish-check":
            return {
                "ready": False,
                "errors": [{"code": "missing_video", "level": "error", "message": "视频文件不存在"}],
                "warnings": [],
            }
        if path == "/v1/system/scheduler/toggle":
            started_scheduler = True
            return {"active": True, "task_running": True}
        raise AssertionError(f"Unexpected request: {path}")

    monkeypatch.setattr(acceptance_check, "_request_json", fake_request_json)
    findings: list[acceptance_check.Finding] = []

    try:
        acceptance_check._check_created_tasks_publish_ready("http://testserver/api", task_ids=[101], findings=findings)
    except acceptance_check.AcceptanceError as exc:
        assert "missing_video" in str(exc)
    else:
        raise AssertionError("Expected publish-check failure to block acceptance")

    assert started_scheduler is False


def test_seo_delivery_acceptance_fails_when_xhs_connected_account_missing(monkeypatch) -> None:
    def fake_request_json(base_url, path, *, method="GET", params=None, body=None):
        if path == "/v1/social-accounts":
            return [{"id": 11, "platform": "wechat_channels_web", "auth_status": "connected"}]
        raise AssertionError(f"Unexpected request: {path}")

    monkeypatch.setattr(acceptance_check, "_request_json", fake_request_json)
    findings: list[acceptance_check.Finding] = []

    try:
        acceptance_check._check_connected_accounts(
            "http://testserver/api",
            ("wechat_channels_web", "xiaohongshu"),
            findings,
        )
    except acceptance_check.AcceptanceError as exc:
        assert "xiaohongshu" in str(exc)
    else:
        raise AssertionError("Expected missing xiaohongshu account to block acceptance")


def test_seo_delivery_acceptance_rejects_experimental_delivery_platform(monkeypatch) -> None:
    def fake_request_json(base_url, path, *, method="GET", params=None, body=None):
        if path == "/v1/system/platform-capabilities":
            return [
                {
                    "key": "xiaohongshu",
                    "supports_publish": True,
                    "commercial_ready": True,
                    "experimental": True,
                }
            ]
        raise AssertionError(f"Unexpected request: {path}")

    monkeypatch.setattr(acceptance_check, "_request_json", fake_request_json)
    findings: list[acceptance_check.Finding] = []

    try:
        acceptance_check._check_platform_capabilities("http://testserver/api", ("xiaohongshu",), findings)
    except acceptance_check.AcceptanceError as exc:
        assert "experimental" in str(exc)
    else:
        raise AssertionError("Expected experimental platform to block delivery acceptance")

