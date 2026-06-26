from __future__ import annotations

from collections.abc import Generator
import shutil
import uuid
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.admin_auth import require_admin_api
from app.api.router import api_router
from app.db.base import Base
from app.db.session import build_engine, get_db


@pytest.fixture()
def workspace_tmp_path() -> Generator[Path, None, None]:
    base_dir = Path(__file__).resolve().parent.parent / "test-artifacts"
    base_dir.mkdir(exist_ok=True)
    temp_dir = base_dir / uuid.uuid4().hex
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        yield temp_dir
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture()
def client(workspace_tmp_path: Path) -> Generator[TestClient, None, None]:
    database_url = f"sqlite:///{(workspace_tmp_path / 'test.db').as_posix()}"
    engine = build_engine(database_url, sql_echo=False)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    Base.metadata.create_all(engine)

    app = FastAPI()
    app.include_router(api_router, prefix="/api")

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin_api] = lambda: {"username": "admin"}
    app.state.testing_session_factory = TestingSessionLocal

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()
