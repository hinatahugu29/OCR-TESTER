from pathlib import Path

from openpyxl import load_workbook

from local_ocr_studio.batch_save import BatchItem, BatchSettings, save_batch
from local_ocr_studio.export import rows_to_tsv, sheet_title, write_csv, write_xlsx
from local_ocr_studio.layout import Box, Table

ROWS = [["品名", "数量", "金額"], ["りんご", "3", "1,200"], ["番号", "007", "¥500"], ["率", "1.5", ""]]


def test_rows_to_tsv():
    assert rows_to_tsv([["a\tb", "c\nd"]]) == "a b\tc d"


def test_write_csv_has_bom(tmp_path):
    p = tmp_path / "t.csv"
    write_csv(ROWS, p)
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert "りんご,3,\"1,200\"" in raw.decode("utf-8-sig")


def test_write_xlsx_converts_plain_numbers(tmp_path):
    p = tmp_path / "t.xlsx"
    assert write_xlsx([("p1_表1", ROWS), ("p1_表1", [["x"]])], p) == 2
    wb = load_workbook(p)
    assert wb.sheetnames == ["p1_表1", "p1_表1_2"]
    ws = wb["p1_表1"]
    assert ws["B2"].value == 3 and ws["C2"].value == 1200
    assert ws["B3"].value == "007"  # 先頭ゼロは文字列のまま
    assert ws["C3"].value == "¥500"
    assert ws["B4"].value == 1.5
    assert ws["A1"].font.bold


def test_write_xlsx_empty_returns_zero(tmp_path):
    assert write_xlsx([], tmp_path / "none.xlsx") == 0
    assert not (tmp_path / "none.xlsx").exists()


def test_sheet_title_sanitizes():
    assert sheet_title("a/b:c", set()) == "a_b_c"


def test_save_batch(tmp_path):
    table = Table(1, Box(0, 0, 1, 1), [["a", "1"]])
    items = [BatchItem(Path("x/doc1.pdf"), "# 見出し\n本文", [table]),
             BatchItem(Path("x/doc2.pdf"), "本文のみ", [])]
    s = BatchSettings(tmp_path / "out", markdown=True, text=True, excel=True)
    saved, skipped = save_batch(items, s)
    names = sorted(p.name for p in saved)
    assert names == ["doc1.md", "doc1.txt", "doc1_表.xlsx", "doc2.md", "doc2.txt"]
    assert (tmp_path / "out" / "doc1.txt").read_text(encoding="utf-8") == "見出し\n本文"
    saved2, skipped2 = save_batch(items, s)
    assert saved2 == [] and len(skipped2) == 5
    s.overwrite = True
    assert len(save_batch(items, s)[0]) == 5
