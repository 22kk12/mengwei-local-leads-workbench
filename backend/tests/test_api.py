def test_full_resource_chain_and_cascade_delete(client) -> None:
    merchant = client.post(
        "/api/v1/merchants",
        json={"name": "merchant-alpha", "contact_name": "operator-a", "industry": "retail"},
    ).json()
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "merchant_id": merchant["id"],
            "platform": "douyin",
            "account_uid": "douyin-001",
            "display_name": "city-account",
            "target_city": "Nanjing",
            "area_keyword": "Jianye CBD",
            "target_zone": "wealth_zone",
            "poi_data": [{"id": "poi-1", "name": "Jianye CBD", "ring": "core"}],
        },
    ).json()
    template = client.post(
        "/api/v1/fission-templates",
        json={
            "account_id": account["id"],
            "name": "city-template",
            "topic": "local-seo",
            "dimension_matrix": {
                "scene": ["Jianye local traffic"],
                "subject": ["wedding planning"],
                "suffix": ["how to choose"],
                "advantage": ["real cases"],
                "call_to_action": ["send a message"],
            },
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "original_video_path": "C:/videos/demo.mp4",
            "fission_text": "Jianye local wedding planning guide",
            "target_poi_id": "poi-1",
            "target_poi_payload": {"name": "Jianye CBD"},
        },
    ).json()
    lead = client.post(
        "/api/v1/local-leads",
        json={
            "account_id": account["id"],
            "source_platform": "douyin",
            "lead_nickname": "customer-a",
            "message_content": "price and address please",
            "intent_keywords": ["price", "address"],
        },
    ).json()

    assert account["merchant_id"] == merchant["id"]
    assert account["target_zone"] == "wealth_zone"
    assert template["account_id"] == account["id"]
    assert task["account_id"] == account["id"]
    assert lead["account_id"] == account["id"]

    assert len(client.get(f"/api/v1/social-accounts?merchant_id={merchant['id']}").json()) == 1
    assert len(client.get("/api/v1/social-accounts?target_city=Nanjing").json()) == 1
    assert len(client.get(f"/api/v1/fission-templates?account_id={account['id']}").json()) == 1
    assert len(client.get(f"/api/v1/local-tasks?account_id={account['id']}").json()) == 1
    assert len(client.get(f"/api/v1/local-leads?account_id={account['id']}").json()) == 1

    delete_merchant_response = client.delete(f"/api/v1/merchants/{merchant['id']}")
    assert delete_merchant_response.status_code == 204

    assert client.get(f"/api/v1/social-accounts?merchant_id={merchant['id']}").json() == []
    preserved_account = client.get(f"/api/v1/social-accounts/{account['id']}").json()
    assert preserved_account["merchant_id"] is None

    delete_account_response = client.delete(f"/api/v1/social-accounts/{account['id']}")
    assert delete_account_response.status_code == 204

    assert client.get(f"/api/v1/fission-templates?account_id={account['id']}").json() == []
    assert client.get(f"/api/v1/local-tasks?account_id={account['id']}").json() == []
    assert client.get(f"/api/v1/local-leads?account_id={account['id']}").json() == []


