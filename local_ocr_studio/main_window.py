"""メインウィンドウ。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QAction, QGuiApplication, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTextBrowser,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import APP_NAME, __version__
from .engine import (
    MODEL_LICENSE_URL,
    SUPPORTED_EXTS,
    ConvertOptions,
    ConvertResult,
    Engine,
    is_supported,
    model_dir,
    model_installed,
)
from .model_setup import ModelSetupDialog
from .text_utils import markdown_to_plain
from .workers import ConvertWorker, RenderWorker

PathRole = Qt.UserRole

STATUS_TEXT = {
    "new": "未変換",
    "waiting": "待機中",
    "converting": "変換中",
    "done": "完了",
    "error": "エラー",
    "cancelled": "キャンセル",
    "password": "パスワード未入力",
}


@dataclass
class FileEntry:
    path: Path
    status: str = "new"
    detail: str = ""
    result: Optional[ConvertResult] = None
    markdown: str = ""  # 編集後の内容
    pages: list[QPixmap] = field(default_factory=list)


class DropHint(QLabel):
    def __init__(self) -> None:
        super().__init__(
            "PDF・画像・Office文書をここにドロップ\n\n"
            "（またはツールバーの「開く」）\n\n"
            "対応形式: " + " ".join(sorted(e.lstrip(".") for e in SUPPORTED_EXTS))
        )
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setStyleSheet("QLabel { color: palette(mid); font-size: 15px; border: 2px dashed palette(mid);"
                           " border-radius: 12px; padding: 40px; margin: 24px; }")


class MainWindow(QMainWindow):
    def __init__(self, engine: Optional[Engine] = None, check_model: bool = True) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1400, 860)
        self.setAcceptDrops(True)
        self.settings = QSettings("LocalOCRStudio", "LocalOCRStudio")
        self.entries: dict[str, FileEntry] = {}

        self.engine = engine or Engine()
        self.convert_worker = ConvertWorker(self.engine)
        self.convert_worker.started_file.connect(self._on_started)
        self.convert_worker.progress.connect(self._on_progress)
        self.convert_worker.finished_file.connect(self._on_finished)
        self.convert_worker.failed.connect(self._on_failed)
        self.convert_worker.password_needed.connect(self._on_password_needed)
        self.convert_worker.start()
        self.render_worker = RenderWorker(self.engine)
        self.render_worker.rendered.connect(self._on_rendered)
        self.render_worker.failed.connect(self._on_render_failed)
        self.render_worker.start()

        self._build_actions()
        self._build_ui()
        self._update_model_state()
        self._update_actions()
        if check_model and not model_installed():
            self.show_model_setup()

    # ---------- UI ----------
    def _build_actions(self) -> None:
        def act(text, slot, shortcut=None, tip=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            return a

        self.open_act = act("開く…", self.open_files, QKeySequence.Open, "ファイルを追加 (Ctrl+O)")
        self.convert_act = act("変換", self.convert_selected, "F5", "選択中のファイルを変換 (F5)")
        self.convert_all_act = act("すべて変換", self.convert_all, None, "未変換のファイルをすべて変換")
        self.cancel_act = act("キャンセル", self.cancel_selected, None, "選択中のファイルの変換を中止")
        self.remove_act = act("一覧から外す", self.remove_selected, QKeySequence.Delete)
        self.copy_md_act = act("Markdownをコピー", self.copy_markdown, "Ctrl+Shift+C")
        self.copy_txt_act = act("テキストをコピー", self.copy_plain, None,
                                "見出し記号を外し、表はタブ区切り（Excelに貼れる形）でコピー")
        self.save_act = act("保存…", self.save_result, QKeySequence.Save, "Markdown / テキストで保存 (Ctrl+S)")
        self.model_act = act("OCRモデルの導入…", self.show_model_setup)
        self.license_act = act("ライセンス情報", self.show_licenses)

    def _build_ui(self) -> None:
        tb = QToolBar("メイン")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        for a in (self.open_act, None, self.convert_act, self.convert_all_act, self.cancel_act, None,
                  self.copy_md_act, self.copy_txt_act, self.save_act, None):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.strip_hf = QCheckBox("ヘッダー・フッターを除去")
        self.strip_hf.setToolTip("ページ上下の繰り返し要素（ページ番号など）を取り除きます。\n"
                                 "1ページの文書では日付などの先頭行が消えることがあります。")
        self.strip_hf.setChecked(self.settings.value("strip_headers_footers", False, type=bool))
        self.strip_hf.toggled.connect(lambda v: self.settings.setValue("strip_headers_footers", v))
        self.auto_convert = QCheckBox("追加したら自動で変換")
        self.auto_convert.setChecked(self.settings.value("auto_convert", True, type=bool))
        self.auto_convert.toggled.connect(lambda v: self.settings.setValue("auto_convert", v))
        tb.addWidget(self.strip_hf)
        tb.addWidget(self.auto_convert)

        menu = self.menuBar()
        file_menu = menu.addMenu("ファイル")
        for a in (self.open_act, self.save_act, None, self.remove_act):
            file_menu.addSeparator() if a is None else file_menu.addAction(a)
        help_menu = menu.addMenu("ヘルプ")
        help_menu.addAction(self.model_act)
        help_menu.addAction(self.license_act)

        # モデル未導入の案内
        self.model_banner = QWidget()
        bl = QHBoxLayout(self.model_banner)
        bl.setContentsMargins(12, 6, 12, 6)
        bl.addWidget(QLabel("OCRモデル（OCRia-nano-1）が未導入のため、変換できません。"))
        btn = QPushButton("モデルを導入…")
        btn.clicked.connect(self.show_model_setup)
        bl.addWidget(btn)
        bl.addStretch()
        self.model_banner.setStyleSheet("background: #fff3cd; color: #664d03;")

        # 左: ファイル一覧
        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.file_list.currentItemChanged.connect(lambda *_: self._show_current())
        self.file_list.itemSelectionChanged.connect(self._update_actions)
        self.file_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.file_list.customContextMenuRequested.connect(self._file_menu)

        # 中央: ページ画像
        self.page_list = QListWidget()
        self.page_list.setViewMode(QListWidget.IconMode)  # ページ番号を画像の下に出す
        self.page_list.setFlow(QListWidget.TopToBottom)
        self.page_list.setWrapping(False)
        self.page_list.setMovement(QListWidget.Static)
        self.page_list.setIconSize(QSize(240, 340))
        self.page_list.setSpacing(6)
        self.page_list.setUniformItemSizes(True)
        self.page_status = QLabel()
        self.page_status.setAlignment(Qt.AlignCenter)
        pages_box = QWidget()
        pl = QVBoxLayout(pages_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(self.page_status)
        pl.addWidget(self.page_list)

        # 右: 変換結果
        self.result_header = QLabel()
        self.result_header.setWordWrap(True)
        self.result_header.setStyleSheet("padding: 4px 2px; font-weight: bold;")
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("変換結果（Markdown）がここに表示されます。編集もできます。")
        self.editor.textChanged.connect(self._on_edited)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.preview, "プレビュー")
        self.tabs.addTab(self.editor, "Markdown（編集可）")
        self.tabs.currentChanged.connect(lambda i: i == 0 and self._refresh_preview())
        result_box = QWidget()
        rl = QVBoxLayout(result_box)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(self.result_header)
        rl.addWidget(self.tabs)

        splitter = QSplitter()
        splitter.addWidget(self.file_list)
        splitter.addWidget(pages_box)
        splitter.addWidget(result_box)
        splitter.setSizes([260, 300, 840])

        self.stack = QStackedWidget()
        self.stack.addWidget(DropHint())
        self.stack.addWidget(splitter)

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self.model_banner)
        cl.addWidget(self.stack)
        self.setCentralWidget(central)

        self.progress = QProgressBar()
        self.progress.setMaximumWidth(240)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.statusBar().showMessage(f"{APP_NAME} {__version__}")

    def _file_menu(self, pos) -> None:
        m = QMenu(self)
        for a in (self.convert_act, self.cancel_act, None, self.remove_act):
            m.addSeparator() if a is None else m.addAction(a)
        m.exec(self.file_list.mapToGlobal(pos))

    # ---------- 状態 ----------
    def _update_model_state(self) -> None:
        self.model_ready = model_installed()
        self.model_banner.setVisible(not self.model_ready)

    def _selected_paths(self) -> list[str]:
        return [i.data(PathRole) for i in self.file_list.selectedItems()]

    def _current_entry(self) -> Optional[FileEntry]:
        item = self.file_list.currentItem()
        return self.entries.get(item.data(PathRole)) if item else None

    def _update_actions(self) -> None:
        sel = self._selected_paths()
        statuses = {self.entries[p].status for p in sel}
        self.convert_act.setEnabled(self.model_ready and bool(sel) and "converting" not in statuses)
        self.convert_all_act.setEnabled(self.model_ready and any(
            e.status in ("new", "error", "cancelled", "password") for e in self.entries.values()))
        self.cancel_act.setEnabled(bool(statuses & {"waiting", "converting"}))
        self.remove_act.setEnabled(bool(sel) and "converting" not in statuses)
        cur = self._current_entry()
        has_result = bool(cur and cur.markdown)
        for a in (self.copy_md_act, self.copy_txt_act, self.save_act):
            a.setEnabled(has_result)

    def _item(self, path: str) -> Optional[QListWidgetItem]:
        for i in range(self.file_list.count()):
            if self.file_list.item(i).data(PathRole) == path:
                return self.file_list.item(i)
        return None

    def _set_status(self, path: str, status: str, detail: str = "") -> None:
        entry = self.entries.get(path)
        if not entry:
            return
        entry.status, entry.detail = status, detail
        item = self._item(path)
        if item:
            label = STATUS_TEXT[status] + (f"  {detail}" if detail else "")
            item.setText(f"{entry.path.name}\n{label}")
            item.setToolTip(str(entry.path) + (f"\n{detail}" if detail else ""))
        if self._current_entry() is entry:
            self._show_header(entry)
        self._update_actions()

    # ---------- ファイル追加 ----------
    def add_paths(self, paths: list[Path]) -> None:
        files: list[Path] = []
        for p in paths:
            if p.is_dir():
                files += sorted(f for f in p.rglob("*") if f.is_file() and is_supported(f))
            elif p.is_file() and is_supported(p):
                files.append(p)
        added = []
        for f in files:
            key = str(f.resolve())
            if key in self.entries:
                continue
            self.entries[key] = FileEntry(f.resolve())
            item = QListWidgetItem()
            item.setData(PathRole, key)
            self.file_list.addItem(item)
            self._set_status(key, "new")
            added.append(key)
        skipped = len(paths) - len([p for p in paths if p.is_dir() or is_supported(p)])
        if skipped:
            self.statusBar().showMessage(f"{skipped} 件は未対応の形式のため追加しませんでした", 5000)
        if not added:
            return
        self.stack.setCurrentIndex(1)
        if self.file_list.currentItem() is None:
            self.file_list.setCurrentItem(self._item(added[0]))
        if self.auto_convert.isChecked() and self.model_ready:
            for key in added:
                self._enqueue(key)
        self._update_actions()

    def open_files(self) -> None:
        start = self.settings.value("last_dir", str(Path.home()))
        pattern = " ".join(f"*{e}" for e in sorted(SUPPORTED_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "ファイルを開く", start,
                                                f"対応ファイル ({pattern});;すべてのファイル (*)")
        if files:
            self.settings.setValue("last_dir", str(Path(files[0]).parent))
            self.add_paths([Path(f) for f in files])

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        self.add_paths(paths)
        event.acceptProposedAction()

    # ---------- 変換 ----------
    def _options(self, password: Optional[str] = None) -> ConvertOptions:
        return ConvertOptions(keep_headers_footers=not self.strip_hf.isChecked(), password=password)

    def _enqueue(self, path: str, password: Optional[str] = None) -> None:
        self._set_status(path, "waiting")
        self.convert_worker.enqueue(path, self._options(password))

    def convert_selected(self) -> None:
        for p in self._selected_paths():
            if self.entries[p].status not in ("converting",):
                self._enqueue(p)

    def convert_all(self) -> None:
        for p, e in self.entries.items():
            if e.status in ("new", "error", "cancelled", "password"):
                self._enqueue(p)

    def cancel_selected(self) -> None:
        for p in self._selected_paths():
            if self.entries[p].status in ("waiting", "converting"):
                self.convert_worker.cancel(p)
                if self.entries[p].status == "waiting":
                    self._set_status(p, "cancelled")

    def remove_selected(self) -> None:
        for p in self._selected_paths():
            if self.entries[p].status == "converting":
                continue
            if self.entries[p].status == "waiting":
                self.convert_worker.cancel(p)
            self.file_list.takeItem(self.file_list.row(self._item(p)))
            del self.entries[p]
        if not self.entries:
            self.stack.setCurrentIndex(0)
        self._show_current()

    def _on_started(self, path: str) -> None:
        self._set_status(path, "converting")
        self.progress.setRange(0, 0)
        self.progress.show()
        self.statusBar().showMessage(f"変換中: {Path(path).name}")

    def _on_progress(self, path: str, done: int, total: int) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(done)
        self._set_status(path, "converting", f"{done}/{total}ページ")

    def _on_finished(self, path: str, result: ConvertResult) -> None:
        self.progress.hide()
        entry = self.entries.get(path)
        if not entry:
            return
        entry.result = result
        entry.markdown = result.markdown
        self._set_status(path, "done", f"{result.total_pages}ページ・{result.elapsed:.1f}秒")
        self.statusBar().showMessage(f"変換完了: {entry.path.name}", 5000)
        if self._current_entry() is entry:
            self._show_current()

    def _on_failed(self, path: str, message: str) -> None:
        self.progress.hide()
        status = "cancelled" if message == "キャンセルしました" else "error"
        self._set_status(path, status, "" if status == "cancelled" else message[:80])
        if status == "error":
            self.statusBar().showMessage(f"変換に失敗: {Path(path).name}: {message}", 10000)

    def _on_password_needed(self, path: str) -> None:
        self.progress.hide()
        pw, ok = QInputDialog.getText(self, "パスワード", f"{Path(path).name} のパスワード:",
                                      QLineEdit.Password)
        if ok and pw:
            self._enqueue(path, pw)
        else:
            self._set_status(path, "password")

    # ---------- 表示 ----------
    def _show_header(self, entry: FileEntry) -> None:
        r = entry.result
        if r:
            ocr = f"（OCR {len(r.ocr_pages)}ページ）" if r.ocr_pages else ""
            self.result_header.setText(f"{entry.path.name} ― {r.total_pages}ページ{ocr}・{r.elapsed:.1f}秒")
        else:
            label = STATUS_TEXT[entry.status] + (f": {entry.detail}" if entry.detail else "")
            self.result_header.setText(f"{entry.path.name} ― {label}")

    def _show_current(self) -> None:
        entry = self._current_entry()
        self.editor.blockSignals(True)
        if entry is None:
            self.result_header.clear()
            self.editor.clear()
            self.preview.clear()
            self.page_list.clear()
            self.page_status.clear()
        else:
            self._show_header(entry)
            self.editor.setPlainText(entry.markdown)
            self._refresh_preview()
            self._show_pages(entry)
        self.editor.blockSignals(False)
        self._update_actions()

    def _refresh_preview(self) -> None:
        self.preview.setMarkdown(self.editor.toPlainText())

    def _on_edited(self) -> None:
        entry = self._current_entry()
        if entry:
            entry.markdown = self.editor.toPlainText()

    def _show_pages(self, entry: FileEntry) -> None:
        self.page_list.clear()
        if entry.pages:
            self._fill_pages(entry)
        else:
            self.page_status.setText("ページ画像を作成中…")
            self.render_worker.request(str(entry.path))

    def _fill_pages(self, entry: FileEntry) -> None:
        self.page_status.setText(f"{len(entry.pages)}ページ")
        ocr = set(entry.result.ocr_pages) if entry.result else set()
        for i, pm in enumerate(entry.pages, 1):
            item = QListWidgetItem(QIcon(pm), f"p.{i}" + ("  OCR" if i in ocr else ""))
            self.page_list.addItem(item)

    def _on_rendered(self, path: str, images: list) -> None:
        entry = self.entries.get(path)
        if not entry:
            return
        pages = []
        for data in images:
            pm = QPixmap()
            pm.loadFromData(data)
            pages.append(pm.scaled(480, 680, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        entry.pages = pages
        if self._current_entry() is entry:
            self.page_list.clear()
            self._fill_pages(entry)

    def _on_render_failed(self, path: str, message: str) -> None:
        if (e := self._current_entry()) and str(e.path) == path:
            self.page_status.setText(message if len(message) < 60 else "プレビューを作成できません")

    # ---------- 出力 ----------
    def copy_markdown(self) -> None:
        if e := self._current_entry():
            QGuiApplication.clipboard().setText(e.markdown)
            self.statusBar().showMessage("Markdownをコピーしました", 3000)

    def copy_plain(self) -> None:
        if e := self._current_entry():
            QGuiApplication.clipboard().setText(markdown_to_plain(e.markdown))
            self.statusBar().showMessage("テキストをコピーしました（表はタブ区切り）", 3000)

    def save_result(self) -> None:
        e = self._current_entry()
        if not e:
            return
        default = str(e.path.with_suffix(".md"))
        path, flt = QFileDialog.getSaveFileName(self, "保存", default,
                                                "Markdown (*.md);;テキスト (*.txt)")
        if not path:
            return
        text = markdown_to_plain(e.markdown) if path.lower().endswith(".txt") else e.markdown
        Path(path).write_text(text, encoding="utf-8")
        self.statusBar().showMessage(f"保存しました: {path}", 5000)

    # ---------- その他 ----------
    def show_model_setup(self) -> None:
        if ModelSetupDialog(self).exec():
            QMessageBox.information(self, "導入完了", "OCRモデルを導入しました。")
        self._update_model_state()
        self._update_actions()

    def show_licenses(self) -> None:
        mdir = model_dir()
        lic = f"<br>LICENSE: {mdir / 'LICENSE'}" if mdir else ""
        box = QMessageBox(self)
        box.setWindowTitle("ライセンス情報")
        box.setTextFormat(Qt.RichText)
        box.setText(
            f"<b>{APP_NAME}</b> {__version__}<br><br>"
            "<b>OCRia-nano-1</b> © LlamaIndex, Inc. — OCRia-nano-1 Model License（改変版 Open RAIL-M）<br>"
            f"<a href='{MODEL_LICENSE_URL}'>{MODEL_LICENSE_URL}</a>{lic}<br><br>"
            "<b>LiteParse</b> — Apache License 2.0<br>"
            "<b>ONNX Runtime</b> — MIT License<br>"
            "<b>Qt / PySide6</b> — LGPL v3<br>"
        )
        box.exec()

    def closeEvent(self, event) -> None:
        for p, e in self.entries.items():
            if e.status in ("waiting", "converting"):
                self.convert_worker.cancel(p)
        for w in (self.convert_worker, self.render_worker):
            w.stop()
        for w in (self.convert_worker, self.render_worker):
            w.wait(3000)
        super().closeEvent(event)
