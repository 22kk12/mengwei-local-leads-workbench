from __future__ import annotations

from datetime import datetime, timedelta, timezone


def test_create_list_and_activate_license_code(client) -> None:
    create_response = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "本地城市门店",
            "plan_name": "企业版",
            "role": "admin",
            "max_devices": 1,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        },
    )
    assert create_response.status_code == 201
    created = create_response.json()
    assert created["customer_name"] == "本地城市门店"
    assert created["role"] == "admin"
    assert created["status"] == "unused"
    assert created["bound_device_count"] == 0

    list_response = client.get("/api/v1/licenses")
    assert list_response.status_code == 200
    assert len(list_response.json()) == 1

    activate_response = client.post(
        "/api/v1/licenses/activate",
        json={
            "code": created["code"],
            "device_fingerprint": "device-001-abcdef",
            "device_name": "老板办公室电脑",
        },
    )
    assert activate_response.status_code == 200
    activated = activate_response.json()
    assert activated["status"] == "active"
    assert activated["role"] == "admin"
    assert activated["bound_device_count"] == 1
    assert activated["masked_code"].startswith(created["code"][:4])


def test_activate_license_blocks_second_device_when_limit_reached(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "南京店",
            "max_devices": 1,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=15)).isoformat(),
            "code": "NANJ-TEST-0001",
        },
    ).json()

    first = client.post(
        "/api/v1/licenses/activate",
        json={
            "code": created["code"],
            "device_fingerprint": "device-a-123456",
            "device_name": "前台电脑",
        },
    )
    assert first.status_code == 200

    second = client.post(
        "/api/v1/licenses/activate",
        json={
            "code": created["code"],
            "device_fingerprint": "device-b-654321",
            "device_name": "老板笔记本",
        },
    )
    assert second.status_code == 403
    assert "已绑定其他设备" in second.json()["detail"]


def test_auth_verify_binds_first_device_and_allows_repeat_login(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "激活验证测试",
            "max_devices": 1,
            "code": "AUTH-VERIFY-0001",
        },
    ).json()

    first = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "device-auth-001",
            "device_name": "运营主机",
        },
    )
    assert first.status_code == 200
    first_payload = first.json()
    assert first_payload["device_fingerprint"] == "device-auth-001"
    assert first_payload["bound_device_count"] == 1

    second = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "device-auth-001",
            "device_name": "运营主机",
        },
    )
    assert second.status_code == 200
    second_payload = second.json()
    assert second_payload["bound_device_count"] == 1


def test_auth_verify_rejects_different_device_after_binding(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "设备绑定测试",
            "max_devices": 2,
            "code": "AUTH-VERIFY-0002",
        },
    ).json()

    first = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "device-auth-a",
            "device_name": "老板电脑",
        },
    )
    assert first.status_code == 200

    second = client.post(
        "/api/v1/auth/verify",
        json={
            "license_code": created["code"],
            "device_id": "device-auth-b",
            "device_name": "前台电脑",
        },
    )
    assert second.status_code == 403
    assert "请联系管理员解绑设备" in second.json()["detail"]


def test_activate_license_rejects_expired_code(client) -> None:
    created = client.post(
        "/api/v1/licenses",
        json={
            "customer_name": "过期测试",
            "expires_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            "code": "EXPR-TEST-0002",
        },
    ).json()

    response = client.post(
        "/api/v1/licenses/activate",
        json={
            "code": created["code"],
            "device_fingerprint": "device-c-expired",
            "device_name": "测试机",
        },
    )
    assert response.status_code == 403
    assert "已过期" in response.json()["detail"]

