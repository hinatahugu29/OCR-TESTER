import os

from local_ocr_studio.engine import ConvertOptions, Engine
from local_ocr_studio.layout import Block, Box, LowConfidenceLine, PageLayout, Table, apply_corrections
from local_ocr_studio.reread import Correction, cjk_count

from .conftest import requires_model


def test_engine_points_liteparse_to_python_onnxruntime():
    # 同名 DLL の版違いを避けるため、LiteParse も Python 版 onnxruntime の DLL を使う
    assert os.environ.get("ORT_DYLIB_PATH", "").lower().endswith("onnxruntime.dll")


def test_cjk_count():
    assert cjk_count("消費税（10%)") == 3
    assert cjk_count("羊36,000") == 1
    assert cjk_count("Python 3.12") == 0


def test_apply_corrections_updates_table_markdown_and_overlay():
    table = Table(1, Box(0, 0, 1, 1), [["品名", "単価"], ["保守", "412,000"], ["送料", "\\15,000"]])
    page = PageLayout(1, 595, 842,
                      blocks=[Block("table", Box(0, 0, 1, 1), "", table_index=0)],
                      low_confidence=[LowConfidenceLine(Box(10, 20, 5, 5), "412,000", 0.88),
                                      LowConfidenceLine(Box(10, 40, 5, 5), "\\15,000", 0.86)])
    md = "| 品名 | 単価 |\n|---|---|\n| 保守 | 412,000 |\n| 送料 | \\\\15,000 |"
    fixes = [Correction(1, 10, 20, "412,000", "¥12,000", 0.88, 1.0),
             Correction(1, 10, 40, "\\15,000", "¥15,000", 0.86, 0.99)]
    md = apply_corrections(md, page, [table], fixes)
    assert md == "| 品名 | 単価 |\n|---|---|\n| 保守 | ¥12,000 |\n| 送料 | ¥15,000 |"
    assert table.rows[1:] == [["保守", "¥12,000"], ["送料", "¥15,000"]]
    line = page.low_confidence[0]
    assert line.resolved and line.corrected_from == "412,000" and line.original_confidence == 0.88
    assert "¥12,000" in page.blocks[0].text


@requires_model
def test_reread_fixes_yen_on_invoice(samples):
    e = Engine()
    before = e.convert(samples / "02_invoice_table_scan.pdf", ConvertOptions(reread=False))
    after = e.convert(samples / "02_invoice_table_scan.pdf")
    assert before.corrections == [] and "¥12,000" not in before.markdown
    assert "| ¥12,000 | ¥36,000 |" in after.markdown
    assert after.tables[0].rows[-1][-1] == "¥130,350"
    assert "消費税" in after.markdown  # 日本語の多い行を英語用の読みで壊さない
    assert len(after.corrections) >= 10


@requires_model
def test_reread_leaves_clean_pages_alone(samples):
    r = Engine().convert(samples / "01_memo_scan.pdf")
    assert r.corrections == []
