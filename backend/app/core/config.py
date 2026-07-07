from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from shutil import which

from pydantic import BaseModel, Field


BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT_DIR = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _read_env_text(name: str) -> str:
    return str(os.getenv(name, "") or "").strip().strip('"').strip("'")


def resolve_runtime_dir() -> Path:
    configured_runtime_dir = _read_env_text("MATRIX_RUNTIME_DIR")
    if configured_runtime_dir:
        return Path(configured_runtime_dir).expanduser()

    local_appdata_dir = Path(os.getenv("LOCALAPPDATA", str(PROJECT_ROOT_DIR / ".localappdata")))
    return local_appdata_dir / "matrix-local-workbench"


def resolve_build_profile() -> str:
    configured_profile = _read_env_text("MATRIX_BUILD_PROFILE")
    if configured_profile:
        return configured_profile.lower()

    runtime_env_key = (_read_env_text("MATRIX_ENV_KEY") or "live").lower()
    if runtime_env_key in {"prod", "production", "live"}:
        return "prod"
    if runtime_env_key in {"staging", "stage", "preprod"}:
        return "staging"
    return "test"


APP_RUNTIME_DIR = resolve_runtime_dir()
APP_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_RUNTIME_DIR = APP_RUNTIME_DIR / "media"
MEDIA_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
VIDEO_OUTPUT_DIR = MEDIA_RUNTIME_DIR / "videos"
VIDEO_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
VOICE_OUTPUT_DIR = MEDIA_RUNTIME_DIR / "voice"
VOICE_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_BROWSER_PROFILE_DIR = APP_RUNTIME_DIR / "browser_profiles"
PROJECT_BROWSER_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
PROJECT_LOG_DIR = APP_RUNTIME_DIR / "logs"
PROJECT_LOG_DIR.mkdir(parents=True, exist_ok=True)


def load_env_file(env_path: Path) -> None:
    """Load simple KEY=VALUE pairs from a local .env file without extra dependencies."""

    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip().lstrip("\ufeff")
        if not key or key in os.environ:
            continue

        os.environ[key] = value.strip().strip('"').strip("'")


load_env_file(PROJECT_ROOT_DIR / ".env")
load_env_file(BACKEND_DIR / ".env")


