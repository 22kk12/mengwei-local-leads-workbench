from __future__ import annotations

import json
from pathlib import Path

from app.core.config import DATA_DIR
from app.schemas.system import DispatchRulePayload


class DispatchRuleStore:
    """Persist global scheduler rules in a lightweight local JSON file."""

    def __init__(self, file_path: Path | None = None) -> None:
        self.file_path = file_path or (DATA_DIR / "dispatch_rules.json")
        self.file_path.parent.mkdir(parents=True, exist_ok=True)

    def load(self) -> DispatchRulePayload:
        if not self.file_path.exists():
            return DispatchRulePayload()
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return DispatchRulePayload()
        return DispatchRulePayload(**payload)

    def save(self, payload: DispatchRulePayload) -> DispatchRulePayload:
        self.file_path.write_text(payload.model_dump_json(indent=2), encoding="utf-8")
        return payload


dispatch_rule_store = DispatchRuleStore()
