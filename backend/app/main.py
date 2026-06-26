from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.db.init_db import init_db
from app.runtime_lock import RuntimeFileLock
from app.runtime_control import service_runtime
from app.services.log_distributor import log_distributor
from app.web_admin import router as web_admin_router


settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    runtime_lock = RuntimeFileLock(settings.runtime_lock_path)
    runtime_lock.acquire()
    try:
        init_db()
        service_runtime.configure(settings=settings)
        await service_runtime.apply_startup()
        yield
    finally:
        try:
            await log_distributor.shutdown()
            await service_runtime.shutdown()
        finally:
            runtime_lock.release()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5187",
        "http://127.0.0.1:5187",
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router, prefix="/api")
if settings.admin_web_enabled:
    app.include_router(web_admin_router)


@app.get("/", summary="Root")
def read_root() -> dict[str, str]:
    return {"message": f"{settings.app_name} is running"}
