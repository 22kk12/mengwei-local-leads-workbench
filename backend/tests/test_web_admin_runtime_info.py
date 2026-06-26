from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.admin_auth import require_admin_api
from app.core.config import Settings
from app.web_admin import router as web_admin_router


def test_admin_runtime_info_exposes_env_label_and_database_url() -> None:
    app = FastAPI()
    app.include_router(web_admin_router)
    app.dependency_overrides[require_admin_api] = lambda: {"username": "admin"}
    app.dependency_overrides[Settings] = lambda: Settings()

    runtime_settings = Settings(
        database_url="sqlite:///./data/test-package.db",
        runtime_env_key="test",
        runtime_env_label="测试环境",
        runtime_dir="C:/runtime/test",
    )
    app.dependency_overrides[require_admin_api] = lambda: {"username": "admin"}

    from app.core.config import get_settings

    app.dependency_overrides[get_settings] = lambda: runtime_settings

    with TestClient(app) as client:
        response = client.get("/admin/runtime-info")

    assert response.status_code == 200
    payload = response.json()
    assert payload["env_key"] == "test"
    assert payload["env_label"] == "测试环境"
    assert payload["database_url"] == "sqlite:///./data/test-package.db"
    assert payload["runtime_dir"] == "C:/runtime/test"
