from __future__ import annotations

import base64
import hashlib
import hmac
from typing import Any

from fastapi import Depends, HTTPException, Request, Response, status

from app.core.config import Settings, get_settings


ADMIN_SESSION_COOKIE = "mw_admin_session"
PBKDF2_ITERATIONS = 200_000


def _hash_password(password: str, salt: str) -> str:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERATIONS)
    return base64.b64encode(digest).decode("ascii")


def _sign_value(value: str, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).hexdigest()


def build_admin_session_token(username: str, settings: Settings | None = None) -> str:
    runtime_settings = settings or get_settings()
    if not runtime_settings.admin_web_session_secret:
        raise ValueError("ADMIN_WEB_SESSION_SECRET must be configured when admin web is enabled.")
    normalized_username = username.strip()
    signature = _sign_value(normalized_username, runtime_settings.admin_web_session_secret)
    return f"{normalized_username}.{signature}"


def parse_admin_session_token(token: str | None, settings: Settings | None = None) -> str | None:
    runtime_settings = settings or get_settings()
    if not runtime_settings.admin_web_session_secret:
        return None
    if not token or "." not in token:
        return None

    username, signature = token.rsplit(".", 1)
    expected_signature = _sign_value(username, runtime_settings.admin_web_session_secret)
    if not hmac.compare_digest(signature, expected_signature):
        return None
    return username.strip() or None


def verify_admin_credentials(username: str, password: str, settings: Settings | None = None) -> bool:
    runtime_settings = settings or get_settings()
    if not runtime_settings.admin_web_password_hash or not runtime_settings.admin_web_password_salt:
        return False
    normalized_username = username.strip()
    if normalized_username != runtime_settings.admin_web_username:
        return False

    submitted_hash = _hash_password(password, runtime_settings.admin_web_password_salt)
    return hmac.compare_digest(submitted_hash, runtime_settings.admin_web_password_hash)


def is_admin_authenticated(request: Request, settings: Settings | None = None) -> bool:
    runtime_settings = settings or get_settings()
    session_token = request.cookies.get(ADMIN_SESSION_COOKIE)
    session_user = parse_admin_session_token(session_token, runtime_settings)
    return bool(session_user and session_user == runtime_settings.admin_web_username)


def login_admin_session(response: Response, username: str, settings: Settings | None = None) -> None:
    runtime_settings = settings or get_settings()
    session_token = build_admin_session_token(username, runtime_settings)
    response.set_cookie(
        key=ADMIN_SESSION_COOKIE,
        value=session_token,
        httponly=True,
        samesite="lax",
        secure=False,
        max_age=60 * 60 * 12,
        path="/",
    )


def logout_admin_session(response: Response) -> None:
    response.delete_cookie(ADMIN_SESSION_COOKIE, path="/")


def require_admin_api(request: Request, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    if not is_admin_authenticated(request, settings):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="请先登录授权后台")
    return {"username": settings.admin_web_username}
