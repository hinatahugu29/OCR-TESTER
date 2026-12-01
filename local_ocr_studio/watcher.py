"""フォルダ監視: 新しく置かれたファイルを、書き込みが終わってから知らせる。"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from .batch_save import BatchSettings
from .engine import is_supported

OWN_OUTPUT_SUFFIXES = ("_検索可能.pdf", "_表.xlsx")  # 自分の出力を再び変換しないため
STABLE_CHECKS = 2  # この回数続けてサイズが変わらなければ書き込み完了とみなす
CHECK_INTERVAL_MS = 1000


class FolderWatcher(QObject):
    file_ready = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._fs = QFileSystemWatcher(self)
        self._fs.directoryChanged.connect(self._scan)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_INTERVAL_MS)
        self._timer.timeout.connect(self._check_pending)
        self.folder: Optional[Path] = None
        self._known: set[str] = set()
        self._pending: dict[str, tuple[int, int]] = {}  # path -> (前回のサイズ, 変化なし回数)

    @property
    def active(self) -> bool:
        return self.folder is not None

    def start(self, folder: Path) -> None:
        self.stop()
        self.folder = folder
        self._known = {str(p) for p in folder.iterdir() if p.is_file()}  # 開始時にあるものは対象外
        self._fs.addPath(str(folder))
        self._timer.start()

    def stop(self) -> None:
        if self._fs.directories():
            self._fs.removePaths(self._fs.directories())
        self._timer.stop()
        self.folder = None
        self._known.clear()
        self._pending.clear()

    @staticmethod
    def is_candidate(path: Path) -> bool:
        return (path.is_file() and is_supported(path) and not path.name.startswith(("~$", "."))
                and not path.name.endswith(OWN_OUTPUT_SUFFIXES))

    def _scan(self, *_):
        if not self.folder:
            return
        for p in self.folder.iterdir():
            key = str(p)
            if key not in self._known and key not in self._pending and self.is_candidate(p):
                self._pending[key] = (-1, 0)

    def _check_pending(self) -> None:
        self._scan()  # 変更通知を取りこぼしても拾えるように
        for key, (last, stable) in list(self._pending.items()):
            p = Path(key)
            try:
                size = p.stat().st_size
                with open(p, "rb"):
                    pass  # 他のアプリが書き込み中なら開けないことがある
            except OSError:
                if not p.exists():
                    del self._pending[key]
                continue
            stable = stable + 1 if size == last and size > 0 else 0
            if stable >= STABLE_CHECKS:
                del self._pending[key]
                self._known.add(key)
                self.file_ready.emit(key)
            else:
                self._pending[key] = (size, stable)


class WatchDialog(QDialog):
    """監視するフォルダと、変換結果の保存先・形式を決める。"""

    def __init__(self, watch_dir: str, out_dir: str, formats: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("フォルダ監視")
        self.setMinimumWidth(560)
        self.watch = QLineEdit(watch_dir)
        self.out = QLineEdit(out_dir)
        self.md = QCheckBox("Markdown（.md）")
        self.txt = QCheckBox("テキスト（.txt）")
        self.xlsx = QCheckBox("表を Excel に（_表.xlsx）")
        self.pdf = QCheckBox("検索できるPDF（_検索可能.pdf）")
        for box, key, default in ((self.md, "md", True), (self.txt, "txt", False),
                                  (self.xlsx, "xlsx", True), (self.pdf, "pdf", False)):
            box.setChecked(formats.get(key, default))

        grid = QGridLayout()
        for row, (label, edit) in enumerate((("監視するフォルダ", self.watch), ("保存先フォルダ", self.out))):
            btn = QPushButton("参照…")
            btn.clicked.connect(lambda _=False, e=edit: self._browse(e))
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(btn, row, 2)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("監視を開始")
        buttons.button(QDialogButtonBox.Cancel).setText("キャンセル")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        note = QLabel("開始後に置かれた PDF・画像・Office 文書を自動で変換し、保存先に書き出します。"
                      "開始時点でフォルダにあるファイルは対象外です。同じ名前のファイルは上書きしません。")
        note.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addLayout(grid)
        layout.addWidget(QLabel("保存する形式:"))
        for w in (self.md, self.txt, self.xlsx, self.pdf):
            layout.addWidget(w)
        layout.addWidget(buttons)

    def _browse(self, edit: QLineEdit) -> None:
        d = QFileDialog.getExistingDirectory(self, "フォルダを選択", edit.text())
        if d:
            edit.setText(d)

    def _accept(self) -> None:
        if not Path(self.watch.text()).is_dir():
            QMessageBox.warning(self, "フォルダ監視", "監視するフォルダが見つかりません。")
            return
        if not self.out.text().strip():
            QMessageBox.warning(self, "フォルダ監視", "保存先フォルダを指定してください。")
            return
        if not any(b.isChecked() for b in (self.md, self.txt, self.xlsx, self.pdf)):
            QMessageBox.warning(self, "フォルダ監視", "保存する形式を1つ以上選んでください。")
            return
        self.accept()

    def formats(self) -> dict:
        return {"md": self.md.isChecked(), "txt": self.txt.isChecked(),
                "xlsx": self.xlsx.isChecked(), "pdf": self.pdf.isChecked()}

    def batch_settings(self) -> BatchSettings:
        f = self.formats()
        return BatchSettings(Path(self.out.text()), markdown=f["md"], text=f["txt"], excel=f["xlsx"],
                             overwrite=False, searchable_pdf=f["pdf"])