def test_unique_constraint_conflict_returns_409(client) -> None:
    payload = {"name": "merchant-unique"}

    first = client.post("/api/v1/merchants", json=payload)
    second = client.post("/api/v1/merchants", json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_license_header_accepts_legacy_license_prefixed_value(client) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "legacy-header-client",
            "plan_name": "Trial",
            "code": "LEGACY-HEADER-0001",
        },
    ).json()
    headers = {"X-License-Id": f"license_{license_record['id']}"}

    create_response = client.post(
        "/api/v1/social-accounts",
        headers=headers,
        json={
            "platform": "douyin",
            "account_uid": "legacy-header-douyin",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    )
    list_response = client.get("/api/v1/social-accounts", headers=headers)

    assert create_response.status_code == 201
    assert list_response.status_code == 200
    assert list_response.json()[0]["account_uid"] == "legacy-header-douyin"


def test_social_account_can_be_created_with_city_and_persona_only(client) -> None:
    response = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "city-persona-douyin",
            "target_city": "Xuzhou",
            "persona_config": {
                "role_identity": "Xuzhou renovation designer",
                "speaking_tone": "real and practical",
            },
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["target_city"] == "Xuzhou"
    assert payload["area_keyword"] is None
    assert payload["persona_config"]["role_identity"] == "Xuzhou renovation designer"


def test_social_account_hijack_draft_is_idempotent_for_same_city_and_persona(client) -> None:
    payload = {
        "platform": "douyin",
        "account_uid": "hijack-draft-001",
        "target_city": "Xuzhou",
        "persona_config": {
            "role_identity": "Xuzhou renovation designer",
            "speaking_tone": "real and practical",
        },
    }

    first = client.post("/api/v1/social-accounts", json=payload)
    second = client.post(
        "/api/v1/social-accounts",
        json={
            **payload,
            "account_uid": "hijack-draft-002",
        },
    )
    accounts = client.get("/api/v1/social-accounts").json()

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["id"] == first.json()["id"]
    assert [account["account_uid"] for account in accounts].count("hijack-draft-001") == 1
    assert all(account["account_uid"] != "hijack-draft-002" for account in accounts)


def test_license_header_legacy_value_routes_to_tenant_database(client) -> None:
    license_record = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "legacy-tenant-header-client",
            "plan_name": "Trial",
            "code": "LEGACY-TENANT-HEADER-0001",
        },
    ).json()
    legacy_headers = {"X-License-Id": f"license_{license_record['id']}"}
    numeric_headers = {"X-License-Id": str(license_record["id"])}

    response = client.post(
        "/api/v1/local-tasks",
        headers=legacy_headers,
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/tenant.mp4",
            "fission_text": "tenant scoped task",
            "status": "pending",
        },
    )
    listed = client.get("/api/v1/local-tasks", headers=numeric_headers)

    assert response.status_code == 201
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [response.json()["id"]]


def test_cleanup_readiness_warnings_only_deletes_unready_pending_tasks(client) -> None:
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "cleanup-ready-account",
            "display_name": "account A",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "connected",
        },
    ).json()
    unready = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/unready.mp4",
            "fission_text": "unready task",
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "status": "pending",
        },
    ).json()
    ready = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": "C:/videos/ready.mp4",
            "fission_text": "ready task",
            "account_display_name": "account A",
            "persona_snapshot": {"role_identity": "designer"},
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "target_poi_name": "Central Plaza",
            "status": "pending",
        },
    ).json()
    failed_unready = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/failed.mp4",
            "fission_text": "failed task",
            "status": "failed",
        },
    ).json()

    cleanup = client.delete("/api/v1/local-tasks/cleanup-readiness-warnings")
    remaining = client.get("/api/v1/local-tasks").json()

    assert cleanup.status_code == 200
    assert cleanup.json()["task_ids"] == [unready["id"]]
    assert {item["id"] for item in remaining} == {ready["id"], failed_unready["id"]}


def test_local_task_preflight_blocks_disconnected_account(client, monkeypatch) -> None:
    from app.api.v1.routes import local_tasks as local_tasks_route
    from app.services.account_status_checker import AccountAuthRefreshResult

    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "preflight-login-failed",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": "C:/videos/preflight.mp4",
            "fission_text": "preflight task",
            "status": "failed",
            "failure_reason": "old failure",
        },
    ).json()

    async def fake_refresh(account, db):
        account.auth_status = "login_failed"
        db.commit()
        return AccountAuthRefreshResult(
            account_id=account.id,
            platform=account.platform,
            auth_status="login_failed",
            probe_status="login_failed",
            message="账号需要重新登录",
        )

    monkeypatch.setattr(local_tasks_route, "refresh_account_auth_status", fake_refresh)

    response = client.post(f"/api/v1/local-tasks/{task['id']}/preflight")
    refreshed_task = client.get(f"/api/v1/local-tasks/{task['id']}").json()

    assert response.status_code == 200
    assert response.json()["ready"] is False
    assert response.json()["account_status"] == "login_failed"
    assert "重新登录" in response.json()["message"]
    assert refreshed_task["status"] == "failed"
    assert "账号需要重新登录" in refreshed_task["failure_reason"]


