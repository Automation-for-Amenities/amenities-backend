import io
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from app.infrastructure.document_processing import inspector
from app.infrastructure.document_processing.converter import ConversionError, DocumentConverter
from app.infrastructure.document_processing.inspector import SUPPORTED_TYPES, detect_type
from tests.conftest import API, make_pdf, make_png, new_draft, upload

HAS_SOFFICE = bool(shutil.which("soffice") or shutil.which("libreoffice"))


# ---------------------------------------------------------------- sample files
def _zip(files: dict[str, bytes | str], encrypted_flag=False) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(name, content)
    data = bytearray(buf.getvalue())
    if encrypted_flag:  # set the "encrypted" bit in every local + central header
        for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            i = 0
            while (i := data.find(sig, i)) != -1:
                data[i + off] |= 1
                i += 4
    return bytes(data)


def make_docx(pages_prop=None, extra=None):
    f = {"[Content_Types].xml": "<x/>", "word/document.xml": "<x/>"}
    if pages_prop:
        f["docProps/app.xml"] = f"<Properties><Pages>{pages_prop}</Pages></Properties>"
    return _zip({**f, **(extra or {})})


def make_xlsx(): return _zip({"[Content_Types].xml": "<x/>", "xl/workbook.xml": "<x/>"})
def make_pptx(slides=None):
    f = {"[Content_Types].xml": "<x/>", "ppt/presentation.xml": "<x/>"}
    if slides:
        f["docProps/app.xml"] = f"<Properties><Slides>{slides}</Slides></Properties>"
    return _zip(f)


def make_odf(kind="text", pages=None):
    f = {"mimetype": f"application/vnd.oasis.opendocument.{kind}"}
    if pages:
        f["meta.xml"] = f'<office:document-meta><meta:document-statistic meta:page-count="{pages}"/></office:document-meta>'
    return _zip(f)


def ole(stream: str, encrypted=False):
    body = stream.encode("utf-16-le") + (b"EncryptedPackage".decode().encode("utf-16-le") if encrypted else b"")
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + body + b"\x00" * 64


SAMPLES = {
    "pdf": make_pdf(1), "jpg": b"\xff\xd8\xff\xe0" + b"0" * 20, "png": make_png(20), "gif": b"GIF89a" + b"0" * 20,
    "webp": b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"0" * 10, "bmp": b"BM" + b"\x00" * 4 + b"\x00\x00\x00\x00" + b"0" * 30,
    "docx": make_docx(), "xlsx": make_xlsx(), "pptx": make_pptx(), "odt": make_odf("text"),
    "ods": make_odf("spreadsheet"), "odp": make_odf("presentation"), "doc": ole("WordDocument"),
    "xls": ole("Workbook"), "ppt": ole("PowerPoint Document"), "rtf": b"{\\rtf1\\ansi Hello}", "txt": "Héllo wörld\n".encode(),
}


@pytest.mark.parametrize("ftype", sorted(SAMPLES))
def test_detect_every_supported_type(ftype):
    assert detect_type(SAMPLES[ftype]) == ftype


def test_detect_rejects_unknown_and_empty():
    for blob in (b"", b"MZ\x90\x00" + b"\x00" * 50, b"\x7fELF\x02\x01" + b"\x00" * 50, b"\x00" * 100,
                 _zip({"a.txt": "x"}), b"PK\x03\x04garbage"):
        assert detect_type(blob) is None
    assert set(SAMPLES) == SUPPORTED_TYPES  # keeps the test list honest


def test_content_wins_over_extension():
    assert detect_type(make_pdf(1)) == "pdf"  # regardless of a ".docx" name; names are never inspected


# ---------------------------------------------------------------- upload behaviour
@pytest.fixture
async def open_config(app):
    cfg = await app.state.config_provider.get()
    cfg.upload_limits.allowed_file_types = sorted(SUPPORTED_TYPES)
    return cfg


class FakeConverter:
    def __init__(self, pages=None, fail=False):
        self.pages, self.fail, self.calls = pages, fail, []
        self.available = True

    async def to_pdf(self, data, ext):
        self.calls.append(ext)
        if self.fail:
            raise ConversionError("boom")
        return make_pdf(self.pages)


async def post_file(client, did, h, data, name="f.bin", page_count=None, settings=None):
    form = {}
    if page_count is not None:
        form["page_count"] = str(page_count)
    return await client.post(f"{API}/drafts/{did}/files", headers=h, files={"file": (name, data)}, data=form)