def resolve_ffmpeg_binary() -> str:
    configured_binary = os.getenv("FFMPEG_BINARY")
    if configured_binary:
        configured_binary = configured_binary.strip().strip('"').strip("'")
        configured_path = Path(configured_binary).expanduser()
        if configured_path.exists():
            return str(configured_path.resolve())
        resolved_binary = which(configured_binary)
        if resolved_binary:
            return resolved_binary

    candidates = [
        PROJECT_ROOT_DIR / "bin" / "ffmpeg.exe",
        PROJECT_ROOT_DIR / "bin" / "ffmpeg",
        PROJECT_ROOT_DIR / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
        PROJECT_ROOT_DIR / "tools" / "ffmpeg" / "bin" / "ffmpeg",
        BACKEND_DIR / "bin" / "ffmpeg.exe",
        BACKEND_DIR / "bin" / "ffmpeg",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    system_binary = which("ffmpeg")
    return system_binary or configured_binary or "ffmpeg"


def resolve_node_binary() -> str:
    configured_binary = os.getenv("NODE_BINARY")
    if configured_binary:
        configured_binary = configured_binary.strip().strip('"').strip("'")
        configured_path = Path(configured_binary).expanduser()
        if configured_path.exists():
            return str(configured_path.resolve())
        resolved_binary = which(configured_binary)
        if resolved_binary:
            return resolved_binary

    system_binary = which("node")
    return system_binary or configured_binary or "node"


class Settings(BaseModel):
    app_name: str = "梦未同城增长系统 API"
    app_version: str = "0.1.0"
    database_url: str = Field(
        default_factory=lambda: os.getenv(
            "DATABASE_URL",
            f"sqlite:///{(DATA_DIR / 'matrix_local_workbench.db').as_posix()}",
        )
    )
    sql_echo: bool = Field(default_factory=lambda: os.getenv("SQL_ECHO", "false").lower() == "true")
    ffmpeg_binary: str = Field(default_factory=resolve_ffmpeg_binary)
    node_binary: str = Field(default_factory=resolve_node_binary)
    video_output_dir: str = Field(default_factory=lambda: os.getenv("VIDEO_OUTPUT_DIR", str(VIDEO_OUTPUT_DIR)))
    voice_output_dir: str = Field(default_factory=lambda: os.getenv("VOICE_OUTPUT_DIR", str(VOICE_OUTPUT_DIR)))
    voice_clone_sidecar_binary: str = Field(default_factory=lambda: _read_env_text("VOICE_CLONE_SIDECAR_BINARY"))
    voice_clone_sidecar_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("VOICE_CLONE_SIDECAR_TIMEOUT_SECONDS", "120"))
    )
    hyperframes_worker_dir: str = Field(
        default_factory=lambda: os.getenv(
            "HYPERFRAMES_WORKER_DIR",
            str(PROJECT_ROOT_DIR / "renderers" / "hyperframes-worker"),
        )
    )
    scheduler_autostart: bool = Field(
        default_factory=lambda: os.getenv("SCHEDULER_AUTOSTART", "false").lower() == "true"
    )
    scheduler_poll_interval_seconds: float = Field(
        default_factory=lambda: float(os.getenv("SCHEDULER_POLL_INTERVAL_SECONDS", "10"))
    )
    scheduler_batch_size: int = Field(default_factory=lambda: int(os.getenv("SCHEDULER_BATCH_SIZE", "5")))
    monitor_autostart: bool = Field(
        default_factory=lambda: os.getenv("MONITOR_AUTOSTART", "false").lower() == "true"
    )
    monitor_interval_seconds: float = Field(
        default_factory=lambda: float(os.getenv("MONITOR_INTERVAL_SECONDS", "900"))
    )
    browser_profiles_dir: str = Field(
        default_factory=lambda: os.getenv("BROWSER_PROFILES_DIR", str(PROJECT_BROWSER_PROFILE_DIR))
    )
    runtime_lock_path: str = Field(
        default_factory=lambda: os.getenv("RUNTIME_LOCK_PATH", str(APP_RUNTIME_DIR / "backend.lock"))
    )
    browser_profile_auto_reset: bool = Field(
        default_factory=lambda: os.getenv("BROWSER_PROFILE_AUTO_RESET", "false").lower() == "true"
    )
    logs_dir: str = Field(default_factory=lambda: os.getenv("LOGS_DIR", str(PROJECT_LOG_DIR)))
    llm_api_key: str = Field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_base_url: str = Field(
        default_factory=lambda: os.getenv(
            "LLM_BASE_URL",
            "https://api.deepseek.com",
        )
    )
    llm_model_name: str = Field(default_factory=lambda: os.getenv("LLM_MODEL_NAME", "deepseek-v4-flash"))
    amap_api_key: str = Field(default_factory=lambda: os.getenv("AMAP_API_KEY", ""))
    amap_base_url: str = Field(
        default_factory=lambda: os.getenv(
            "AMAP_BASE_URL",
            "https://restapi.amap.com/v3/place/around",
        )
    )
    amap_proxy_key: str = Field(default_factory=lambda: os.getenv("AMAP_PROXY_KEY", ""))
    amap_proxy_base_url: str = Field(
        default_factory=lambda: os.getenv(
            "AMAP_PROXY_BASE_URL",
            "https://amap.bangban.cc/_AMapService",
        )
    )
    admin_web_username: str = Field(default_factory=lambda: os.getenv("ADMIN_WEB_USERNAME", "admin"))
    admin_web_password_hash: str = Field(
        default_factory=lambda: os.getenv("ADMIN_WEB_PASSWORD_HASH", "")
    )
    admin_web_password_salt: str = Field(
        default_factory=lambda: os.getenv("ADMIN_WEB_PASSWORD_SALT", "")
    )
    admin_web_session_secret: str = Field(
        default_factory=lambda: os.getenv("ADMIN_WEB_SESSION_SECRET", "")
    )
    admin_web_enabled: bool = Field(
        default_factory=lambda: os.getenv("ADMIN_WEB_ENABLED", "false").lower() == "true"
    )
    server_role: str = Field(
        default_factory=lambda: (_read_env_text("MATRIX_SERVER_ROLE") or "full").lower()
    )
    license_auth_mode: str = Field(
        default_factory=lambda: (_read_env_text("LICENSE_AUTH_MODE") or "local").lower()
    )
    license_server_base_url: str = Field(default_factory=lambda: _read_env_text("LICENSE_SERVER_BASE_URL"))
    license_server_timeout_seconds: float = Field(
        default_factory=lambda: float(os.getenv("LICENSE_SERVER_TIMEOUT_SECONDS", "8"))
    )
    runtime_env_key: str = Field(default_factory=lambda: _read_env_text("MATRIX_ENV_KEY") or "live")
    runtime_env_label: str = Field(default_factory=lambda: _read_env_text("MATRIX_ENV_LABEL") or "真实环境")
    build_profile: str = Field(default_factory=resolve_build_profile)
    runtime_dir: str = Field(default_factory=lambda: str(APP_RUNTIME_DIR))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
