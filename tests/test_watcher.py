import shutil

import pytest
from PySide6.QtCore import QSettings

from local_ocr_studio.batch_save import BatchSettings
from local_ocr_studio.main_window import MainWindow
from local_ocr_studio.watcher import FolderWatcher

from .conftest import requires_model


def test_new_file_is_reported_after_write_finishes(qtbot, tmp_path, samples):
    (tmp_path / "old.pdf").write_bytes(b"%PDF-old")
    w = FolderWatcher()
    w.start(tmp_path)
    try:
        with qtbot.waitSignal(w.file_ready, timeout=10000) as blocker:
            shutil.copy(samples / "01_memo_scan.pdf", tmp_path / "new.pdf")
        assert blocker.args == [str(tmp_path / "new.pdf")]
    finally:
        w.stop()


def test_ignores_existing_unsupported_and_own_outputs(tmp_path):
    assert not FolderWatcher.is_candidate(tmp_path / "missing.pdf")
    for name in ("a_検索可能.pdf", "b_表.xlsx", "c.md", "~$d.docx"):
        (tmp_path / name).write_bytes(b"x")
        assert not FolderWatcher.is_candidate(tmp_path / name), name
    (tmp_path / "ok.png").write_bytes(b"x")
    assert FolderWatcher.is_candidate(tmp_path / "ok.png")


@requires_model
def test_watch_converts_and_saves(qtbot, tmp_path, samples):
    inbox, out = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    win = MainWindow(check_model=False, settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    win.auto_convert.setChecked(False)  # 監視は自動変換の設定に関係なく変換する
    qtbot.addWidget(win)
    win.start_watch(inbox, BatchSettings(out, markdown=True, excel=True, searchable_pdf=True))
    try:
        assert win.watch_label.text().startswith("監視中")
        shutil.copy(samples / "02_invoice_table_scan.pdf", inbox / "invoice.pdf")
        expected = [out / "invoice.md", out / "invoice_表.xlsx", out / "invoice_検索可能.pdf"]
        qtbot.waitUntil(lambda: all(p.exists() for p in expected), timeout=30000)
        assert "| ¥12,000 |" in (out / "invoice.md").read_text(encoding="utf-8")
    finally:
        win.stop_watch()
        win.close()
    assert not win.watcher.active