def test_local_task_retry_after_preflight_requeues_when_account_connected(client, monkeypatch) -> None:
    from app.api.v1.routes import local_tasks as local_tasks_route
    from app.services.account_status_checker import AccountAuthRefreshResult

    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "preflight-connected",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "login_failed",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": "C:/videos/retry.mp4",
            "fission_text": "retry task",
            "status": "failed",
            "failure_reason": "login invalid",
            "scheduled_at": "2026-01-01T10:00:00",
            "retry_count": 3,
        },
    ).json()

    async def fake_refresh(account, db):
        account.auth_status = "connected"
        db.commit()
        return AccountAuthRefreshResult(
            account_id=account.id,
            platform=account.platform,
            auth_status="connected",
            probe_status="connected",
            message="账号在线",
        )

    monkeypatch.setattr(local_tasks_route, "refresh_account_auth_status", fake_refresh)

    response = client.post(f"/api/v1/local-tasks/{task['id']}/retry-after-preflight")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is True
    assert payload["task"]["status"] == "pending"
    assert payload["task"]["failure_reason"] is None
    assert payload["task"]["scheduled_at"] is None
    assert payload["task"]["retry_count"] == 0


def test_local_task_publish_check_reports_missing_publish_inputs(client) -> None:
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/missing.mp4",
            "fission_text": "   ",
            "status": "pending",
        },
    ).json()

    response = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is False
    assert {item["code"] for item in payload["errors"]} >= {
        "missing_account",
        "missing_copy",
        "missing_video",
        "missing_poi",
    }


def test_local_task_publish_check_returns_preview_url_for_ready_task(client, workspace_tmp_path, monkeypatch) -> None:
    from app.services import publish_check as publish_check_service

    video_file = workspace_tmp_path / "ready-preview.mp4"
    video_file.write_bytes(b"fake video")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "publish-check-ready",
            "display_name": "ready-account",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(video_file),
            "obfuscated_video_path": str(video_file),
            "fission_text": "ready copy",
            "target_poi_name": "Central Plaza",
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "status": "pending",
        },
    ).json()

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is True
    assert payload["errors"] == []
    assert payload["preview_url"] == "/api/v1/video/files/ready-preview.mp4"


def test_local_task_publish_check_blocks_cooldown_account(client, workspace_tmp_path, monkeypatch) -> None:
    from app.services import publish_check as publish_check_service

    video_file = workspace_tmp_path / "cooldown-preview.mp4"
    video_file.write_bytes(b"fake video")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "publish-check-cooldown",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "connected",
            "persona_config": {
                "cooldown_until": "2099-01-01T00:00:00+00:00",
                "cooldown_reason": "login state is invalid",
            },
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(video_file),
            "obfuscated_video_path": str(video_file),
            "fission_text": "ready copy",
            "target_poi_name": "Central Plaza",
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "status": "pending",
        },
    ).json()

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is False
    assert "account_not_connected" in {item["code"] for item in payload["errors"]}
    assert "cooldown" in payload["errors"][0]["message"]


def test_local_task_publish_check_requires_obfuscated_video_even_when_original_exists(
    client, workspace_tmp_path, monkeypatch
) -> None:
    from app.services import publish_check as publish_check_service

    original_video = workspace_tmp_path / "original-only.mp4"
    original_video.write_bytes(b"original only")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "publish-check-original-only",
            "display_name": "original-only-account",
            "target_city": "Xuzhou",
            "area_keyword": "Tongshan",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(original_video),
            "fission_text": "本地城市铜山区装修报价先看半包全包差在哪",
            "target_poi_name": "铜山万达广场",
            "target_city": "Xuzhou",
            "target_zone_tag": "Tongshan",
            "status": "pending",
        },
    ).json()

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is False
    assert "missing_video" in {item["code"] for item in payload["errors"]}
    assert payload["preview_url"] is None


