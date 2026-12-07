"""Optional offline document -> PDF conversion through LibreOffice (soffice), used to count pages of
Office/OpenDocument/RTF/text files. LAN-only friendly: no network access is needed (NFR-6).

Snap-packaged LibreOffice is sandboxed and cannot touch /tmp, so working files live under
`temp_dir` (default: <UPLOAD_PATH>/convert_tmp, i.e. inside the project/home), never the system temp.

Hardening: fresh temp directory and LibreOffice profile per conversion, fixed file names (customer
names never touch the filesystem), hard timeout with the whole process group killed, bounded
concurrency and a cap on output size. Runs in a worker thread so it works with any event loop."""
import asyncio
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

POSIX = os.name == "posix"


class ConversionError(Exception):
    pass


class DocumentConverter:
    def __init__(self, soffice_path: str | None, timeout: int = 60, max_concurrent: int = 2,
                 max_output_bytes: int = 200 * 1024 * 1024, temp_dir: Path | None = None) -> None:
        self.path, self.timeout, self.max_output_bytes = soffice_path, timeout, max_output_bytes
        self.temp_dir = Path(temp_dir) if temp_dir else None
        self._sem = asyncio.Semaphore(max(1, max_concurrent))

    @property
    def available(self) -> bool:
        return bool(self.path)

    async def to_pdf(self, data: bytes, ext: str) -> bytes:
        if not self.path:
            raise ConversionError("No converter is installed.")
        async with self._sem:
            return await asyncio.to_thread(self._convert, data, ext)

    async def self_test(self) -> str | None:
        """Converts a tiny file. Returns None if conversion works, else a reason."""
        if not self.path:
            return None
        try:
            pdf = await self.to_pdf(b"printshop self test\n", "txt")
        except ConversionError as exc:
            return str(exc)
        return None if pdf.startswith(b"%PDF") else "Converter output is not a PDF."

    def purge_stale(self, max_age_seconds: int = 3600) -> int:
        """Removes working folders left behind by a crash."""
        if not self.temp_dir or not self.temp_dir.is_dir():
            return 0
        removed, now = 0, time.time()
        for d in self.temp_dir.glob("printshop_conv_*"):
            if d.is_dir() and now - d.stat().st_mtime > max_age_seconds:
                shutil.rmtree(d, ignore_errors=True)
                removed += 1
        return removed

    def _convert(self, data: bytes, ext: str) -> bytes:
        if self.temp_dir:
            self.temp_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix="printshop_conv_", dir=self.temp_dir) as tmp:
            root = Path(tmp)
            src, out = root / f"input.{ext}", root / "out"
            out.mkdir()
            src.write_bytes(data)
            cmd = [self.path, f"-env:UserInstallation={(root / 'profile').as_uri()}", "--headless", "--norestore",
                   "--nolockcheck", "--convert-to", "pdf", "--outdir", str(out), str(src)]
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE, start_new_session=POSIX)
            try:
                _, err = proc.communicate(timeout=self.timeout)
            except subprocess.TimeoutExpired:
                self._kill(proc)
                raise ConversionError("Conversion timed out.")
            if proc.returncode != 0:
                hint = (err or b"").decode(errors="replace").strip()[-300:]
                raise ConversionError(f"Converter exited with status {proc.returncode}. {hint}".strip())
            pdf = out / "input.pdf"
            if not pdf.is_file():
                raise ConversionError("Converter produced no output.")
            if pdf.stat().st_size > self.max_output_bytes:
                raise ConversionError("Converted output is too large.")
            return pdf.read_bytes()

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        try:
            if POSIX:
                os.killpg(proc.pid, signal.SIGKILL)  # soffice spawns soffice.bin; kill the group
            else:
                proc.kill()
        except ProcessLookupError:
            pass
        proc.communicate()  # reap and close the pipe


def build_converter(settings) -> DocumentConverter:
    path = None
    if settings.CONVERTER_ENABLED:
        path = settings.SOFFICE_PATH or shutil.which("soffice") or shutil.which("libreoffice")
    return DocumentConverter(path, settings.CONVERT_TIMEOUT_SECONDS, settings.CONVERT_MAX_CONCURRENT,
                             temp_dir=settings.CONVERT_TEMP_PATH)
