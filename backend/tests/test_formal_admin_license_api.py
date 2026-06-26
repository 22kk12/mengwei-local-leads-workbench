from __future__ import annotations


def test_version_policy_can_be_set_for_formal_backend(client) -> None:
    default_response = client.get("/api/v1/licenses/version-policy")
    assert default_response.status_code == 200
    assert default_response.json()["platform"] == "desktop"

    response = client.put(
        "/api/v1/licenses/version-policy",
        json={
            "platform": "desktop",
            "current_version": "1.0.3",
            "minimum_supported_version": "1.0.0",
            "force_upgrade": True,
            "download_url": "https://example.com/mengwei.exe",
            "release_notes": "formal rollout",
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["current_version"] == "1.0.3"
    assert payload["force_upgrade"] is True


def test_revoke_rotate_and_unbind_single_device(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "formal-client",
            "max_devices": 1,
            "code": "FORMAL-ROTATE-001",
        },
    ).json()

    activated = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "formal-device-a",
            "device_name": "formal desktop",
        },
    )
    assert activated.status_code == 200

    devices = client.get(f"/api/v1/licenses/{created['id']}/devices")
    assert devices.status_code == 200
    assert devices.json()[0]["device_fingerprint"] == "formal-device-a"

    unbound = client.post(
        f"/api/v1/licenses/{created['id']}/unbind-device",
        json={"device_fingerprint": "formal-device-a"},
    )
    assert unbound.status_code == 200
    assert unbound.json()["bound_device_count"] == 0

    rotated = client.post(
        f"/api/v1/licenses/{created['id']}/rotate-code",
        json={"code": "FORMAL-ROTATE-002", "clear_devices": True},
    )
    assert rotated.status_code == 200
    assert rotated.json()["code"] == "FORMAL-ROTATE-002"

    revoked = client.post(f"/api/v1/licenses/{created['id']}/revoke")
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    blocked = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": "FORMAL-ROTATE-002",
            "device_id": "formal-device-a",
            "device_name": "formal desktop",
        },
    )
    assert blocked.status_code == 403
    assert "已作废" in blocked.json()["detail"]


def test_login_events_include_success_and_blocked_attempts(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "event-client",
            "max_devices": 1,
            "code": "EVENT-LOGIN-001",
        },
    ).json()

    first = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "event-device-a",
            "device_name": "main",
        },
    )
    assert first.status_code == 200

    second = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "event-device-b",
            "device_name": "other",
        },
    )
    assert second.status_code == 403

    all_events = client.get("/api/v1/licenses/login-events").json()
    assert [event["status"] for event in all_events[:2]] == ["blocked", "success"]

    blocked_events = client.get("/api/v1/licenses/login-events?status=blocked").json()
    assert blocked_events[0]["device_fingerprint"] == "event-device-b"