async def test_default_allowlist_only_pdf_docx_jpg_png(client):
    did, h = await new_draft(client)
    for t in ("xlsx", "gif", "rtf", "txt", "doc"):
        assert (await post_file(client, did, h, SAMPLES[t])).status_code == 415, t
    assert (await post_file(client, did, h, SAMPLES["png"])).status_code == 201


@pytest.mark.parametrize("ftype", ["jpg", "png", "gif", "webp", "bmp"])
async def test_images_are_one_page(client, open_config, ftype):
    did, h = await new_draft(client)
    r = await post_file(client, did, h, SAMPLES[ftype])
    assert r.status_code == 201 and r.json()["data"]["item"]["page_count"] == 1
    assert r.json()["data"]["item"]["page_count_source"] == "detected"


async def test_docx_without_converter_asks_customer_with_suggestion(client, app, open_config):
    did, h = await new_draft(client)
    r = await post_file(client, did, h, make_docx(pages_prop=7))
    d = r.json()["error"]["details"][0]
    assert r.status_code == 422 and d["field"] == "page_count" and d["suggested_page_count"] == 7
    r = await post_file(client, did, h, make_docx())  # no properties -> no suggestion
    assert r.status_code == 422 and "suggested_page_count" not in r.json()["error"]["details"][0]
    r = await post_file(client, did, h, make_docx(pages_prop=7), page_count=9)  # the customer's number wins
    it = r.json()["data"]["item"]
    assert r.status_code == 201 and it["page_count"] == 9 and it["page_count_source"] == "customer_confirmed"
    assert it["line_price"] == "18.00"  # 9 confirmed pages x 2.00, priced from the customer's count
    assert (await post_file(client, did, h, make_docx(), page_count=0)).status_code == 422
    assert (await post_file(client, did, h, make_docx(), page_count=5001)).status_code == 422


@pytest.mark.parametrize("ftype", ["xlsx", "pptx", "odt", "ods", "odp", "doc", "xls", "ppt", "rtf", "txt"])
async def test_other_formats_need_confirmation_without_converter(client, open_config, ftype):
    did, h = await new_draft(client)
    assert (await post_file(client, did, h, SAMPLES[ftype])).status_code == 422
    r = await post_file(client, did, h, SAMPLES[ftype], page_count=3)
    assert r.status_code == 201 and r.json()["data"]["item"]["page_count"] == 3


async def test_estimates_for_pptx_and_odt(client, open_config):
    did, h = await new_draft(client)
    r = await post_file(client, did, h, make_pptx(slides=12))
    assert r.json()["error"]["details"][0]["suggested_page_count"] == 12
    r = await post_file(client, did, h, make_odf("text", pages=4))
    assert r.json()["error"]["details"][0]["suggested_page_count"] == 4


async def test_converter_gives_authoritative_count(client, app, open_config):
    app.state.converter = FakeConverter(pages=9)
    did, h = await new_draft(client)
    r = await post_file(client, did, h, make_docx(pages_prop=3), page_count=2)  # both hints ignored
    it = r.json()["data"]["item"]
    assert r.status_code == 201 and it["page_count"] == 9 and it["page_count_source"] == "detected"
    assert app.state.converter.calls == ["docx"]
    r = await post_file(client, did, h, SAMPLES["txt"])
    assert r.json()["data"]["item"]["page_count"] == 9
    await post_file(client, did, h, make_pdf(2))
    assert app.state.converter.calls == ["docx", "txt"]  # PDFs and images are never converted


async def test_conversion_failure_falls_back_to_customer(client, app, open_config):
    app.state.converter = FakeConverter(fail=True)
    did, h = await new_draft(client)
    assert (await post_file(client, did, h, make_docx())).status_code == 422
    r = await post_file(client, did, h, make_docx(), page_count=4)
    assert r.status_code == 201 and r.json()["data"]["item"]["page_count_source"] == "customer_confirmed"