def test_local_task_can_be_patched_to_fill_missing_publish_inputs(client, workspace_tmp_path, monkeypatch) -> None:
    from app.services import publish_check as publish_check_service

    video_file = workspace_tmp_path / "patched-ready.mp4"
    video_file.write_bytes(b"fake patched video")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "patch-ready-account",
            "display_name": "patch-ready",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "original_video_path": "C:/videos/missing-before-patch.mp4",
            "fission_text": " ",
            "status": "failed",
            "failure_reason": "publish_check_failed: missing inputs",
        },
    ).json()

    before = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check").json()
    assert before["ready"] is False
    assert {item["code"] for item in before["errors"]} >= {
        "missing_account",
        "missing_copy",
        "missing_video",
        "missing_poi",
    }

    patched = client.patch(
        f"/api/v1/local-tasks/{task['id']}",
        json={
            "account_id": account["id"],
            "obfuscated_video_path": str(video_file),
            "fission_text": "本地城市云龙区老房改造预算怎么提前看清楚",
            "target_poi_id": "yunlong-poi-001",
            "target_poi_name": "云龙万达广场",
            "target_city": "Xuzhou",
            "target_zone_tag": "Yunlong",
            "status": "pending",
            "failure_reason": None,
        },
    )
    assert patched.status_code == 200
    patched_payload = patched.json()
    assert patched_payload["account_id"] == account["id"]
    assert patched_payload["obfuscated_video_path"] == str(video_file)
    assert patched_payload["target_poi_name"] == "云龙万达广场"
    assert patched_payload["status"] == "pending"
    assert patched_payload["failure_reason"] is None

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    after = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check").json()
    assert after["ready"] is True
    assert after["errors"] == []
    assert after["preview_url"] == "/api/v1/video/files/patched-ready.mp4"


def test_local_task_repair_publish_inputs_autofills_account_and_poi(client, workspace_tmp_path, monkeypatch) -> None:
    from app.models import LocalPOIAsset
    from app.services import publish_check as publish_check_service

    video_file = workspace_tmp_path / "repair-ready.mp4"
    video_file.write_bytes(b"fake repair video")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "repair-douyin",
            "display_name": "repair-account",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()

    session_factory = client.app.state.testing_session_factory
    with session_factory() as db:
        db.add(
            LocalPOIAsset(
                city="Xuzhou",
                zone_tag="Yunlong",
                poi_id="yunlong-wanda-001",
                name="云龙万达广场",
                address="和平大道",
                location="117.2,34.2",
            )
        )
        db.commit()

    task = client.post(
        "/api/v1/local-tasks",
        json={
            "target_platform": "douyin",
            "target_city": "Xuzhou",
            "target_zone_tag": "Yunlong",
            "original_video_path": str(video_file),
            "obfuscated_video_path": str(video_file),
            "fission_text": "本地城市云龙区装修预算提前看清楚",
            "status": "failed",
            "failure_reason": "publish_check_failed: missing account and poi",
        },
    ).json()

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.post(f"/api/v1/local-tasks/{task['id']}/repair-publish-inputs")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is True
    assert set(payload["repaired_fields"]) >= {"account_id", "target_poi", "status"}
    assert payload["remaining_error_codes"] == []
    assert payload["task"]["account_id"] == account["id"]
    assert payload["task"]["target_poi_name"] == "云龙万达广场"
    assert payload["task"]["status"] == "pending"
    assert payload["publish_check"]["preview_url"] == "/api/v1/video/files/repair-ready.mp4"


def test_local_task_repair_publish_inputs_autofills_unused_rendered_video(
    client, workspace_tmp_path, monkeypatch
) -> None:
    from app.api.v1.routes import local_tasks as local_tasks_route
    from app.services import publish_check as publish_check_service

    render_dir = workspace_tmp_path / "rendered-videos"
    render_dir.mkdir()
    used_video = render_dir / "source-a_obfuscated_used.mp4"
    used_video.write_bytes(b"used video")
    available_video = render_dir / "source-a_obfuscated_available.mp4"
    available_video.write_bytes(b"available video")

    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "repair-video-account",
            "display_name": "repair-video",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()
    client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(used_video),
            "obfuscated_video_path": str(used_video),
            "fission_text": "used task",
            "target_poi_name": "Used POI",
            "status": "pending",
        },
    )
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(render_dir / "source-a.mp4"),
            "fission_text": "本地城市云龙区老房改造预算先看半包和全包差在哪",
            "target_poi_name": "云龙万达广场",
            "target_city": "Xuzhou",
            "target_zone_tag": "Yunlong",
            "status": "failed",
            "failure_reason": "publish_check_failed: missing video",
        },
    ).json()

    monkeypatch.setattr(local_tasks_route, "_generated_video_dirs", lambda: [render_dir])
    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.post(f"/api/v1/local-tasks/{task['id']}/repair-publish-inputs")
    payload = response.json()

    assert response.status_code == 200
    assert payload["ready"] is True
    assert "obfuscated_video_path" in payload["repaired_fields"]
    assert payload["task"]["obfuscated_video_path"] == str(available_video.resolve())
    assert payload["task"]["obfuscated_video_md5"] == "b6a0883858c16d787b104673d2b31641"
    assert payload["publish_check"]["preview_url"] == "/api/v1/video/files/source-a_obfuscated_available.mp4"


