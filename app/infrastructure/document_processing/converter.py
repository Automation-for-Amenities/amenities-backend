from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import tempfile
import time
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageSequence
from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

POSIX = os.name == "posix"

# Explicitly supported formats.
SUPPORTED_EXTENSIONS = {
    "pdf",
    "jpg",
    "jpeg",
    "png",
    "tif",
    "tiff",
    "txt",
    "docx",
    "xlsx",
    "pptx",
    "rtf",
    "odt",
}


class ConversionError(Exception):
    """Raised when document conversion fails."""


class DocumentConverter:
    def __init__(
        self,
        soffice_path: str | None,
        timeout: int = 60,
        max_concurrent: int = 2,
        max_input_bytes: int = 50 * 1024 * 1024,
        max_output_bytes: int = 200 * 1024 * 1024,
        temp_dir: Path | None = None,
    ) -> None:

        self.path = soffice_path
        self.timeout = timeout
        self.max_input_bytes = max_input_bytes
        self.max_output_bytes = max_output_bytes
        self.temp_dir = Path(temp_dir) if temp_dir else None

        self._sem = asyncio.Semaphore(max(1, max_concurrent))

    @property
    def available(self) -> bool:
        return bool(self.path)

    async def to_pdf(self, data: bytes, ext: str) -> bytes:
        """Convert an uploaded document into PDF."""

        ext = ext.lower().lstrip(".")

        if ext not in SUPPORTED_EXTENSIONS:
            raise ConversionError(f"Unsupported format: {ext}")

        if not data:
            raise ConversionError("Empty document.")

        if len(data) > self.max_input_bytes:
            raise ConversionError("Input file is too large.")

        async with self._sem:
            return await asyncio.to_thread(
                self._convert,
                data,
                ext,
            )

    def _convert(self, data: bytes, ext: str) -> bytes:
        """Run primary converter, then LibreOffice fallback."""

        try:
            pdf = self._convert_primary(data, ext)
            return self._validate_pdf(pdf)

        except Exception as primary_error:
            if ext == "pdf":
                raise ConversionError(
                    f"Invalid PDF: {primary_error}"
                ) from primary_error

            if not self.path:
                raise ConversionError(
                    f"Primary conversion failed: {primary_error}"
                ) from primary_error

            try:
                pdf = self._convert_libreoffice(data, ext)
                return self._validate_pdf(pdf)

            except Exception as fallback_error:
                raise ConversionError(
                    "Document conversion failed. "
                    f"Primary: {primary_error}. "
                    f"LibreOffice: {fallback_error}"
                ) from fallback_error

    def _convert_primary(self, data: bytes, ext: str) -> bytes:

        if ext == "pdf":
            return self._validate_pdf(data)

        if ext in {"jpg", "jpeg", "png", "tif", "tiff"}:
            return self._convert_image(data)

        if ext == "txt":
            return self._convert_text(data)

        if ext == "docx":
            return self._convert_docx(data)

        if ext == "xlsx":
            return self._convert_xlsx(data)

        if ext == "pptx":
            return self._convert_pptx(data)

        if ext == "rtf":
            return self._convert_rtf(data)

        if ext == "odt":
            return self._convert_odt(data)

        raise ConversionError(f"No converter for {ext}")

    # ---------------------------------------------------------
    # PDF validation
    # ---------------------------------------------------------

    def _validate_pdf(self, data: bytes) -> bytes:

        if not data.startswith(b"%PDF"):
            raise ConversionError("Output is not a PDF.")

        if len(data) > self.max_output_bytes:
            raise ConversionError("Converted PDF is too large.")

        try:
            reader = PdfReader(BytesIO(data), strict=True)

            if reader.is_encrypted:
                raise ConversionError("Encrypted PDFs are not supported.")

            if len(reader.pages) == 0:
                raise ConversionError("PDF contains no pages.")

        except ConversionError:
            raise

        except Exception as exc:
            raise ConversionError(f"Invalid PDF document: {exc}") from exc

        return data

    # ---------------------------------------------------------
    # Image conversion
    # ---------------------------------------------------------

    def _convert_image(self, data: bytes) -> bytes:

        output = BytesIO()

        try:
            with Image.open(BytesIO(data)) as image:
                # Avoid decompression-bomb warnings becoming
                # silently accepted uploads.
                if getattr(image, "n_frames", 1) > 100:
                    raise ConversionError("Too many image frames.")

                frames = []

                for frame in ImageSequence.Iterator(image):
                    frame = frame.convert("RGB")
                    frames.append(frame.copy())

                if not frames:
                    raise ConversionError("Empty image.")

                frames[0].save(
                    output,
                    format="PDF",
                    save_all=True,
                    append_images=frames[1:],
                    resolution=150,
                )

        except ConversionError:
            raise

        except Exception as exc:
            raise ConversionError(f"Image conversion failed: {exc}") from exc

        return output.getvalue()

    # ---------------------------------------------------------
    # ReportLab document generation
    # ---------------------------------------------------------

    def _create_pdf(self, elements: list) -> bytes:

        output = BytesIO()

        document = SimpleDocTemplate(
            output,
            pagesize=A4,
            rightMargin=20 * mm,
            leftMargin=20 * mm,
            topMargin=20 * mm,
            bottomMargin=20 * mm,
        )

        document.build(elements)

        return output.getvalue()

    def _convert_text(self, data: bytes) -> bytes:

        from reportlab.platypus import Preformatted

        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = data.decode("utf-8", errors="replace")

        styles = getSampleStyleSheet()

        elements = [
            Preformatted(
                content,
                styles["Code"],
                maxLineLength=100,
            )
        ]

        return self._create_pdf(elements)

    # ---------------------------------------------------------
    # DOCX
    # ---------------------------------------------------------

    def _convert_docx(self, data: bytes) -> bytes:

        from docx import Document

        document = Document(BytesIO(data))
        styles = getSampleStyleSheet()

        elements = []

        for paragraph in document.paragraphs:
            text = paragraph.text.strip()

            if not text:
                elements.append(Spacer(1, 5))
                continue

            style = (
                styles["Heading2"]
                if (paragraph.style.name.startswith("Heading"))
                else styles["BodyText"]
            )

            elements.append(Paragraph(text, style))

        for table in document.tables:
            rows = []

            for row in table.rows:
                rows.append(
                    [
                        Paragraph(
                            cell.text or " ",
                            styles["BodyText"],
                        )
                        for cell in row.cells
                    ]
                )

            if rows:
                pdf_table = Table(rows, repeatRows=1)

                pdf_table.setStyle(
                    TableStyle(
                        [
                            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                            ("LEFTPADDING", (0, 0), (-1, -1), 5),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                        ]
                    )
                )

                elements.extend([Spacer(1, 10), pdf_table])

        return self._create_pdf(elements)

    # ---------------------------------------------------------
    # XLSX
    # ---------------------------------------------------------

    def _convert_xlsx(self, data: bytes) -> bytes:

        from openpyxl import load_workbook

        workbook = load_workbook(
            BytesIO(data),
            read_only=True,
            data_only=True,
        )

        styles = getSampleStyleSheet()
        elements = []

        try:
            for sheet in workbook.worksheets:
                elements.append(Paragraph(sheet.title, styles["Heading1"]))

                rows = []

                for row in sheet.iter_rows(values_only=True):
                    values = [str(value) if value is not None else "" for value in row]

                    if any(values):
                        rows.append(
                            [
                                Paragraph(
                                    value.replace("&", "&amp;").replace("<", "&lt;"),
                                    styles["BodyText"],
                                )
                                for value in values
                            ]
                        )

                if rows:
                    table = Table(rows, repeatRows=1)

                    table.setStyle(
                        TableStyle(
                            [
                                ("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                            ]
                        )
                    )

                    elements.append(table)

                elements.append(PageBreak())

        finally:
            workbook.close()

        if elements and isinstance(elements[-1], PageBreak):
            elements.pop()

        return self._create_pdf(elements)

    # ---------------------------------------------------------
    # PPTX
    # ---------------------------------------------------------

    def _convert_pptx(self, data: bytes) -> bytes:

        from pptx import Presentation

        presentation = Presentation(BytesIO(data))
        styles = getSampleStyleSheet()

        elements = []

        for index, slide in enumerate(presentation.slides):
            elements.append(
                Paragraph(
                    f"Slide {index + 1}",
                    styles["Heading1"],
                )
            )

            for shape in slide.shapes:
                if shape.has_text_frame:
                    for paragraph in shape.text_frame.paragraphs:
                        text = paragraph.text.strip()

                        if text:
                            elements.append(Paragraph(text, styles["BodyText"]))

                if shape.has_table:
                    for row in shape.table.rows:
                        elements.append(
                            Paragraph(
                                " | ".join(cell.text for cell in row.cells),
                                styles["BodyText"],
                            )
                        )

            elements.append(PageBreak())

        if elements and isinstance(elements[-1], PageBreak):
            elements.pop()

        return self._create_pdf(elements)

    # ---------------------------------------------------------
    # RTF
    # ---------------------------------------------------------

    def _convert_rtf(self, data: bytes) -> bytes:

        from striprtf.striprtf import rtf_to_text

        try:
            text = rtf_to_text(data.decode("utf-8", errors="replace"))
        except Exception as exc:
            raise ConversionError(f"RTF extraction failed: {exc}") from exc

        return self._convert_text(text.encode("utf-8"))

    # ---------------------------------------------------------
    # ODT
    # ---------------------------------------------------------

    def _convert_odt(self, data: bytes) -> bytes:

        from odf import teletype
        from odf.opendocument import load
        from odf.text import H, P

        with tempfile.NamedTemporaryFile(suffix=".odt") as temp:
            temp.write(data)
            temp.flush()

            document = load(temp.name)

        styles = getSampleStyleSheet()
        elements = []

        for node in document.getElementsByType(H):
            elements.append(
                Paragraph(
                    teletype.extractText(node),
                    styles["Heading2"],
                )
            )

        for node in document.getElementsByType(P):
            elements.append(
                Paragraph(
                    teletype.extractText(node),
                    styles["BodyText"],
                )
            )

        return self._create_pdf(elements)

    # ---------------------------------------------------------
    # LibreOffice fallback
    # ---------------------------------------------------------

    def _convert_libreoffice(self, data: bytes, ext: str) -> bytes:

        if not self.path:
            raise ConversionError("LibreOffice is unavailable.")

        if self.temp_dir:
            self.temp_dir.mkdir(
                parents=True,
                exist_ok=True,
                mode=0o700,
            )

        with tempfile.TemporaryDirectory(
            prefix="printshop_conv_",
            dir=self.temp_dir,
        ) as tmp:
            root = Path(tmp)
            source = root / f"input.{ext}"
            output = root / "out"
            output.mkdir()

            source.write_bytes(data)

            cmd = [
                self.path,
                f"-env:UserInstallation={(root / 'profile').as_uri()}",
                "--headless",
                "--norestore",
                "--nolockcheck",
                "--convert-to",
                "pdf",
                "--outdir",
                str(output),
                str(source),
            ]

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=POSIX,
            )

            try:
                _, error = proc.communicate(timeout=self.timeout)

            except subprocess.TimeoutExpired:
                self._kill(proc)
                raise ConversionError("LibreOffice timed out.")

            if proc.returncode != 0:
                hint = (error or b"").decode(errors="replace").strip()[-300:]

                raise ConversionError(
                    f"LibreOffice exited with status {proc.returncode}: {hint}"
                )

            pdf_path = output / "input.pdf"

            if not pdf_path.is_file():
                raise ConversionError("LibreOffice produced no PDF.")

            if pdf_path.stat().st_size > self.max_output_bytes:
                raise ConversionError("Converted PDF is too large.")

            return pdf_path.read_bytes()

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:

        try:
            if POSIX:
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()

        except ProcessLookupError:
            pass

        proc.communicate()

    # ---------------------------------------------------------
    # Health check
    # ---------------------------------------------------------

    async def self_test(self) -> str | None:

        try:
            pdf = await self.to_pdf(
                b"PrintShop conversion test",
                "txt",
            )

            self._validate_pdf(pdf)

            return None

        except Exception as exc:
            return str(exc)

    # ---------------------------------------------------------
    # Temporary file cleanup
    # ---------------------------------------------------------

    def purge_stale(self, max_age_seconds: int = 3600) -> int:

        if not self.temp_dir or not self.temp_dir.is_dir():
            return 0

        removed = 0
        now = time.time()

        for directory in self.temp_dir.glob("printshop_conv_*"):
            try:
                if (
                    directory.is_dir()
                    and now - directory.stat().st_mtime > max_age_seconds
                ):
                    shutil.rmtree(directory)
                    removed += 1

            except OSError:
                continue

        return removed


def build_converter(settings) -> DocumentConverter:

    path = None

    if settings.CONVERTER_ENABLED:
        path = (
            settings.SOFFICE_PATH
            or shutil.which("soffice")
            or shutil.which("libreoffice")
        )

    return DocumentConverter(
        soffice_path=path,
        timeout=settings.CONVERT_TIMEOUT_SECONDS,
        max_concurrent=settings.CONVERT_MAX_CONCURRENT,
        max_input_bytes=settings.CONVERT_MAX_INPUT_BYTES,
        max_output_bytes=settings.CONVERT_MAX_OUTPUT_BYTES,
        temp_dir=settings.CONVERT_TEMP_PATH,
    )
