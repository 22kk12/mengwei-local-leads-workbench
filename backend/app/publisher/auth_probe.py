from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


AuthProbeStatus = Literal["connected", "login_failed", "check_timeout"]


@dataclass(frozen=True)
class AuthProbeResult:
    status: AuthProbeStatus
    reason: str = ""

    @property
    def is_connected(self) -> bool:
        return self.status == "connected"

    @property
    def is_conclusive_failure(self) -> bool:
        return self.status == "login_failed"

    @property
    def is_timeout(self) -> bool:
        return self.status == "check_timeout"

    @classmethod
    def connected(cls, reason: str = "Browser session is authenticated") -> "AuthProbeResult":
        return cls(status="connected", reason=reason)

    @classmethod
    def login_failed(cls, reason: str = "Login page was detected") -> "AuthProbeResult":
        return cls(status="login_failed", reason=reason)

    @classmethod
    def check_timeout(cls, reason: str = "Auth probe timed out") -> "AuthProbeResult":
        return cls(status="check_timeout", reason=reason)
