"""変換済みファイルの一括保存。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from .export import write_xlsx
from .layout import Table
from .searchable_pdf import can_make as can_make_pdf
from .searchable_pdf import write_searchable_pdf
from .tables_panel import table_name
from .text_utils import markdown_to_plain


@dataclass
class BatchItem:
    source: Path
    markdown: str
    tables: list[Table]
    result: Any = None  # ConvertResult(検索できるPDFに使う)
    password: Optional[str] = None


@dataclass
class BatchSettings:
    folder: Path
    markdown: bool = True
    text: bool = False
    excel: bool = True
    overwrite: bool = False
    searchable_pdf: bool = False


def save_batch(items: list[BatchItem], s: BatchSettings) -> tuple[list[Path], list[Path]]:
    """(保存したファイル, 既にあるため飛ばしたファイル) を返す。"""
    s.folder.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    skipped: list[Path] = []

    def target(item: BatchItem, suffix: str) -> Path | None:
        p = s.folder / f"{item.source.stem}{suffix}"
        if p.exists() and not s.overwrite:
            skipped.append(p)
            return None
        return p

    for item in items:
        if s.markdown and (p := target(item, ".md")):
            p.write_text(item.markdown, encoding="utf-8")
            saved.append(p)
        if s.text and (p := target(item, ".txt")):
            p.write_text(markdown_to_plain(item.markdown), encoding="utf-8")
            saved.append(p)
        if s.excel and item.tables and (p := target(item, "_表.xlsx")):
            write_xlsx([(table_name(t, i), t.rows) for i, t in enumerate(item.tables)], p)
            saved.append(p)
        if s.searchable_pdf and item.result and can_make_pdf(item.source) and (p := target(item, "_検索可能.pdf")):
            write_searchable_pdf(item.source, item.result, p, item.password)
            saved.append(p)
    return saved, skipped


class BatchSaveDialog(QDialog):
    def __init__(self, count: int, folder: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("一括保存")
        self.setMinimumWidth(520)
        self.folder = QLineEdit(folder)
        browse = QPushButton("参照…")
        browse.clicked.connect(self._browse)
        self.md = QCheckBox("Markdown（.md）")
        self.md.setChecked(True)
        self.txt = QCheckBox("テキスト（.txt、表はタブ区切り）")
        self.xlsx = QCheckBox("表を Excel に（ファイル名_表.xlsx、表がある文書のみ）")
        self.xlsx.setChecked(True)
        self.pdf = QCheckBox("検索できるPDF（ファイル名_検索可能.pdf、PDF・画像のみ）")
        self.overwrite = QCheckBox("同じ名前のファイルがあれば上書きする")
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("保存")
        buttons.button(QDialogButtonBox.Cancel).setText("キャンセル")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        row = QHBoxLayout()
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"変換済みの {count} ファイルを保存します。保存先フォルダ:"))
        layout.addLayout(row)
        for w in (self.md, self.txt, self.xlsx, self.pdf, self.overwrite):
            layout.addWidget(w)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "保存先フォルダ", self.folder.text())
        if d:
            self.folder.setText(d)

    def settings(self) -> BatchSettings:
        return BatchSettings(Path(self.folder.text()), self.md.isChecked(), self.txt.isChecked(),
                             self.xlsx.isChecked(), self.overwrite.isChecked(), self.pdf.isChecked())
