from pathlib import Path

import pytest
from openpyxl import load_workbook

from local_ocr_studio.layout import Box
from local_ocr_studio.proof import (
    Annotation,
    DocText,
    ProofReader,
    Unit,
    check_instructions,
    compare,
    coverage,
    norm,
)

from .conftest import requires_model

PROOF = Path(__file__).resolve().parent.parent / "poc" / "samples" / "proof"


def _doc(*texts, notes=()):
    units = [Unit(1, Box(0, i * 20, 100, 10), t) for i, t in enumerate(texts)]
    return DocText(Path("x.pdf"), [(595, 842)], units, [Annotation(1, Box(0, 0, 10, 10), n) for n in notes])


def test_norm_ignores_width_and_spaces():
    assert norm("（2-1）Ｂ 品 番") == norm("(2-1)B品番")


def test_coverage_is_order_independent():
    cov, missing = coverage(norm("保護マスク、手袋を着用すること。"), norm("…手袋を着用すること。別の文。保護マスク、"))
    assert cov == 1.0 and missing == ""
    cov, missing = coverage(norm("錆の発生しやすい場所に置かない"), norm("場所に置かない"))
    assert 0 < cov < 1 and "錆の発生しやすい" in missing
    # 折り返しで「着用するこ」「と。」に分かれても反映済みになる
    cov, _ = coverage(norm("保護手袋を着用すること。"), norm("…保護手袋を着用するこ…別の行…と。"))
    assert cov == 1.0


def test_ocr_units_are_flagged():
    from local_ocr_studio.proof import units_of_page

    class Item:
        def __init__(self, text, x, y, conf):
            self.text, self.x, self.y, self.width, self.height = text, x, y, 50, 10
            self.rotation, self.confidence = 0, conf

    units = units_of_page(1, [Item("文字レイヤーの行", 0, 0, None), Item("OCRの行", 0, 20, 0.97)])
    assert [u.ocr for u in units] == [False, True]
    old = DocText(Path("a"), [(595, 842)], [Unit(1, Box(0, 0, 1, 1), "千代田区丸の内", ocr=False)])
    new = DocText(Path("b"), [(595, 842)], [Unit(1, Box(0, 0, 1, 1), "千代田区九の内", ocr=True)])
    assert compare(old, new)[0].from_ocr


def test_compare_pairs_changes_and_reports_added_removed():
    old = _doc("予防措置を取ること。", "品質保持期限：4年", "削られる文です。", "同じ文")
    new = _doc("同じ文", "予防措置を講ずること。", "品質保持期限：2年", "新しく足した文。")
    diffs = compare(old, new)
    assert [d.kind for d in diffs].count("changed") == 2
    assert {d.kind for d in diffs} == {"changed", "removed", "added"}
    changed = next(d for d in diffs if d.kind == "changed" and "予防" in d.old.text)
    assert [s.text for s in changed.segments_old if s.op == "delete"] == ["取"]
    assert [s.text for s in changed.segments_new if s.op == "insert"] == ["講ず"]


def test_compare_ignores_spacing_only_changes():
    assert compare(_doc("品番 000999"), _doc("品番　000999")) == []


def test_check_instruction_statuses():
    inst = _doc(notes=["2年", "(2-1)B\nまたは\n(3-1)C", "注意マークを差し替え（線が太い）", "錆の発生しやすい場所に置かないこと。"])
    target = _doc("品質保持期限：2年", "品番 000999（3-1）C")
    labels = [c.status for c in check_instructions(inst, target)]
    assert labels == ["reflected", "reflected", "visual", "missing"]


@requires_model
def test_real_pdfs_vertical_rotated_and_annotations():
    r = ProofReader()
    v1 = r.read(PROOF / "label_v1.pdf")
    kinds = {u.kind: u.text for u in v1.units if u.kind != "line"}
    assert kinds == {"vertical": "使用前によく振ってください。", "rotated": "Super clean formula"}
    inst = r.read(PROOF / "instructions.pdf")
    assert len(inst.annotations) == 5
    v2 = r.read(PROOF / "label_v2.pdf")
    diffs = compare(v1, v2)
    assert sorted(d.kind for d in diffs) == ["added", "changed", "changed", "changed"]
    checks = check_instructions(inst, v2)
    assert [c.status for c in checks] == ["reflected", "reflected", "reflected", "visual", "missing"]
    assert checks[0].found and "保護手袋" in checks[0].found[0].text


@requires_model
def test_proof_window_and_report(qtbot, tmp_path):
    from local_ocr_studio.proof_window import ProofWindow, write_report

    w = ProofWindow(None, PROOF / "instructions.pdf", PROOF / "label_v2.pdf")
    qtbot.addWidget(w)
    w.run_check()
    qtbot.waitUntil(lambda: w.result is not None, timeout=30000)
    assert w.diff_table.rowCount() == 4 and w.check_table.rowCount() == 5
    assert w.tabs.currentWidget() is w.check_table  # 指示書なら指示チェックを先に見せる
    w.check_table.selectRow(0)
    assert w.old_view.highlighted() is not None and w.new_view.highlighted() is not None
    out = tmp_path / "report.xlsx"
    write_report(w.result, out)
    wb = load_workbook(out)
    assert wb.sheetnames == ["概要", "文言の差分", "指示書チェック"]
    assert wb["指示書チェック"]["B2"].value == "反映済み"
