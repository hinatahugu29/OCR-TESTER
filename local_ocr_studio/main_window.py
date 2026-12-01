"""メインウィンドウ。"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QColor, QGuiApplication, QKeySequence, QPixmap, QTextCharFormat, QTextCursor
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
    QTextEdit,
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
from .batch_save import BatchItem, BatchSaveDialog, BatchSettings, save_batch
from .layout import anchor_text, block_at, block_containing
from .model_setup import ModelSetupDialog
from .page_view import PageView
from .proof_window import ProofWindow
from .searchable_pdf import can_make as can_make_pdf
from .searchable_pdf import write_searchable_pdf
from .tables_panel import TablesPanel
from .text_utils import markdown_to_plain
from .watcher import FolderWatcher, WatchDialog
from .workers import ConvertWorker, RenderWorker

log = logging.getLogger(__name__)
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
    password: Optional[str] = None  # パスワード付きPDFの場合(再変換・PDF出力で使う)
    auto_save: bool = False  # フォルダ監視で追加した(変換後に自動保存する)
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
    def __init__(self, engine: Optional[Engine] = None, check_model: bool = True,
                 settings: Optional[QSettings] = None) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1400, 860)
        self.setAcceptDrops(True)
        self.settings = settings or QSettings("LocalOCRStudio", "LocalOCRStudio")
        self.entries: dict[str, FileEntry] = {}
        self._syncing = False  # 連動表示の処理中(シグナルの往復を防ぐ)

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
        self.watcher = FolderWatcher(self)
        self.watcher.file_ready.connect(self._on_watched_file)
        self.watch_settings: Optional[BatchSettings] = None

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
        self.batch_save_act = act("一括保存…", self.batch_save, "Ctrl+Shift+S",
                                  "変換済みのファイルをまとめてフォルダに保存")
        self.model_act = act("OCRモデルの導入…", self.show_model_setup)
        self.license_act = act("ライセンス情報", self.show_licenses)
        self.watch_act = act("フォルダ監視…", self.toggle_watch, None,
                             "指定フォルダに置かれたファイルを自動で変換・保存")
        self.watch_act.setCheckable(True)
        self.proof_act = act("校正チェック…", self.open_proof_check, "Ctrl+K",
                             "2つの版の文言比較と、指示書（注釈）の修正指示の反映確認")

    def _build_ui(self) -> None:
        tb = QToolBar("メイン")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        for a in (self.open_act, None, self.convert_act, self.convert_all_act, self.cancel_act, None,
                  self.copy_md_act, self.copy_txt_act, self.save_act, self.batch_save_act, None):
            tb.addSeparator() if a is None else tb.addAction(a)
        self.strip_hf = QCheckBox("ヘッダー・フッターを除去")
        self.strip_hf.setToolTip("ページ上下の繰り返し要素（ページ番号など）を取り除きます。\n"
                                 "1ページの文書では日付などの先頭行が消えることがあります。")
        self.strip_hf.setChecked(self.settings.value("strip_headers_footers", False, type=bool))
        self.strip_hf.toggled.connect(lambda v: self.settings.setValue("strip_headers_footers", v))
        self.auto_convert = QCheckBox("追加したら自動で変換")
        self.auto_convert.setChecked(self.settings.value("auto_convert", True, type=bool))
        self.auto_convert.toggled.connect(lambda v: self.settings.setValue("auto_convert", v))
        self.reread = QCheckBox("低信頼度の行を読み直す")
        self.reread.setToolTip("自信度の低い行を日本語用・英語用の両方の認識器で読み直します。\n"
                               "「¥」の誤認識や、英語の多い行に混ざった日本語の崩れを減らします。")
        self.reread.setChecked(self.settings.value("reread", True, type=bool))
        self.reread.toggled.connect(lambda v: self.settings.setValue("reread", v))
        tb.addWidget(self.reread)
        tb.addWidget(self.strip_hf)
        tb.addWidget(self.auto_convert)

        menu = self.menuBar()
        file_menu = menu.addMenu("ファイル")
        for a in (self.open_act, self.save_act, self.batch_save_act, None, self.remove_act):
            file_menu.addSeparator() if a is None else file_menu.addAction(a)
        tool_menu = menu.addMenu("ツール")
        tool_menu.addAction(self.proof_act)
        tool_menu.addAction(self.watch_act)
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

        # 中央: ページ画像(枠・要確認の重ね表示)
        self.page_view = PageView()
        self.page_view.block_clicked.connect(self._on_block_clicked)
        self.page_status = QLabel()
        self.show_blocks = QCheckBox("枠")
        self.show_blocks.setToolTip("見出し(青)・段落(緑)・表(橙)・図(紫)の範囲を表示\n枠をクリックすると変換結果の該当箇所へ移動")
        self.show_blocks.setChecked(self.settings.value("show_blocks", True, type=bool))
        self.show_blocks.toggled.connect(self.page_view.set_show_blocks)
        self.show_blocks.toggled.connect(lambda v: self.settings.setValue("show_blocks", v))
        self.show_low_conf = QCheckBox("要確認")
        self.show_low_conf.setToolTip("OCRの信頼度が低い行を黄色で表示（誤認識の可能性あり）\n読み直しで修正した行は水色で表示")
        self.show_low_conf.setChecked(self.settings.value("show_low_conf", True, type=bool))
        self.show_low_conf.toggled.connect(self.page_view.set_show_low_conf)
        self.show_low_conf.toggled.connect(lambda v: self.settings.setValue("show_low_conf", v))
        self.page_view.set_show_blocks(self.show_blocks.isChecked())
        self.page_view.set_show_low_conf(self.show_low_conf.isChecked())
        fit_btn = QPushButton("幅に合わせる")
        fit_btn.setToolTip("Ctrl+ホイールで拡大・縮小")
        fit_btn.clicked.connect(self.page_view.reset_zoom)
        page_bar = QHBoxLayout()
        page_bar.addWidget(self.page_status, 1)
        page_bar.addWidget(self.show_blocks)
        page_bar.addWidget(self.show_low_conf)
        page_bar.addWidget(fit_btn)
        pages_box = QWidget()
        pl = QVBoxLayout(pages_box)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addLayout(page_bar)
        pl.addWidget(self.page_view)

        # 右: 変換結果
        self.result_header = QLabel()
        self.result_header.setWordWrap(True)
        self.result_header.setStyleSheet("padding: 4px 2px; font-weight: bold;")
        self.preview = QTextBrowser()
        self.preview.setOpenExternalLinks(True)
        self.editor = QPlainTextEdit()
        self.editor.setPlaceholderText("変換結果（Markdown）がここに表示されます。編集もできます。")
        self.editor.textChanged.connect(self._on_edited)
        self.editor.cursorPositionChanged.connect(self._on_editor_cursor)
        self.preview.cursorPositionChanged.connect(self._on_preview_cursor)
        self.tables_panel = TablesPanel()
        self.tables_panel.table_selected.connect(self._on_table_selected)
        self.tables_panel.message.connect(lambda m: self.statusBar().showMessage(m, 5000))
        self.tabs = QTabWidget()
        self.tabs.addTab(self.preview, "プレビュー")
        self.tabs.addTab(self.editor, "Markdown（編集可）")
        self.tabs.addTab(self.tables_panel, "表")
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
        splitter.setSizes([240, 560, 600])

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
        self.watch_label = QLabel()
        self.watch_label.hide()
        self.statusBar().addPermanentWidget(self.watch_label)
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
        self.batch_save_act.setEnabled(any(e.result for e in self.entries.values()))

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
    def add_paths(self, paths: list[Path], force_convert: bool = False) -> list[str]:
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
            return []
        self.stack.setCurrentIndex(1)
        if self.file_list.currentItem() is None:
            self.file_list.setCurrentItem(self._item(added[0]))
        if (force_convert or self.auto_convert.isChecked()) and self.model_ready:
            for key in added:
                self._enqueue(key)
        self._update_actions()
        return added

    # ---------- フォルダ監視 ----------
    def open_proof_check(self) -> None:
        """一覧で2つ選んでいれば、上を基準・下を比較対象として開く。"""
        rows = sorted(self.file_list.row(i) for i in self.file_list.selectedItems())
        paths = [Path(self.file_list.item(r).data(PathRole)) for r in rows]
        win = ProofWindow(self, *(paths[:2] if len(paths) >= 2 else []))
        win.setAttribute(Qt.WA_DeleteOnClose)
        win.show()
        if len(paths) >= 2 and self.model_ready:
            win.run_check()

    def toggle_watch(self) -> None:
        if self.watcher.active:
            self.stop_watch()
            return
        s = self.settings
        formats = {k: s.value(f"watch_fmt_{k}", d, type=bool)
                   for k, d in (("md", True), ("txt", False), ("xlsx", True), ("pdf", False))}
        dlg = WatchDialog(s.value("watch_dir", ""), s.value("watch_out", ""), formats, self)
        if not dlg.exec() or not self.model_ready:
            self.watch_act.setChecked(False)
            return
        s.setValue("watch_dir", dlg.watch.text())
        s.setValue("watch_out", dlg.out.text())
        for k, v in dlg.formats().items():
            s.setValue(f"watch_fmt_{k}", v)
        self.start_watch(Path(dlg.watch.text()), dlg.batch_settings())

    def start_watch(self, folder: Path, out: BatchSettings) -> None:
        self.watch_settings = out
        self.watcher.start(folder)
        self.watch_act.setChecked(True)
        self.watch_act.setText("フォルダ監視を停止")
        self.watch_label.setText(f"監視中: {folder}")
        self.watch_label.show()

    def stop_watch(self) -> None:
        self.watcher.stop()
        self.watch_settings = None
        self.watch_act.setChecked(False)
        self.watch_act.setText("フォルダ監視…")
        self.watch_label.hide()

    def _on_watched_file(self, path: str) -> None:
        for key in self.add_paths([Path(path)], force_convert=True):
            self.entries[key].auto_save = True

    def _auto_save(self, entry: FileEntry) -> None:
        if not self.watch_settings:
            return
        item = BatchItem(entry.path, entry.markdown, entry.result.tables, entry.result, entry.password)
        try:
            saved, skipped = save_batch([item], self.watch_settings)
        except Exception as ex:  # noqa: BLE001 - 監視は止めずに知らせる
            log.exception("auto save failed: %s", entry.path)
            self.statusBar().showMessage(f"自動保存に失敗: {entry.path.name}: {ex}", 10000)
            return
        log.info("auto saved %s: %s (skipped %d)", entry.path, [p.name for p in saved], len(skipped))
        note = f"（同名ファイルがあり {len(skipped)} 件は保存せず）" if skipped else ""
        self.statusBar().showMessage(f"自動保存: {entry.path.name} → {len(saved)} ファイル{note}", 8000)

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
        return ConvertOptions(keep_headers_footers=not self.strip_hf.isChecked(), password=password,
                              reread=self.reread.isChecked())

    def _enqueue(self, path: str, password: Optional[str] = None) -> None:
        entry = self.entries[path]
        if password:
            entry.password = password
        self._set_status(path, "waiting")
        self.convert_worker.enqueue(path, self._options(entry.password))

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
        if entry.auto_save:
            self._auto_save(entry)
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
            fixed = f"・読み直し {len(r.corrections)}行" if r.corrections else ""
            self.result_header.setText(f"{entry.path.name} ― {r.total_pages}ページ{ocr}・{r.elapsed:.1f}秒{fixed}")
        else:
            label = STATUS_TEXT[entry.status] + (f": {entry.detail}" if entry.detail else "")
            self.result_header.setText(f"{entry.path.name} ― {label}")

    def _show_current(self) -> None:
        entry = self._current_entry()
        self._syncing = True
        self.editor.blockSignals(True)
        if entry is None:
            self.result_header.clear()
            self.editor.clear()
            self.preview.clear()
            self.page_view.clear_document()
            self.page_status.clear()
            self.tables_panel.set_tables([], None)
        else:
            self._show_header(entry)
            self.editor.setPlainText(entry.markdown)
            self._refresh_preview()
            self.tables_panel.set_tables(entry.result.tables if entry.result else [],
                                         entry.path if entry.result else None)
            self._show_pages(entry)
        tables = len(entry.result.tables) if entry and entry.result else 0
        self.tabs.setTabText(2, f"表（{tables}）" if tables else "表")
        self.editor.blockSignals(False)
        self._syncing = False
        self._update_actions()

    def _refresh_preview(self) -> None:
        self._syncing = True
        self.preview.setMarkdown(self.editor.toPlainText())
        self._syncing = False

    def _on_edited(self) -> None:
        entry = self._current_entry()
        if entry:
            entry.markdown = self.editor.toPlainText()

    def _show_pages(self, entry: FileEntry) -> None:
        if entry.pages:
            self._fill_pages(entry)
        else:
            self.page_view.clear_document()
            self.page_status.setText("ページ画像を作成中…")
            self.render_worker.request(str(entry.path))

    def _fill_pages(self, entry: FileEntry) -> None:
        r = entry.result
        lines = [ln for p in r.pages for ln in p.low_confidence] if r else []
        low = sum(1 for ln in lines if not ln.resolved)
        fixed = sum(1 for ln in lines if ln.resolved)
        self.page_status.setText(f"{len(entry.pages)}ページ" + (f"・要確認 {low}行" if low else "")
                                 + (f"・修正 {fixed}行" if fixed else ""))
        self.page_view.set_pages(entry.pages, r.pages if r else [], set(r.ocr_pages) if r else set())

    def _on_rendered(self, path: str, images: list) -> None:
        entry = self.entries.get(path)
        if not entry:
            return
        pages = []
        for data in images:
            pm = QPixmap()
            pm.loadFromData(data)
            pages.append(pm)
        entry.pages = pages
        if self._current_entry() is entry:
            self._fill_pages(entry)

    def _on_render_failed(self, path: str, message: str) -> None:
        if (e := self._current_entry()) and str(e.path) == path:
            self.page_status.setText(message if len(message) < 60 else "プレビューを作成できません")

    # ---------- ページと変換結果の連動 ----------
    def _md_range(self, entry: FileEntry, block) -> Optional[tuple[int, int]]:
        if entry.markdown == entry.result.markdown and block.md_start is not None:
            return block.md_start, block.md_end
        a = anchor_text(block, entry.result.tables)  # 編集後は文字列で探し直す
        pos = entry.markdown.find(a) if a else -1
        if pos < 0:
            return None
        return entry.markdown.rfind("\n", 0, pos) + 1, pos + len(a)

    def _on_block_clicked(self, page: int, index: int) -> None:
        entry = self._current_entry()
        if not entry or not entry.result:
            return
        block = entry.result.pages[page].blocks[index]
        self.page_view.highlight(page, index, scroll=False)
        self._syncing = True
        try:
            if block.table_index is not None:
                self.tables_panel.select(block.table_index)
            if rng := self._md_range(entry, block):
                self._highlight_editor(*rng)
            self._highlight_preview(anchor_text(block, entry.result.tables))
        finally:
            self._syncing = False

    def _highlight_editor(self, start: int, end: int) -> None:
        cur = self.editor.textCursor()
        cur.setPosition(min(start, len(self.editor.toPlainText())))
        self.editor.setTextCursor(cur)
        self.editor.centerCursor()
        sel = QTextEdit.ExtraSelection()
        sel.format = self._highlight_format()
        c = QTextCursor(self.editor.document())  # sel.cursor は値のコピーを返すので先に作って代入
        c.setPosition(start)
        c.setPosition(min(end, len(self.editor.toPlainText())), QTextCursor.KeepAnchor)
        sel.cursor = c
        self.editor.setExtraSelections([sel])

    def _highlight_preview(self, anchor: str) -> None:
        if not anchor:
            self.preview.setExtraSelections([])
            return
        found = self.preview.document().find(anchor)
        if found.isNull():
            self.preview.setExtraSelections([])
            return
        sel = QTextEdit.ExtraSelection()
        sel.format = self._highlight_format()
        c = QTextCursor(found)
        if table := found.currentTable():  # 表は全体を強調
            c.setPosition(table.firstPosition())
            c.setPosition(table.lastPosition(), QTextCursor.KeepAnchor)
        else:
            c.movePosition(QTextCursor.StartOfBlock)
            c.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        sel.cursor = c
        self.preview.setExtraSelections([sel])
        self.preview.setTextCursor(QTextCursor(found))
        self.preview.ensureCursorVisible()

    @staticmethod
    def _highlight_format() -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setBackground(QColor(250, 204, 21, 120))
        return fmt

    def _on_editor_cursor(self) -> None:
        entry = self._current_entry()
        if self._syncing or not entry or not entry.result or entry.markdown != entry.result.markdown:
            return
        self.editor.setExtraSelections([])
        if hit := block_at(entry.result.pages, self.editor.textCursor().position()):
            self.page_view.highlight(*hit)

    def _on_preview_cursor(self) -> None:
        entry = self._current_entry()
        if self._syncing or not entry or not entry.result:
            return
        self.preview.setExtraSelections([])
        if hit := block_containing(entry.result.pages, self.preview.textCursor().block().text()):
            self.page_view.highlight(*hit)

    def _on_table_selected(self, index: int) -> None:
        entry = self._current_entry()
        if self._syncing or not entry or not entry.result:
            return
        for pi, page in enumerate(entry.result.pages):
            for bi, b in enumerate(page.blocks):
                if b.table_index == index:
                    self.page_view.highlight(pi, bi)
                    return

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
        filters = "Markdown (*.md);;テキスト (*.txt)"
        if can_make_pdf(e.path):
            filters += ";;検索できるPDF (*.pdf)"
        path, flt = QFileDialog.getSaveFileName(self, "保存", default, filters)
        if not path:
            return
        out = Path(path)
        try:
            if out.suffix.lower() == ".pdf":
                if out.resolve() == e.path.resolve():
                    QMessageBox.warning(self, "保存できません", "元のファイルには上書きできません。別の名前を指定してください。")
                    return
                write_searchable_pdf(e.path, e.result, out, e.password)
            else:
                text = markdown_to_plain(e.markdown) if out.suffix.lower() == ".txt" else e.markdown
                out.write_text(text, encoding="utf-8")
        except PermissionError:
            QMessageBox.warning(self, "保存できません", f"{out.name} に書き込めません。開いているアプリがあれば閉じてください。")
            return
        self.statusBar().showMessage(f"保存しました: {path}", 5000)

    def batch_save(self) -> None:
        done = [e for e in self.entries.values() if e.result]
        if not done:
            return
        folder = self.settings.value("batch_dir", str(done[0].path.parent / "変換結果"))
        dlg = BatchSaveDialog(len(done), folder, self)
        if not dlg.exec():
            return
        s = dlg.settings()
        if not s.folder.name:
            return
        self.settings.setValue("batch_dir", str(s.folder))
        items = [BatchItem(e.path, e.markdown, e.result.tables, e.result, e.password) for e in done]
        try:
            saved, skipped = save_batch(items, s)
        except OSError as ex:
            QMessageBox.warning(self, "保存に失敗しました", str(ex))
            return
        msg = f"{len(saved)} ファイルを保存しました: {s.folder}"
        if skipped:
            msg += f"\n同じ名前のファイルがあるため {len(skipped)} 件を飛ばしました。"
        QMessageBox.information(self, "一括保存", msg)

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
        self.watcher.stop()
        for p, e in self.entries.items():
            if e.status in ("waiting", "converting"):
                self.convert_worker.cancel(p)
        for w in (self.convert_worker, self.render_worker):
            w.stop()
        for w in (self.convert_worker, self.render_worker):
            w.wait(3000)
        super().closeEvent(event)
