from pathlib import Path

import pytest

from local_ocr_studio.engine import ConvertCancelled, ConvertOptions, Engine, PasswordRequired, is_supported

from .conftest import requires_model


@pytest.fixture(scope="module")
def engine():
    return Engine()


def test_is_supported():
    assert is_supported(Path("a.PDF"))
    assert is_supported(Path("b.xlsx"))
    assert not is_supported(Path("c.exe"))


@requires_model
def test_convert_scan_reports_ocr_pages(engine, samples):
    progress = []
    r = engine.convert(samples / "02_invoice_table_scan.pdf", progress=lambda d, t: progress.append((d, t)))
    assert r.total_pages == 1
    assert r.ocr_pages == [1]
    assert progress == [(1, 1)]
    assert "| 品名 | 数量 | 単価 | 金額 |" in r.markdown
    assert "御請求書" in r.markdown


@requires_model
def test_convert_normalizes_radicals(engine, samples):
    r = engine.convert(samples / "01_memo_scan.pdf")
    assert "⽤" not in r.markdown
    assert "令和八年十一月二十日" in r.markdown  # keep_headers_footers=True が既定


@requires_model
def test_text_layer_pdf_skips_ocr(engine, samples):
    r = engine.convert(samples / "06_memo_textlayer.pdf")
    assert r.ocr_pages == []
    assert "年末年始の社内システム停止について" in r.markdown


@requires_model
def test_cancel(engine, samples):
    with pytest.raises(ConvertCancelled):
        engine.convert(samples / "01_memo_scan.pdf", cancelled=lambda: True)


@requires_model
def test_password_pdf(engine, samples, tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    enc = tmp_path / "enc.pdf"
    doc = pymupdf.open(samples / "06_memo_textlayer.pdf")
    doc.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    with pytest.raises(PasswordRequired):
        engine.convert(enc)
    r = engine.convert(enc, ConvertOptions(password="pw"))
    assert "情報システム課" in r.markdown


def test_render_pages(engine, samples):
    pages = engine.render_pages(samples / "02_invoice_table_scan.pdf")
    assert len(pages) == 1 and pages[0][:8] == b"\x89PNG\r\n\x1a\n"
