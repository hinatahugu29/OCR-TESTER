"""「表」タブ: 抽出した表の確認・修正・CSV/Excel 出力。"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .export import rows_to_tsv, write_csv, write_xlsx
from .layout import Table


def table_name(t: Table, index: int) -> str:
    return f"p{t.page}_表{index + 1}"


class TablesPanel(QWidget):
    table_selected = Signal(int)  # 表の添字(ページ上の枠を強調するため)
    message = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._tables: list[Table] = []
        self._source: Optional[Path] = None
        self._loading = False

        self.combo = QComboBox()
        self.combo.currentIndexChanged.connect(self._show)
        self.info = QLabel()
        self.grid = QTableWidget()
        self.grid.itemChanged.connect(self._on_edited)
        self.copy_btn = QPushButton("コピー")
        self.copy_btn.setToolTip("タブ区切りでコピー（Excel にそのまま貼れます）")
        self.csv_btn = QPushButton("CSVで保存…")
        self.xlsx_btn = QPushButton("Excelで保存…")
        self.all_btn = QPushButton("すべての表をExcelへ…")
        self.all_btn.setToolTip("表ごとに1シートにして、1つのExcelファイルに保存します")
        self.copy_btn.clicked.connect(self.copy_current)
        self.csv_btn.clicked.connect(self.save_csv)
        self.xlsx_btn.clicked.connect(lambda: self.save_xlsx(all_tables=False))
        self.all_btn.clicked.connect(lambda: self.save_xlsx(all_tables=True))
        self.empty = QLabel("この文書からは表が見つかりませんでした。")
        self.empty.setStyleSheet("color: palette(mid); padding: 24px;")

        top = QHBoxLayout()
        top.addWidget(self.combo, 1)
        top.addWidget(self.info)
        buttons = QHBoxLayout()
        for b in (self.copy_btn, self.csv_btn, self.xlsx_btn, self.all_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.empty)
        layout.addLayout(buttons)
        self.set_tables([], None)

    # ---------- 表示 ----------
    def set_tables(self, tables: list[Table], source: Optional[Path]) -> None:
        self._tables, self._source = tables, source
        self._loading = True
        self.combo.clear()
        for i, t in enumerate(tables):
            self.combo.addItem(f"{table_name(t, i)}（{t.size_label}）")
        self._loading = False
        has = bool(tables)
        for w in (self.combo, self.grid, self.copy_btn, self.csv_btn, self.xlsx_btn, self.all_btn, self.info):
            w.setVisible(has)
        self.empty.setVisible(source is not None and not has)
        self._show(0 if has else -1)

    def select(self, index: int) -> None:
        if 0 <= index < len(self._tables):
            self.combo.setCurrentIndex(index)

    def _show(self, index: int) -> None:
        if self._loading:
            return
        self._loading = True
        self.grid.clear()
        if 0 <= index < len(self._tables):
            rows = self._tables[index].rows
            cols = max((len(r) for r in rows), default=0)
            self.grid.setRowCount(len(rows))
            self.grid.setColumnCount(cols)
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    self.grid.setItem(r, c, QTableWidgetItem(text))
            self.grid.resizeColumnsToContents()
            self.info.setText("セルをダブルクリックで修正できます")
            self.table_selected.emit(index)
        else:
            self.grid.setRowCount(0)
            self.grid.setColumnCount(0)
        self._loading = False

    def _on_edited(self, item: QTableWidgetItem) -> None:
        if self._loading:
            return
        rows = self._tables[self.combo.currentIndex()].rows
        r, c = item.row(), item.column()
        while len(rows[r]) <= c:
            rows[r].append("")
        rows[r][c] = item.text()

    # ---------- 出力 ----------
    def _current(self) -> Optional[tuple[int, Table]]:
        i = self.combo.currentIndex()
        return (i, self._tables[i]) if 0 <= i < len(self._tables) else None

    def copy_current(self) -> None:
        if cur := self._current():
            QGuiApplication.clipboard().setText(rows_to_tsv(cur[1].rows))
            self.message.emit("表をコピーしました（タブ区切り）")

    def _ask_path(self, suffix: str, label: str, extra: str = "") -> Optional[Path]:
        stem = self._source.stem if self._source else "table"
        default = str((self._source.parent if self._source else Path.home()) / f"{stem}{extra}{suffix}")
        path, _ = QFileDialog.getSaveFileName(self, "保存", default, f"{label} (*{suffix})")
        return Path(path) if path else None

    def save_csv(self) -> None:
        if not (cur := self._current()):
            return
        i, t = cur
        if path := self._ask_path(".csv", "CSV", f"_{table_name(t, i)}"):
            self._write(lambda: write_csv(t.rows, path), path)

    def save_xlsx(self, all_tables: bool) -> None:
        if not self._tables:
            return
        if all_tables:
            items = [(table_name(t, i), t.rows) for i, t in enumerate(self._tables)]
            path = self._ask_path(".xlsx", "Excel ブック", "_表")
        else:
            if not (cur := self._current()):
                return
            i, t = cur
            items = [(table_name(t, i), t.rows)]
            path = self._ask_path(".xlsx", "Excel ブック", f"_{table_name(t, i)}")
        if path:
            self._write(lambda: write_xlsx(items, path), path)

    def _write(self, fn, path: Path) -> None:
        try:
            fn()
        except PermissionError:
            QMessageBox.warning(self, "保存できません",
                                f"{path.name} に書き込めません。Excel などで開いている場合は閉じてください。")
            return
        self.message.emit(f"保存しました: {path}")
