from __future__ import annotations

from app.core.config import Settings


def test_admin_web_enabled_can_be_disabled(monkeypatch) -> None:
    monkeypatch.setenv("ADMIN_WEB_ENABLED", "false")
    assert Settings().admin_web_enabled is False


def test_admin_web_enabled_defaults_to_disabled(monkeypatch) -> None:
    monkeypatch.delenv("ADMIN_WEB_ENABLED", raising=False)
    assert Settings().admin_web_enabled is False
