"""校正チェック画面: 旧版(または指示書)と新版を並べ、文言の差分と修正指示の反映状況を示す。"""
from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Optional

from liteparse import LiteParse
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .engine import IMAGE_EXTS, SUPPORTED_EXTS, is_supported
from .layout import Block, PageLayout
from .page_view import PageView
from .proof import DocText, ProofReader, ProofResult, check_instructions, compare, write_report

log = logging.getLogger(__name__)

STATUS_COLORS = {
    "reflected": QColor(22, 163, 74),
    "partial": QColor(234, 88, 12),
    "missing": QColor(225, 29, 72),
    "visual": QColor(147, 51, 234),
}


class ProofWorker(QThread):
    done = Signal(object)  # ProofResult
    failed = Signal(str)

    def __init__(self, reader: ProofReader, old: Path, new: Path) -> None:
        super().__init__()
        self._reader, self._old, self._new = reader, old, new

    def run(self) -> None:
        try:
            old, new = self._reader.read(self._old), self._reader.read(self._new)
            renderer = LiteParse(ocr_enabled=False, dpi=110, quiet=True)

            def images(p: Path) -> list[bytes]:
                if p.suffix.lower() in IMAGE_EXTS:
                    return [p.read_bytes()]
                return [s.image_bytes for s in renderer.screenshot(p)]

            self.done.emit(ProofResult(old, new, compare(old, new), check_instructions(old, new),
                                       images(self._old), images(self._new)))
        except Exception as e:  # noqa: BLE001
            log.exception("proof check failed")
            self.failed.emit(str(e))


def _segments_html(segments, color: str) -> str:
    out = []
    for s in segments:
        t = html.escape(s.text)
        out.append(t if s.op == "equal" else
                   f"<span style='background:{color}; color:#111; font-weight:bold'>{t}</span>")
    return "".join(out)


