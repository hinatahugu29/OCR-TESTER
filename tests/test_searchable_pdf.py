import pytest
from pypdf import PdfReader

from local_ocr_studio.engine import ConvertOptions, Engine
from local_ocr_studio.searchable_pdf import can_make, write_searchable_pdf

from .conftest import requires_model


@pytest.fixture(scope="module")
def engine():
    return Engine()


def _text(path):
    return "".join(p.extract_text() for p in PdfReader(path).pages)


def test_can_make(tmp_path):
    assert can_make(tmp_path / "a.pdf") and can_make(tmp_path / "b.PNG")
    assert not can_make(tmp_path / "c.docx")


@requires_model
def test_scan_pdf_becomes_searchable(engine, samples, tmp_path):
    src = samples / "02_invoice_table_scan.pdf"
    out = tmp_path / "out.pdf"
    assert write_searchable_pdf(src, engine.convert(src), out) == 1
    text = _text(out)
    assert "御請求書" in text and "¥12,000" in text  # 読み直し後の結果が入る
    assert len(PdfReader(out).pages) == 1
    assert out.stat().st_size < src.stat().st_size * 1.5  # フォントを埋め込まない


@requires_model
def test_text_layer_pdf_is_kept_as_is(engine, samples, tmp_path):
    src = samples / "06_memo_textlayer.pdf"
    out = tmp_path / "out.pdf"
    assert write_searchable_pdf(src, engine.convert(src), out) == 0  # 元から検索できる
    assert "情報システム課" in _text(out)


@requires_model
def test_image_input(engine, samples, tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    png = tmp_path / "scan.png"
    pymupdf.open(samples / "01_memo_scan.pdf")[0].get_pixmap(dpi=150).save(png)
    out = tmp_path / "scan.pdf"
    assert write_searchable_pdf(png, engine.convert(png), out) == 1
    assert "年末年始の社内システム停止について" in _text(out)


@requires_model
def test_password_pdf(engine, samples, tmp_path):
    pymupdf = pytest.importorskip("pymupdf")
    enc = tmp_path / "enc.pdf"
    pymupdf.open(samples / "01_memo_scan.pdf").save(
        enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw", owner_pw="pw")
    r = engine.convert(enc, ConvertOptions(password="pw"))
    out = tmp_path / "out.pdf"
    assert write_searchable_pdf(enc, r, out, password="pw") == 1
    assert "情報システム課" in _text(out)


def test_office_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        write_searchable_pdf(tmp_path / "a.docx", None, tmp_path / "a.pdf")
