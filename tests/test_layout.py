from local_ocr_studio.layout import (
    Block,
    Box,
    PageLayout,
    Table,
    block_at,
    block_containing,
    link_blocks,
)

from .conftest import requires_model

MD = "# 御請求書\n\n株式会社サンプル 御中\n\n| 品名 | 数量 |\n|---|---|\n| りんご | 3 |\n\n以上"


def _layout():
    tables = [Table(1, Box(0, 0, 1, 1), [["品名", "数量"], ["りんご", "3"]])]
    page = PageLayout(1, 595, 842, [
        Block("heading", Box(0, 0, 1, 1), "御請求書"),
        Block("paragraph", Box(0, 0, 1, 1), "株式会社サンプル 御中"),
        Block("merged_table", Box(0, 0, 1, 1), "品名\t数量\nりんご\t3", table_index=0),
        Block("paragraph", Box(0, 0, 1, 1), "見つからない文"),
        Block("paragraph", Box(0, 0, 1, 1), "以上"),
    ])
    return [page], tables


def test_link_blocks_ranges():
    pages, tables = _layout()
    link_blocks(MD, pages, tables)
    b = pages[0].blocks
    assert MD[b[0].md_start:b[0].md_end].startswith("# 御請求書")
    assert MD[b[2].md_start:b[2].md_end].startswith("| 品名")
    assert b[3].md_start is None
    assert MD[b[4].md_start:b[4].md_end] == "以上"


def test_block_at_and_containing():
    pages, tables = _layout()
    link_blocks(MD, pages, tables)
    assert block_at(pages, MD.index("りんご")) == (0, 2)
    assert block_at(pages, 0) == (0, 0)
    assert block_containing(pages, "りんご") == (0, 2)
    assert block_containing(pages, "株式会社サンプル御中") == (0, 1)
    assert block_containing(pages, "") is None


@requires_model
def test_engine_layout_on_invoice(samples):
    from local_ocr_studio.engine import Engine

    r = Engine().convert(samples / "02_invoice_table_scan.pdf")
    page = r.pages[0]
    assert page.width == 595 and page.height == 842
    assert [b.label for b in page.blocks] == ["見出し", "段落", "表", "段落"]
    assert len(r.tables) == 1 and r.tables[0].rows[0] == ["品名", "数量", "単価", "金額"]
    assert all((line.original_confidence or line.confidence) < 0.95 for line in page.low_confidence)
    assert any("36,000" in line.text for line in page.low_confidence)