class ProofWindow(QMainWindow):
    def __init__(self, parent=None, old: Optional[Path] = None, new: Optional[Path] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("校正チェック")
        self.resize(1500, 900)
        self.setAcceptDrops(True)
        self._reader: Optional[ProofReader] = None
        self._worker: Optional[ProofWorker] = None
        self.result: Optional[ProofResult] = None
        self._diff_pos: list[tuple[Optional[tuple[int, int]], Optional[tuple[int, int]]]] = []
        self._check_pos: list[tuple[Optional[tuple[int, int]], Optional[tuple[int, int]]]] = []
        self._syncing = False

        self.old_edit, self.new_edit = QLineEdit(), QLineEdit()
        self.old_edit.setPlaceholderText("旧版、または修正指示（注釈）の入った指示書")
        self.new_edit.setPlaceholderText("新版（確認したい版）")
        self.run_btn = QPushButton("比較する")
        self.run_btn.clicked.connect(self.run_check)
        top = QHBoxLayout()
        for label, edit in (("基準:", self.old_edit), ("比較対象:", self.new_edit)):
            btn = QPushButton("選択…")
            btn.clicked.connect(lambda _=False, e=edit: self._browse(e))
            top.addWidget(QLabel(label))
            top.addWidget(edit, 1)
            top.addWidget(btn)
        top.addWidget(self.run_btn)

        self.old_view, self.new_view = PageView(), PageView()
        for v in (self.old_view, self.new_view):
            v.set_show_low_conf(False)
        self.old_view.block_clicked.connect(lambda p, b: self._on_view_clicked("old", p, b))
        self.new_view.block_clicked.connect(lambda p, b: self._on_view_clicked("new", p, b))
        self.old_title, self.new_title = QLabel("基準"), QLabel("比較対象")

        self.diff_table = self._table(["種別", "基準", "比較対象"])
        self.check_table = self._table(["判定", "修正指示", "見つからない部分 / 該当箇所"])
        self.diff_table.itemSelectionChanged.connect(lambda: self._on_row("diff"))
        self.check_table.itemSelectionChanged.connect(lambda: self._on_row("check"))
        self.hide_ocr = QCheckBox("OCRで読んだ部分の差分を隠す")
        self.hide_ocr.setToolTip("図形化された文字などをOCRで読んだ部分は、読み間違いが差分として出ることがあります")
        self.hide_ocr.toggled.connect(self._apply_ocr_filter)
        diff_box = QWidget()
        dl = QVBoxLayout(diff_box)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.addWidget(self.hide_ocr)
        dl.addWidget(self.diff_table)
        self.tabs = QTabWidget()
        self.tabs.addTab(diff_box, "文言の差分")
        self.tabs.addTab(self.check_table, "指示書チェック")
        self._diff_tab = diff_box

        def column(title: QLabel, view: PageView) -> QWidget:
            w = QWidget()
            lay = QVBoxLayout(w)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.addWidget(title)
            lay.addWidget(view)
            return w

        splitter = QSplitter()
        splitter.addWidget(column(self.old_title, self.old_view))
        splitter.addWidget(column(self.new_title, self.new_view))
        splitter.addWidget(self.tabs)
        splitter.setSizes([420, 420, 660])

        self.summary = QLabel("2つのファイルを選んで「比較する」を押してください（ドラッグ＆ドロップも可）。")
        self.export_btn = QPushButton("レポートをExcelで保存…")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.export_report)
        bottom = QHBoxLayout()
        bottom.addWidget(self.summary, 1)
        bottom.addWidget(self.export_btn)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addLayout(top)
        lay.addWidget(splitter, 1)
        lay.addLayout(bottom)
        self.setCentralWidget(central)

        if old:
            self.old_edit.setText(str(old))
        if new:
            self.new_edit.setText(str(new))

    @staticmethod
    def _table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        for i in range(1, len(headers)):
            t.horizontalHeader().setSectionResizeMode(i, QHeaderView.Stretch)
        t.setWordWrap(True)
        return t

    # ---------- 入力 ----------
    def _browse(self, edit: QLineEdit) -> None:
        pattern = " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTS))
        path, _ = QFileDialog.getOpenFileName(self, "ファイルを選択", edit.text(), f"対応ファイル ({pattern})")
        if path:
            edit.setText(path)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        paths = [p for p in paths if is_supported(Path(p))]
        if len(paths) >= 2:
            self.old_edit.setText(paths[0])
            self.new_edit.setText(paths[1])
        elif paths:
            (self.new_edit if self.old_edit.text() else self.old_edit).setText(paths[0])
        event.acceptProposedAction()

    # ---------- 実行 ----------
    def run_check(self) -> None:
        old, new = Path(self.old_edit.text().strip()), Path(self.new_edit.text().strip())
        if not (old.is_file() and new.is_file()):
            QMessageBox.warning(self, "校正チェック", "基準と比較対象のファイルを指定してください。")
            return
        if self._worker and self._worker.isRunning():
            return
        self._reader = self._reader or ProofReader()
        self.run_btn.setEnabled(False)
        self.summary.setText("読み取り中…（画像のページはOCRするため時間がかかります）")
        self._worker = ProofWorker(self._reader, old, new)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_failed(self, message: str) -> None:
        self.run_btn.setEnabled(True)
        self.summary.setText("比較できませんでした")
        QMessageBox.warning(self, "校正チェック", message)

    def _on_done(self, result: ProofResult) -> None:
        self.run_btn.setEnabled(True)
        self.result = result
        self.old_title.setText(f"基準: {result.old.path.name}")
        self.new_title.setText(f"比較対象: {result.new.path.name}")
        self._fill_views()
        self._fill_diffs()
        self._fill_checks()
        counts = {k: sum(1 for d in result.diffs if d.kind == k) for k in ("changed", "added", "removed")}
        ocr = sum(1 for d in result.diffs if d.from_ocr)
        text = (f"差分 {len(result.diffs)} 件（変更 {counts['changed']}・追加 {counts['added']}・削除 {counts['removed']}"
                + (f"、うちOCR由来 {ocr}" if ocr else "") + "）")
        if result.checks:
            by = {k: sum(1 for c in result.checks if c.status == k) for k in STATUS_COLORS}
            text += (f"　／　修正指示 {len(result.checks)} 件（反映済み {by['reflected']}・一部のみ {by['partial']}・"
                     f"未反映 {by['missing']}・目視確認 {by['visual']}）")
            self.tabs.setCurrentWidget(self.check_table)
        else:
            self.tabs.setCurrentWidget(self._diff_tab)
        self.tabs.setTabText(0, f"文言の差分（{len(result.diffs)}）")
        self.tabs.setTabText(1, f"指示書チェック（{len(result.checks)}）")
        self.summary.setText(text)
        self.export_btn.setEnabled(True)

    # ---------- 表示 ----------
    @staticmethod
    def _layouts(doc: DocText) -> list[PageLayout]:
        return [PageLayout(i + 1, w, h) for i, (w, h) in enumerate(doc.page_sizes)]

    @staticmethod
    def _add(layouts: list[PageLayout], unit_or_note, kind: str) -> Optional[tuple[int, int]]:
        pi = unit_or_note.page - 1
        if not (0 <= pi < len(layouts)):
            return None
        layouts[pi].blocks.append(Block(kind, unit_or_note.box, unit_or_note.text))
        return pi, len(layouts[pi].blocks) - 1

    def _fill_views(self) -> None:
        r = self.result
        old_l, new_l = self._layouts(r.old), self._layouts(r.new)
        self._diff_pos, self._check_pos = [], []
        for d in r.diffs:
            kind = {"changed": "diff_changed", "removed": "diff_removed", "added": "diff_added"}[d.kind]
            self._diff_pos.append((self._add(old_l, d.old, kind) if d.old else None,
                                   self._add(new_l, d.new, kind) if d.new else None))
        for c in r.checks:
            found = [self._add(new_l, u, "found") for u in c.found[:1]]
            self._check_pos.append((self._add(old_l, c.note, "instruction"), found[0] if found else None))

        def pix(images):
            out = []
            for data in images:
                pm = QPixmap()
                pm.loadFromData(data)
                out.append(pm)
            return out

        self.old_view.set_pages(pix(r.old_images), old_l, set())
        self.new_view.set_pages(pix(r.new_images), new_l, set())

    def _rich(self, table: QTableWidget, row: int, col: int, text: str) -> None:
        label = QLabel(text)
        label.setTextFormat(Qt.RichText)
        label.setWordWrap(True)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)  # 行の選択はセルに任せる
        label.setContentsMargins(4, 2, 4, 2)
        table.setCellWidget(row, col, label)

    def _fill_diffs(self) -> None:
        t = self.diff_table
        t.setRowCount(0)
        for i, d in enumerate(self.result.diffs):
            t.insertRow(i)
            item = QTableWidgetItem(d.label + ("（OCR）" if d.from_ocr else ""))
            if d.from_ocr:
                item.setForeground(QColor(148, 163, 184))
                item.setToolTip("OCRで読んだ部分の差分です。読み間違いの可能性があります")
            t.setItem(i, 0, item)
            t.setItem(i, 1, QTableWidgetItem())
            t.setItem(i, 2, QTableWidgetItem())
            self._rich(t, i, 1, _segments_html(d.segments_old, "#fecdd3"))
            self._rich(t, i, 2, _segments_html(d.segments_new, "#bbf7d0"))
        t.resizeRowsToContents()
        self._apply_ocr_filter()

    def _apply_ocr_filter(self) -> None:
        if not self.result:
            return
        for i, d in enumerate(self.result.diffs):
            self.diff_table.setRowHidden(i, self.hide_ocr.isChecked() and d.from_ocr)

    def _fill_checks(self) -> None:
        t = self.check_table
        t.setRowCount(0)
        for i, c in enumerate(self.result.checks):
            t.insertRow(i)
            item = QTableWidgetItem(f"{c.label}（{c.coverage:.0%}）" if c.status != "visual" else c.label)
            item.setForeground(STATUS_COLORS[c.status])
            t.setItem(i, 0, item)
            t.setItem(i, 1, QTableWidgetItem(c.note.text.replace("\n", " ")))
            if c.status == "reflected":
                detail = "該当: " + " / ".join(u.text for u in c.found[:2])
            elif c.status == "visual":
                detail = "図・配置などの指示のため、画面で確認してください"
            else:
                detail = f"見つからない部分: {c.missing}"
            t.setItem(i, 2, QTableWidgetItem(detail))
        t.resizeRowsToContents()

    # ---------- 連動 ----------
    def _on_row(self, which: str) -> None:
        if self._syncing:
            return
        table = self.diff_table if which == "diff" else self.check_table
        positions = self._diff_pos if which == "diff" else self._check_pos
        rows = table.selectionModel().selectedRows()
        if not rows or rows[0].row() >= len(positions):
            return
        old_pos, new_pos = positions[rows[0].row()]
        if old_pos:
            self.old_view.highlight(*old_pos)
        if new_pos:
            self.new_view.highlight(*new_pos)

    def _on_view_clicked(self, side: str, page: int, block: int) -> None:
        for which, positions, table in (("diff", self._diff_pos, self.diff_table),
                                        ("check", self._check_pos, self.check_table)):
            for row, (o, n) in enumerate(positions):
                if (o if side == "old" else n) == (page, block):
                    self.tabs.setCurrentWidget(self._diff_tab if which == "diff" else table)
                    table.selectRow(row)
                    return

    # ---------- 出力 ----------
    def export_report(self) -> None:
        r = self.result
        if not r:
            return
        default = str(r.new.path.with_name(f"{r.new.path.stem}_校正チェック.xlsx"))
        path, _ = QFileDialog.getSaveFileName(self, "レポートを保存", default, "Excel ブック (*.xlsx)")
        if not path:
            return
        try:
            write_report(r, Path(path))
        except PermissionError:
            QMessageBox.warning(self, "保存できません", "ファイルに書き込めません。Excel で開いている場合は閉じてください。")
            return
        self.summary.setText(f"保存しました: {path}")

