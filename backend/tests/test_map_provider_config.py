from __future__ import annotations

import app.services.local_provider_config as provider_config
from app.services.poi_service import AmapPOIService


def test_map_provider_config_save_masks_and_persists_local_values(client, workspace_tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(provider_config, "CONFIG_PATH", workspace_tmp_path / "local_provider_config.json")

    response = client.post(
        "/api/v1/system/map-provider/config",
        json={
            "amap_api_key": "1234567890abcdef",
            "amap_proxy_key": "",
            "amap_proxy_base_url": "",
            "amap_js_key": "abcdef1234567890",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["backend_configured"] is True
    assert payload["frontend_configured"] is True
    assert payload["api_key_masked"] == "1234****cdef"
    assert payload["js_key_masked"] == "abcd****7890"
    assert "1234567890abcdef" not in str(payload)

    saved = provider_config.load_map_provider_config()
    assert saved.amap_api_key == "1234567890abcdef"
    assert saved.amap_js_key == "abcdef1234567890"

    runtime_policy_response = client.get("/api/v1/public/runtime-policy")
    assert runtime_policy_response.status_code == 200
    runtime_policy = runtime_policy_response.json()
    assert runtime_policy["provider_proxy_policy"]["amap_provider_mode"] == "local_client"
    assert runtime_policy["provider_proxy_policy"]["amap_js_key"] == "abcdef1234567890"
    assert runtime_policy["provider_proxy_policy"]["client_secrets_allowed"] is True


def test_map_provider_test_reports_missing_key(client, workspace_tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(provider_config, "CONFIG_PATH", workspace_tmp_path / "local_provider_config.json")

    response = client.post("/api/v1/system/map-provider/test", json={})

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["mode"] == "missing"
    assert "高德 Web 服务 Key" in payload["message"]


def test_map_provider_test_rejects_invalid_upstream_key(client, workspace_tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(provider_config, "CONFIG_PATH", workspace_tmp_path / "local_provider_config.json")

    def fake_request_json_with_retries(self, *, url, params, channel_name):
        return {"status": "0", "info": "INVALID_USER_KEY", "infocode": "10001"}

    monkeypatch.setattr(AmapPOIService, "_request_json_with_retries", fake_request_json_with_retries)

    response = client.post("/api/v1/system/map-provider/test", json={"amap_api_key": "bad-key"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["mode"] == "error"
    assert "地图密钥无效" in payload["message"]
