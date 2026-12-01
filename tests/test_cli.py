from local_ocr_studio.cli import run

from .conftest import requires_model


def test_invalid_arguments_return_2(tmp_path):
    assert run(["--convert", "x.pdf"]) == 2  # --out がない
    assert run(["--convert", "x.pdf", "--out", str(tmp_path), "--formats", "docx"]) == 2


@requires_model
def test_convert_folder(qapp, samples, tmp_path):
    out = tmp_path / "out"
    code = run(["--convert", str(samples / "02_invoice_table_scan.pdf"), str(samples / "missing.pdf"),
                "--out", str(out), "--formats", "md,xlsx,pdf"])
    assert code == 0
    assert sorted(p.name for p in out.iterdir()) == [
        "02_invoice_table_scan.md", "02_invoice_table_scan_検索可能.pdf", "02_invoice_table_scan_表.xlsx"]
    assert run(["--convert", str(samples / "02_invoice_table_scan.pdf"), "--out", str(out)]) == 0  # 既存は飛ばす