def test_local_task_repair_publish_inputs_fills_rendered_video_when_original_exists(
    client, workspace_tmp_path, monkeypatch
) -> None:
    from app.api.v1.routes import local_tasks as local_tasks_route
    from app.services import publish_check as publish_check_service

    render_dir = workspace_tmp_path / "rendered-videos"
    render_dir.mkdir()
    original_video = workspace_tmp_path / "source-b.mp4"
    original_video.write_bytes(b"original video")
    rendered_video = render_dir / "source-b_obfuscated_ready.mp4"
    rendered_video.write_bytes(b"rendered video")

    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "repair-original-video-account",
            "display_name": "repair-original-video",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(original_video),
            "fission_text": "本地城市云龙区装修预算别只看套餐价",
            "target_poi_name": "云龙万达广场",
            "target_city": "Xuzhou",
            "target_zone_tag": "Yunlong",
            "status": "failed",
            "failure_reason": "publish_check_failed: missing obfuscated video",
        },
    ).json()

    monkeypatch.setattr(local_tasks_route, "_generated_video_dirs", lambda: [render_dir])
    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    response = client.post(f"/api/v1/local-tasks/{task['id']}/repair-publish-inputs")
    payload = response.json()

    assert response.status_code == 200
    assert "obfuscated_video_path" in payload["repaired_fields"]
    assert payload["task"]["obfuscated_video_path"] == str(rendered_video.resolve())
    assert payload["publish_check"]["preview_url"] == "/api/v1/video/files/source-b_obfuscated_ready.mp4"


def test_local_task_cleanup_copy_removes_generic_marketing_words(client, workspace_tmp_path, monkeypatch) -> None:
    from app.services import publish_check as publish_check_service

    video_file = workspace_tmp_path / "copy-cleanup-ready.mp4"
    video_file.write_bytes(b"fake cleanup video")
    account = client.post(
        "/api/v1/social-accounts",
        json={
            "platform": "douyin",
            "account_uid": "copy-cleanup-account",
            "display_name": "copy-cleanup",
            "target_city": "Xuzhou",
            "area_keyword": "Yunlong",
            "auth_status": "connected",
        },
    ).json()
    task = client.post(
        "/api/v1/local-tasks",
        json={
            "account_id": account["id"],
            "target_platform": "douyin",
            "original_video_path": str(video_file),
            "obfuscated_video_path": str(video_file),
            "fission_text": "我们致力于 专业高效 优质服务！！！ 本地城市100平装修预算要先看半包和全包差在哪。",
            "target_poi_name": "云龙万达广场",
            "target_city": "Xuzhou",
            "target_zone_tag": "Yunlong",
            "status": "pending",
        },
    ).json()

    monkeypatch.setattr(publish_check_service, "is_public_preview_video", lambda _: True)

    before = client.get(f"/api/v1/local-tasks/{task['id']}/publish-check").json()
    assert "generic_marketing_copy" in {item["code"] for item in before["warnings"]}

    response = client.post(f"/api/v1/local-tasks/{task['id']}/cleanup-copy")
    payload = response.json()

    assert response.status_code == 200
    assert payload["changed"] is True
    assert "我们致力于" not in payload["cleaned_text"]
    assert "专业高效" not in payload["cleaned_text"]
    assert payload["publish_check"]["ready"] is True
    assert "generic_marketing_copy" not in {item["code"] for item in payload["publish_check"]["warnings"]}

