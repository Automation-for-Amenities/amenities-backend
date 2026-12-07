"""Offline content sniffing, safety checks and page counting for uploads (FR-1, FR-12.5, NFR-3,
SRS 2.5 page-count assumption). Types are detected from content only, never from the file name."""
import codecs
import io
import re
import zipfile

from pypdf import PdfReader

IMAGE_TYPES = {"jpg", "png", "gif", "bmp", "webp"}
OOXML_TYPES = {"docx", "xlsx", "pptx"}
ODF_TYPES = {"odt", "ods", "odp"}
OLE_TYPES = {"doc", "xls", "ppt"}
ZIP_TYPES = OOXML_TYPES | ODF_TYPES
# Types whose page count needs rendering: converted locally when LibreOffice is present,
# otherwise confirmed by the customer and verified by staff.
CONVERTIBLE = ZIP_TYPES | OLE_TYPES | {"rtf", "txt"}
SUPPORTED_TYPES = {"pdf"} | IMAGE_TYPES | CONVERTIBLE

MAX_ZIP_ENTRIES = 5000
MAX_UNCOMPRESSED_BYTES = 300 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ODF_MIME = {b"application/vnd.oasis.opendocument.text": "odt",
             b"application/vnd.oasis.opendocument.spreadsheet": "ods",
             b"application/vnd.oasis.opendocument.presentation": "odp"}


def _u16(s: str) -> bytes:
    return s.encode("utf-16-le")


def detect_type(data: bytes) -> str | None:
    """Returns one of SUPPORTED_TYPES, the pseudo-type 'encrypted', or None if unrecognised."""
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:2] == b"BM" and len(data) > 26 and data[6:10] == b"\x00\x00\x00\x00":
        return "bmp"
    if data.startswith(b"PK\x03\x04"):
        return _detect_zip(data)
    if data.startswith(OLE_MAGIC):
        return _detect_ole(data)
    if data.startswith(b"{\\rtf"):
        return "rtf"
    if _looks_like_text(data):
        return "txt"
    return None


def _detect_zip(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = set(z.namelist())
            if "[Content_Types].xml" in names:
                for marker, t in (("word/document.xml", "docx"), ("xl/workbook.xml", "xlsx"),
                                  ("ppt/presentation.xml", "pptx")):
                    if marker in names:
                        return t
            if "mimetype" in names:
                with z.open("mimetype") as fh:
                    return _ODF_MIME.get(fh.read(100).strip())
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
        return None
    return None


def _detect_ole(data: bytes) -> str | None:
    if _u16("EncryptedPackage") in data:  # password-protected Office file
        return "encrypted"
    if _u16("WordDocument") in data:
        return "doc"
    if _u16("Workbook") in data or _u16("Book") in data:
        return "xls"
    if _u16("PowerPoint Document") in data:
        return "ppt"
    return None


def _looks_like_text(data: bytes) -> bool:
    sample = data[:65536]
    if not sample or b"\x00" in sample:
        return False
    try:
        codecs.getincrementaldecoder("utf-8")().decode(sample, final=False)
    except UnicodeDecodeError:
        return False
    controls = sum(1 for b in sample if b < 9 or 13 < b < 32)
    return controls / len(sample) < 0.01


def check_safety(data: bytes, file_type: str) -> None:
    """Rejects content we will not store or hand to a converter. Raises ValueError with a
    customer-safe message."""
    if file_type == "encrypted":
        raise ValueError("Password-protected documents are not supported.")
    if file_type not in ZIP_TYPES:
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError("The document is malformed.")
            total = sum(i.file_size for i in infos)
            if total > MAX_UNCOMPRESSED_BYTES or (total > 50 * 1024 * 1024 and total / max(len(data), 1) > MAX_COMPRESSION_RATIO):
                raise ValueError("The document is too large when unpacked.")
            if any(i.flag_bits & 0x1 for i in infos):
                raise ValueError("Password-protected documents are not supported.")
            if any(i.filename.lower().endswith("vbaproject.bin") for i in infos):
                raise ValueError("Documents containing macros are not accepted.")
            if file_type in ODF_TYPES and "META-INF/manifest.xml" in z.namelist():
                with z.open("META-INF/manifest.xml") as fh:
                    if b"encryption-data" in fh.read(1024 * 1024):
                        raise ValueError("Password-protected documents are not supported.")
    except zipfile.BadZipFile:
        raise ValueError("The document could not be read.")


def count_pages(data: bytes, file_type: str) -> int | None:
    """Exact page count where it can be determined without rendering. None means 'needs a converter
    or customer confirmation'. Raises ValueError for unreadable files."""
    if file_type in IMAGE_TYPES:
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


def estimate_pages(data: bytes, file_type: str) -> int | None:
    """Page count written by the authoring app into the document properties. Untrusted and often
    stale, so it is only ever offered to the customer as a suggestion, never used as the count."""
    spec = {"docx": ("docProps/app.xml", rb"<Pages>\s*(\d+)\s*</Pages>"),
            "pptx": ("docProps/app.xml", rb"<Slides>\s*(\d+)\s*</Slides>"),
            "odt": ("meta.xml", rb'meta:page-count="(\d+)"')}.get(file_type)
    if not spec:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z, z.open(spec[0]) as fh:
            m = re.search(spec[1], fh.read(65536))
    except (KeyError, zipfile.BadZipFile, RuntimeError):
        return None
    return int(m.group(1)) if m and 0 < int(m.group(1)) <= 5000 else None
