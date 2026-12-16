"""CUPS print executor: pycups primary, lp/lpr CLI fallback.

Implements domain ports.PrintExecutor + SettingsMapper.
Used only by the Print Worker process on CUPS hosts (FR-3, FR-12.9, NFR-3).

pycups is optional — install only on the Linux/macOS print-host worker:
  pip install pycups
Without pycups, lp/lpr CLI is used when present on PATH.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

from app.domains.printing.ports import SubmitResult

log = logging.getLogger(__name__)

try:
    import cups  # type: ignore

    _HAS_PYCUPS = True
except ImportError:  # pragma: no cover
    cups = None  # type: ignore
    _HAS_PYCUPS = False


class CupsBackendError(Exception):
    """Raised when both pycups and CLI submission fail."""


def settings_to_cups_options(settings: dict[str, Any]) -> dict[str, str]:
    """Map Print Settings (applied subset) to IPP/CUPS option names."""
    opts: dict[str, str] = {}
    copies = settings.get("copies")
    if copies is not None:
        opts["copies"] = str(int(copies))

    colour = settings.get("colour_mode")
    if colour == "bw":
        opts["print-color-mode"] = "monochrome"
    elif colour == "colour":
        opts["print-color-mode"] = "color"

    sides = settings.get("sides")
    if sides == "single":
        opts["sides"] = "one-sided"
    elif sides == "double_long_edge":
        opts["sides"] = "two-sided-long-edge"
    elif sides == "double_short_edge":
        opts["sides"] = "two-sided-short-edge"

    paper = settings.get("paper_size")
    if paper:
        opts["media"] = str(paper).upper()

    orientation = settings.get("orientation")
    if orientation == "portrait":
        opts["orientation-requested"] = "3"
    elif orientation == "landscape":
        opts["orientation-requested"] = "4"

    page_range = settings.get("page_range")
    if page_range and page_range != "all":
        opts["page-ranges"] = str(page_range).replace(" ", "")

    nup = settings.get("pages_per_sheet")
    if nup and int(nup) > 1:
        opts["number-up"] = str(int(nup))

    finishing = settings.get("finishing")
    if finishing == "staple":
        opts["finishings"] = "4"

    return opts


class CupsSettingsMapper:
    """SettingsMapper adapter for CUPS/IPP option names."""

    def to_options(self, settings: dict[str, Any]) -> dict[str, str]:
        return settings_to_cups_options(settings)


def _options_to_lp_args(options: dict[str, str]) -> list[str]:
    args: list[str] = []
    for k, v in options.items():
        args.extend(["-o", f"{k}={v}"])
    return args


def _parse_lp_job_id(output: str) -> str | None:
    for part in output.replace("(", " ").split():
        if "-" in part and part.rsplit("-", 1)[-1].isdigit():
            return part.strip()
    return None


class CupsBackend:
    """PrintExecutor: prefer pycups, fall back to `lp` then `lpr`."""

    def __init__(self, server: str | None = None) -> None:
        self.server = server
        self._conn = None
        if _HAS_PYCUPS:
            try:
                if server:
                    cups.setServer(server)  # type: ignore[attr-defined]
                self._conn = cups.Connection()  # type: ignore[attr-defined]
                log.info("pycups connected (server=%s)", server or "local")
            except Exception as exc:  # pragma: no cover
                log.warning("pycups Connection failed (%s); will use CLI fallback", exc)
                self._conn = None

    @property
    def backend_name(self) -> str:
        if self._conn is not None:
            return "pycups"
        if shutil.which("lp"):
            return "lp"
        if shutil.which("lpr"):
            return "lpr"
        return "none"

    def list_queues(self) -> list[str]:
        """Queue names only (backward compatible)."""
        return [q.name for q in self.list_live_queues()]

    def list_live_queues(self) -> list[dict]:
        """Return [{name, state}] for CUPS queues. state: online|offline|error|unknown.

        pycups printer-state: 3 idle, 4 processing → online; 5 stopped → error.
        CLI: lpstat -a = accepting (online); absent → offline.
        """
        if self._conn is not None:
            try:
                printers = self._conn.getPrinters()
                out: list[dict] = []
                for name, attrs in printers.items():
                    state_code = int(attrs.get("printer-state", 0) or 0)
                    if state_code in (3, 4):  # idle, processing
                        state = "online"
                    elif state_code == 5:  # stopped
                        state = "error"
                    else:
                        state = "unknown"
                    # Accepting jobs?
                    accepting = attrs.get("printer-is-accepting-jobs", True)
                    if accepting is False and state == "online":
                        state = "offline"
                    out.append({"name": name, "state": state})
                return out
            except Exception as exc:
                log.warning("getPrinters failed: %s", exc)

        return self._list_live_cli()

    def _list_live_cli(self) -> list[dict]:
        lpstat = shutil.which("lpstat")
        if not lpstat:
            return []
        accepting: set[str] = set()
        try:
            out = subprocess.check_output([lpstat, "-a"], text=True, timeout=5)
            for line in out.splitlines():
                if line.strip():
                    accepting.add(line.split()[0])
        except Exception:
            pass
        known: list[str] = []
        try:
            out = subprocess.check_output([lpstat, "-p"], text=True, timeout=5)
            for line in out.splitlines():
                # "printer Foo is idle" / "printer Foo disabled"
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "printer":
                    known.append(parts[1])
        except Exception:
            known = list(accepting)
        result: list[dict] = []
        for name in sorted(set(known) | accepting):
            if name in accepting:
                state = "online"
            else:
                state = "offline"
            result.append({"name": name, "state": state})
        return result

    def submit(
        self,
        *,
        queue: str,
        file_path: Path,
        title: str,
        options: dict[str, str],
        copies: int = 1,
    ) -> SubmitResult:
        if not file_path.is_file():
            raise CupsBackendError(f"Print file not found: {file_path}")

        if self._conn is not None:
            try:
                job_id = self._conn.printFile(
                    queue,
                    str(file_path),
                    title[:127] or "printshop",
                    options,
                )
                return SubmitResult(backend="pycups", job_ref=str(job_id), queue=queue)
            except Exception as exc:
                log.warning("pycups printFile failed (%s); trying CLI", exc)

        return self._submit_cli(
            queue=queue, file_path=file_path, title=title, options=options, copies=copies,
        )

    def _submit_cli(
        self,
        *,
        queue: str,
        file_path: Path,
        title: str,
        options: dict[str, str],
        copies: int,
    ) -> SubmitResult:
        lp = shutil.which("lp")
        if lp:
            cmd = [lp, "-d", queue, "-t", title[:127] or "printshop", "-n", str(max(1, copies))]
            cmd.extend(_options_to_lp_args(options))
            cmd.append(str(file_path))
            try:
                out = subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT, timeout=60)
                job_id = _parse_lp_job_id(out) or out.strip()[:64]
                return SubmitResult(backend="lp", job_ref=job_id, queue=queue)
            except subprocess.CalledProcessError as exc:
                log.warning("lp failed: %s", (exc.output or "")[-300:])
            except Exception as exc:
                log.warning("lp failed: %s", exc)

        lpr = shutil.which("lpr")
        if lpr:
            cmd = [lpr, "-P", queue, "-J", title[:127] or "printshop", f"-#{max(1, copies)}"]
            for k, v in options.items():
                cmd.extend(["-o", f"{k}={v}"])
            cmd.append(str(file_path))
            try:
                subprocess.check_call(cmd, timeout=60)
                return SubmitResult(backend="lpr", job_ref="lpr-submitted", queue=queue)
            except Exception as exc:
                log.warning("lpr failed: %s", exc)

        raise CupsBackendError(
            "No working CUPS backend (pycups / lp / lpr). Is cupsd running and the queue configured?"
        )

    def job_state(self, job_ref: str) -> str | None:
        if self._conn is None or not str(job_ref).isdigit():
            return None
        try:
            attrs = self._conn.getJobAttributes(int(job_ref))
            state = int(attrs.get("job-state", 0))
            if state == 9:
                return "completed"
            if state in (7, 8):
                return "cancelled"
            if state == 5:
                return "processing"
            if state in (3, 4, 6):
                return "pending"
            return "unknown"
        except Exception:
            return None
