import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from local_ocr_studio.main_window import MainWindow

from .conftest import requires_model


@pytest.fixture
def window(qtbot, tmp_path):
    # 本物のアプリ設定(レジストリ)を書き換えないよう、テスト用の ini を使う
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    win = MainWindow(check_model=False, settings=settings)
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
    qtbot.waitUntil(lambda: len(window.page_view._pages) == 1, timeout=15000)
    assert window.save_act.isEnabled()
    window.copy_plain()
    assert "品名\t数量\t単価\t金額" in QApplication.clipboard().text()


@requires_model
def test_block_click_links_result_and_tables(window, qtbot, samples):
    window.add_paths([samples / "02_invoice_table_scan.pdf"])
    entry = next(iter(window.entries.values()))
    qtbot.waitUntil(lambda: entry.status == "done" and bool(window.page_view._blocks), timeout=30000)
    assert window.tabs.tabText(2) == "表（1）"
    assert window.tables_panel.grid.item(0, 0).text() == "品名"
    assert window.page_view._low_conf  # 誤認識しやすい金額が「要確認」になる

    pages = entry.result.pages
    ti = next(i for i, b in enumerate(pages[0].blocks) if b.table_index == 0)
    window._on_block_clicked(0, ti)
    assert window.page_view.highlighted() == (0, ti)
    sels = window.editor.extraSelections()
    cursor = sels[0].cursor
    sel = cursor.selectedText()
    assert sel.startswith("| 品名")
    assert window.preview.extraSelections()

    # 結果側(Markdown)のカーソル → ページの枠
    heading = next(i for i, b in enumerate(pages[0].blocks) if b.kind == "heading")
    cur = window.editor.textCursor()
    cur.setPosition(2)
    window.editor.setTextCursor(cur)
    assert window.page_view.highlighted() == (0, heading)

    # 表のセル修正が出力に反映される
    window.tables_panel.grid.item(1, 1).setText("3")
    assert entry.result.tables[0].rows[1][1] == "3"


@requires_model
def test_folder_add_and_edit(window, qtbot, samples):
    window.auto_convert.setChecked(False)
    window.add_paths([samples])
    assert len(window.entries) == len(list(samples.rglob("*.pdf")))  # サブフォルダも含む
    assert all(e.status == "new" for e in window.entries.values())
    window.convert_all()
    qtbot.waitUntil(lambda: all(e.status == "done" for e in window.entries.values()), timeout=60000)
    window.editor.setPlainText("編集済み")
    assert window._current_entry().markdown == "編集済み"
