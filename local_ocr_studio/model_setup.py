"""初回起動時の OCRia-nano-1 モデル導入ダイアログ。"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from .engine import MODEL_LICENSE_URL
from .workers import ModelInstallWorker

LICENSE_SUMMARY = f"""
<p>文字認識には LlamaIndex, Inc. の <b>OCRia-nano-1</b> モデル（約50MB）を使います。
初回のみダウンロードが必要です。</p>
<p>モデルには <b>OCRia-nano-1 Model License</b>（改変版 Open RAIL-M）が適用されます。主な条件:</p>
<ul>
<li>個人利用・研究目的は無料です。</li>
<li>前年の売上高、または累計の資金調達額が 200万米ドルを超える組織では、
個人利用・研究目的以外に使えません。</li>
<li>LlamaParse などと競合する文書解析・OCR の製品やサービスには使えません。</li>
</ul>
<p>上記は要約です。正式な条文は
<a href="{MODEL_LICENSE_URL}">{MODEL_LICENSE_URL}</a>
を確認してください（導入後はモデルのフォルダにも LICENSE が保存されます）。</p>
"""


class ModelSetupDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("OCRモデルの導入")
        self.setMinimumWidth(560)
        self._worker: ModelInstallWorker | None = None

        text = QLabel(LICENSE_SUMMARY)
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextFormat(Qt.RichText)

        self.agree = QCheckBox("ライセンスの条文を確認し、同意します")
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        self.status = QLabel()

        self.download_btn = QPushButton("同意してダウンロード")
        self.local_btn = QPushButton("フォルダから導入…")
        self.local_btn.setToolTip("オフライン環境向け: モデル一式を置いたフォルダを指定します")
        self.later_btn = QPushButton("後で")
        for b in (self.download_btn, self.local_btn):
            b.setEnabled(False)
        self.agree.toggled.connect(self.download_btn.setEnabled)
        self.agree.toggled.connect(self.local_btn.setEnabled)
        self.download_btn.clicked.connect(lambda: self._install(None))
        self.local_btn.clicked.connect(self._install_from_dir)
        self.later_btn.clicked.connect(self.reject)

        buttons = QHBoxLayout()
        buttons.addStretch()
        for b in (self.local_btn, self.later_btn, self.download_btn):
            buttons.addWidget(b)

        layout = QVBoxLayout(self)
        layout.addWidget(text)
        layout.addWidget(self.agree)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        layout.addLayout(buttons)

    def _install_from_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "モデル一式のフォルダを選択")
        if d:
            self._install(d)

    def _install(self, from_dir: str | None) -> None:
        for w in (self.agree, self.download_btn, self.local_btn, self.later_btn):
            w.setEnabled(False)
        self.progress.show()
        self.status.setText("導入しています…")
        self._worker = ModelInstallWorker(from_dir)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_done(self, path: str) -> None:
        self._worker.wait()
        self.accept()

    def _on_failed(self, message: str) -> None:
        self._worker.wait()
        self.progress.hide()
        self.status.setText("")
        for w in (self.agree, self.later_btn):
            w.setEnabled(True)
        self.download_btn.setEnabled(self.agree.isChecked())
        self.local_btn.setEnabled(self.agree.isChecked())
        QMessageBox.warning(self, "導入に失敗しました", message)

    def reject(self) -> None:
        if self._worker and self._worker.isRunning():
            return  # 導入中は閉じない
        super().reject()
