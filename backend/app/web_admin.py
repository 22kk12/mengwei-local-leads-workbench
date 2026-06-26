from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from app.admin_auth import (
    is_admin_authenticated,
    login_admin_session,
    logout_admin_session,
    require_admin_api,
    verify_admin_credentials,
)
from app.core.config import Settings, get_settings

router = APIRouter(tags=["web-admin"])

ADMIN_TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "license_admin.html"
ADMIN_LOGIN_TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "admin_login.html"


@router.get("/admin", include_in_schema=False, response_model=None)
def admin_root(request: Request, settings: Settings = Depends(get_settings)):
    target = "/admin/licenses" if is_admin_authenticated(request, settings) else "/admin/login"
    return RedirectResponse(url=target, status_code=307)


@router.get("/admin/licenses", include_in_schema=False)
def license_admin_page(
    _: dict = Depends(require_admin_api),
) -> FileResponse:
    return FileResponse(ADMIN_TEMPLATE_PATH)


@router.get("/admin/generator", include_in_schema=False)
def license_generator_page(
    _: dict = Depends(require_admin_api),
) -> FileResponse:
    return FileResponse(ADMIN_TEMPLATE_PATH)


@router.get("/admin/login", include_in_schema=False, response_model=None)
def admin_login_page(request: Request, settings: Settings = Depends(get_settings)):
    if is_admin_authenticated(request, settings):
        return RedirectResponse(url="/admin/licenses", status_code=307)
    return FileResponse(ADMIN_LOGIN_TEMPLATE_PATH)


@router.post("/admin/login", include_in_schema=False)
async def admin_login(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    try:
        payload = await request.json()
    except Exception:  # noqa: BLE001
        payload = {}

    username = str(payload.get("username") or "").strip()
    password = str(payload.get("password") or "")
    if not verify_admin_credentials(username, password, settings):
        return JSONResponse(
            status_code=401,
            content={"detail": "后台账号或密码错误"},
        )

    response = JSONResponse({"ok": True, "username": settings.admin_web_username, "redirect": "/admin/licenses"})
    login_admin_session(response, settings.admin_web_username, settings)
    return response


@router.post("/admin/logout", include_in_schema=False)
def admin_logout(request: Request) -> JSONResponse:
    response = JSONResponse({"ok": True, "redirect": "/admin/login"})
    logout_admin_session(response)
    return response


@router.get("/admin/runtime-info", include_in_schema=False)
def admin_runtime_info(
    _: dict = Depends(require_admin_api),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    if settings.build_profile == "prod":
        version_type = "正式版"
    elif settings.build_profile == "staging":
        version_type = "预发布版"
    else:
        version_type = "测试版"
    return JSONResponse(
        {
            "version_type": version_type,
            "environment_type": settings.runtime_env_key,
            "environment_label": settings.runtime_env_label,
            "auth_mode": settings.license_auth_mode,
            "authorization_status": "正式授权" if settings.license_auth_mode == "remote" else "本地授权",
            "build_profile": settings.build_profile,
            "env_key": settings.runtime_env_key,
            "env_label": settings.runtime_env_label,
            "database_url": settings.database_url,
            "runtime_dir": settings.runtime_dir,
        }
    )