# ---------------------------------------------------------------- safety
async def test_rejects_password_protected_and_macros(client, open_config):
    did, h = await new_draft(client)
    cases = {"encrypted OLE": ole("WordDocument", encrypted=True),
             "encrypted zip": _zip({"[Content_Types].xml": "<x/>", "word/document.xml": "<x/>"}, encrypted_flag=True),
             "macros": make_docx(extra={"word/vbaProject.bin": b"\x00"}),
             "odf encrypted": _zip({"mimetype": "application/vnd.oasis.opendocument.text",
                                    "META-INF/manifest.xml": "<manifest:encryption-data/>"})}
    for label, blob in cases.items():
        r = await post_file(client, did, h, blob, page_count=1)
        assert r.status_code == 415, label
        assert r.json()["error"]["code"] == "UNSUPPORTED_FILE_TYPE"
    assert "Password" in (await post_file(client, did, h, cases["encrypted OLE"])).json()["error"]["message"]
    assert "macros" in (await post_file(client, did, h, cases["macros"])).json()["error"]["message"]


async def test_zip_bomb_rejected_and_nothing_stored(client, app, monkeypatch, open_config):
    monkeypatch.setattr(inspector, "MAX_UNCOMPRESSED_BYTES", 1024 * 1024)
    bomb = _zip({"[Content_Types].xml": "<x/>", "word/document.xml": "<x/>", "word/big.bin": b"\x00" * (5 * 1024 * 1024)})
    assert len(bomb) < 100_000
    did, h = await new_draft(client)
    r = await post_file(client, did, h, bomb, page_count=1)
    assert r.status_code == 415 and "unpacked" in r.json()["error"]["message"]
    assert list((app.state.settings.UPLOAD_PATH / "staging").iterdir()) == []


async def test_filename_never_used_for_type_or_path(client, open_config):
    did, h = await new_draft(client)
    r = await post_file(client, did, h, make_pdf(2), name="../../etc/passwd.docx")
    it = r.json()["data"]["item"]
    assert r.status_code == 201 and it["page_count"] == 2 and "/" not in it["original_filename"]


async def test_submitted_item_reports_page_count_source(client, open_config):
    did, h = await new_draft(client)
    await post_file(client, did, h, make_docx(), page_count=6)
    r = await client.post(f"{API}/drafts/{did}/submit", headers=h, json={"payment_method": "counter"})
    assert r.json()["data"]["order"]["items"][0]["page_count_source"] == "customer_confirmed"  # staff can see it


async def test_download_uses_right_media_type(client, app, open_config):
    from tests.conftest import auth
    did, h = await new_draft(client)
    await post_file(client, did, h, SAMPLES["xlsx"], page_count=1, name="sheet.xlsx")
    o = (await client.post(f"{API}/drafts/{did}/submit", headers=h, json={"payment_method": "counter"})).json()["data"]["order"]
    r = await client.get(f"/api/v1/staff/orders/{o['order_id']}/items/{o['items'][0]['item_id']}/file", headers=auth(app))
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert r.headers["content-disposition"].startswith("attachment") and r.headers["x-content-type-options"] == "nosniff"


