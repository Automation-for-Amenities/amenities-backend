"""No-op print executor for API-only hosts and tests.

Used when PRINT_BACKEND=none or optional print packages are absent.
"""
from __future__ import annotations

from pathlib import Path

from app.domains.printing.ports import SubmitResult


class NoneExecutor:
    @property
    def backend_name(self) -> str:
        return "none"

    def submit(
        self,
        *,
        queue: str,
        file_path: Path,
        title: str,
        options: dict[str, str],
        copies: int = 1,
    ) -> SubmitResult:
        raise RuntimeError(
            "No print backend configured (PRINT_BACKEND=none or packages missing). "
            "Install pycups on a Linux worker or pywin32 on a Windows worker."
        )

    def job_state(self, job_ref: str) -> str | None:
        return None


class NoneSettingsMapper:
    def to_options(self, settings: dict) -> dict[str, str]:
        return {}
