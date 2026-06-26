from __future__ import annotations

import importlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.session import build_engine, get_db


def test_auth_server_role_exposes_only_authorization_surface(monkeypatch, workspace_tmp_path) -> None:
    monkeypatch.setenv("MATRIX_SERVER_ROLE", "auth_server")

    import app.core.config as config_module
    import app.api.router as router_module

    config_module.get_settings.cache_clear()
    importlib.reload(router_module)

    engine = build_engine(f"sqlite:///{(workspace_tmp_path / 'auth-server-role.db').as_posix()}", sql_echo=False)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    app = FastAPI()
    app.include_router(router_module.api_router, prefix="/api")

    def override_get_db():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    try:
        with TestClient(app) as client:
            assert client.get("/api/v1/health").status_code == 200
            assert client.get("/api/v1/public/version-policy").status_code == 200
            assert client.get("/api/v1/fission/templates").status_code == 404
            assert client.get("/api/v1/social-accounts").status_code == 404
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()
        monkeypatch.delenv("MATRIX_SERVER_ROLE", raising=False)
        config_module.get_settings.cache_clear()
        importlib.reload(router_module)
