import pytest
from PySide6.QtWidgets import QApplication

from local_ocr_studio.main_window import MainWindow

from .conftest import requires_model


@pytest.fixture
def window(qtbot):
    win = MainWindow(check_model=False)
    win.settings.setValue("auto_convert", True)
    win.auto_convert.setChecked(True)
    qtbot.addWidget(win)
    yield win
    win.close()


def test_starts_with_drop_hint(window):
    assert window.stack.currentIndex() == 0
    assert not window.save_act.isEnabled()


def test_unsupported_files_are_ignored(window, tmp_path):
    f = tmp_path / "a.exe"
    f.write_bytes(b"x")
    window.add_paths([f])
    assert window.entries == {}


@requires_model
def test_drop_convert_and_copy(window, qtbot, samples):
    window.add_paths([samples / "02_invoice_table_scan.pdf"])
    assert window.stack.currentIndex() == 1
    entry = next(iter(window.entries.values()))
    qtbot.waitUntil(lambda: entry.status == "done", timeout=30000)
    assert "| 品名 |" in window.editor.toPlainText()
    qtbot.waitUntil(lambda: window.page_list.count() == 1, timeout=15000)
    assert window.save_act.isEnabled()
    window.copy_plain()
    assert "品名\t数量\t単価\t金額" in QApplication.clipboard().text()


@requires_model
def test_folder_add_and_edit(window, qtbot, samples):
    window.auto_convert.setChecked(False)
    window.add_paths([samples])
    assert len(window.entries) == 6
    assert all(e.status == "new" for e in window.entries.values())
    window.convert_all()
    qtbot.waitUntil(lambda: all(e.status == "done" for e in window.entries.values()), timeout=60000)
    window.editor.setPlainText("編集済み")
    assert window._current_entry().markdown == "編集済み"