# ---------------------------------------------------------------- converter process handling (fake soffice)
@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
class TestConverterProcess:
    def script(self, tmp_path, body):
        p = tmp_path / "soffice"
        p.write_text(f"#!{sys.executable}\nimport sys, pathlib, time\nargs = sys.argv\n"
                     f"outdir = pathlib.Path(args[args.index('--outdir') + 1])\n{body}\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return str(p)

    async def test_success(self, tmp_path):
        pdf = tmp_path / "x.pdf"
        pdf.write_bytes(make_pdf(5))
        conv = DocumentConverter(self.script(tmp_path, f"(outdir / 'input.pdf').write_bytes(open({str(pdf)!r}, 'rb').read())"))
        assert (await conv.to_pdf(b"hello", "txt")).startswith(b"%PDF")

    async def test_timeout_kills_process_group(self, tmp_path):
        marker = tmp_path / "alive"
        conv = DocumentConverter(self.script(tmp_path, f"time.sleep(30); open({str(marker)!r}, 'w').write('x')"), timeout=1)
        with pytest.raises(ConversionError, match="timed out"):
            await conv.to_pdf(b"x", "txt")
        assert not marker.exists()

    async def test_failure_modes(self, tmp_path):
        with pytest.raises(ConversionError):
            await DocumentConverter(self.script(tmp_path, "sys.exit(3)")).to_pdf(b"x", "txt")
        with pytest.raises(ConversionError, match="no output"):
            await DocumentConverter(self.script(tmp_path, "pass")).to_pdf(b"x", "txt")
        with pytest.raises(ConversionError):
            await DocumentConverter(None).to_pdf(b"x", "txt")
        small = DocumentConverter(self.script(tmp_path, "(outdir / 'input.pdf').write_bytes(b'0' * 100)"), max_output_bytes=10)
        with pytest.raises(ConversionError, match="too large"):
            await small.to_pdf(b"x", "txt")


    async def test_error_carries_stderr_hint(self, tmp_path):
        with pytest.raises(ConversionError, match="cannot open profile"):
            await DocumentConverter(self.script(tmp_path, "sys.stderr.write('cannot open profile'); sys.exit(1)")).to_pdf(b"x", "txt")

    async def test_uses_configured_temp_dir_and_cleans_up(self, tmp_path):
        seen = tmp_path / "seen"
        work = tmp_path / "work"
        body = (f"open({str(seen)!r}, 'w').write(args[-1])\n"
                f"(outdir / 'input.pdf').write_bytes(b'%PDF-1.4 x')")
        conv = DocumentConverter(self.script(tmp_path, body), temp_dir=work)
        await conv.to_pdf(b"x", "docx")
        used = seen.read_text()
        assert used.startswith(str(work)) and used.endswith("input.docx")  # fixed name, inside temp_dir
        assert list(work.iterdir()) == []  # nothing left behind

    async def test_self_test(self, tmp_path):
        good = self.script(tmp_path, "(outdir / 'input.pdf').write_bytes(b'%PDF-1.4 x')")
        assert await DocumentConverter(good).self_test() is None
        bad = tmp_path / "bad"
        bad.mkdir()
        err = await DocumentConverter(self.script(bad, "sys.exit(7)")).self_test()
        assert err and "status 7" in err
        assert await DocumentConverter(None).self_test() is None

    def test_purge_stale(self, tmp_path):
        work = tmp_path / "w"
        old, new = work / "printshop_conv_old", work / "printshop_conv_new"
        old.mkdir(parents=True); new.mkdir()
        os.utime(old, (1, 1))
        assert DocumentConverter("x", temp_dir=work).purge_stale(3600) == 1
        assert not old.exists() and new.exists()


async def test_startup_check_disables_a_broken_converter(app):
    from app.main import _check_converter
    app.state.converter = DocumentConverter(sys.executable)  # runs, but is not LibreOffice -> no PDF produced
    await _check_converter(app)
    assert app.state.converter.available is False


# ---------------------------------------------------------------- real LibreOffice
# Working files must live somewhere LibreOffice can reach: snap installs cannot use /tmp.
@pytest.mark.skipif(not HAS_SOFFICE, reason="LibreOffice not installed")
class TestRealLibreOffice:
    SOFFICE = shutil.which("soffice") or shutil.which("libreoffice")

    @pytest.fixture
    def work(self):
        d = Path(__file__).parent / "_work"
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
        yield d
        shutil.rmtree(d, ignore_errors=True)

    @pytest.fixture
    async def converter(self, work):
        conv = DocumentConverter(self.SOFFICE, timeout=180, temp_dir=work / "conv")
        error = await conv.self_test()
        if error:
            pytest.skip(f"LibreOffice is installed but cannot convert in this environment: {error}")
        return conv

    def real_docx(self, folder: Path, lines: int) -> bytes:
        folder.mkdir(exist_ok=True)
        txt = folder / "src.txt"
        txt.write_text("\n".join(f"Line {i}: the quick brown fox jumps over the lazy dog" for i in range(lines)))
        subprocess.run([self.SOFFICE, f"-env:UserInstallation={(folder / 'profile').as_uri()}", "--headless",
                        "--convert-to", "docx", "--outdir", str(folder), str(txt)],
                       check=True, capture_output=True, timeout=180)
        return (folder / "src.docx").read_bytes()

    async def test_real_docx_page_count(self, client, app, open_config, converter, work):
        short, long_ = self.real_docx(work / "short", 5), self.real_docx(work / "long", 300)
        assert detect_type(long_) == "docx"
        app.state.converter = converter
        did, h = await new_draft(client)
        it = (await post_file(client, did, h, long_)).json()["data"]["item"]
        assert it["page_count_source"] == "detected" and it["page_count"] >= 5
        assert (await post_file(client, did, h, short)).json()["data"]["item"]["page_count"] == 1

    async def test_real_text_and_rtf(self, client, app, open_config, converter):
        app.state.converter = converter
        did, h = await new_draft(client)
        for blob in (SAMPLES["txt"], SAMPLES["rtf"]):
            r = await post_file(client, did, h, blob)
            assert r.status_code == 201 and r.json()["data"]["item"]["page_count"] == 1
