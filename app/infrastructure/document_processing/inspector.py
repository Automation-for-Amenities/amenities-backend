"""Offline content sniffing and page counting (FR-1, FR-12.5, SRS 2.5 page-count assumption)."""
import io
import zipfile

from pypdf import PdfReader


def detect_type(data: bytes) -> str | None:
    """Detect by content (never by file name). Returns pdf | jpg | png | docx | None."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            return None
        if "[Content_Types].xml" in names and "word/document.xml" in names:
            return "docx"
    return None


def count_pages(data: bytes, file_type: str) -> int | None:
    """None means 'cannot be determined locally' (DOCX without a converter): the customer
    confirms the count and staff verify it. Raises ValueError for unreadable files."""
    if file_type in ("jpg", "png"):
        return 1
    if file_type == "pdf":
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ValueError("Password-protected PDFs are not supported.")
            n = len(reader.pages)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("The PDF could not be read.") from exc
        if n < 1:
            raise ValueError("The PDF has no pages.")
        return n
    return None
