"""LiteParse のページ情報から、画面表示用のレイアウト(ブロック・表・低信頼度の行)を作る。

座標はすべてページ左上原点の PDF ポイント(1/72 インチ)。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .text_utils import normalize_radicals

LOW_CONFIDENCE = 0.95  # これ未満の OCR 行を「要確認」として示す
_ANCHOR_LEN = 6

KIND_LABELS = {
    "heading": "見出し",
    "paragraph": "段落",
    "list_item": "箇条書き",
    "code": "コード",
    "table": "表",
    "merged_table": "表",
    "grid_fallback": "表",
    "figure": "図",
    "rule": "罫線",
    "diff_changed": "変更",
    "diff_removed": "削除",
    "diff_added": "追加",
    "instruction": "修正指示",
    "found": "該当箇所",
}


@dataclass(frozen=True)
class Box:
    x: float
    y: float
    w: float
    h: float

    @classmethod
    def of(cls, rect: Any) -> "Box":
        return cls(rect.x, rect.y, rect.width, rect.height)


@dataclass
class Block:
    kind: str
    box: Box
    text: str
    table_index: Optional[int] = None  # ConvertResult.tables の添字
    md_start: Optional[int] = None  # 変換直後の Markdown 内の位置
    md_end: Optional[int] = None

    @property
    def label(self) -> str:
        return KIND_LABELS.get(self.kind, self.kind)


@dataclass
class LowConfidenceLine:
    box: Box
    text: str
    confidence: float
    corrected_from: Optional[str] = None  # 読み直しで書き換えた場合の元の読み
    original_confidence: Optional[float] = None

    @property
    def resolved(self) -> bool:
        """読み直しで十分な信頼度になった(要確認でなくなった)。"""
        return self.corrected_from is not None and self.confidence >= LOW_CONFIDENCE


@dataclass
class OcrLine:
    box: Box
    text: str


@dataclass
class PageLayout:
    number: int
    width: float
    height: float
    blocks: list[Block] = field(default_factory=list)
    low_confidence: list[LowConfidenceLine] = field(default_factory=list)
    ocr_lines: list[OcrLine] = field(default_factory=list)  # OCRで読んだ行(検索できるPDF用)


@dataclass
class Table:
    page: int
    box: Box
    rows: list[list[str]]

    @property
    def size_label(self) -> str:
        cols = max((len(r) for r in self.rows), default=0)
        return f"{len(self.rows)}行×{cols}列"


def _cells(row: Any) -> list[str]:
    return [normalize_radicals(c.text or "") for c in row]


def extract_page(page: Any, tables: list[Table]) -> PageLayout:
    """ParsedPage から PageLayout を作る。見つけた表は tables に追加する。"""
    layout = PageLayout(page.page_num, page.width, page.height)
    for b in page.blocks or []:
        block = Block(b.kind, Box.of(b.bbox), normalize_radicals(b.text or ""))
        rows = ([_cells(b.header)] if b.header else []) + [_cells(r) for r in (b.rows or [])]
        if rows:
            block.table_index = len(tables)
            tables.append(Table(page.page_num, block.box, rows))
            block.text = "\n".join("\t".join(r) for r in rows)
        layout.blocks.append(block)
    for t in page.text_items or []:
        if t.confidence is not None and t.text.strip():  # confidence があるのは OCR で読んだ行
            layout.ocr_lines.append(OcrLine(Box(t.x, t.y, t.width, t.height), normalize_radicals(t.text)))
        if t.confidence is not None and t.confidence < LOW_CONFIDENCE and t.text.strip():
            layout.low_confidence.append(LowConfidenceLine(
                Box(t.x, t.y, t.width, t.height), normalize_radicals(t.text), t.confidence))
    return layout


def _md_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("|", "\\|")


def apply_corrections(markdown: str, page: PageLayout, tables: list[Table], corrections) -> str:
    """読み直し結果(reread.Correction)をページのレイアウト・表・Markdown に反映する。

    Markdown は link_blocks の前に呼ぶ前提で、文字列を置き換える。
    """
    for c in corrections:
        for ocr in page.ocr_lines:
            if abs(ocr.box.x - c.x) < 0.01 and abs(ocr.box.y - c.y) < 0.01:
                ocr.text = c.new
                break
        for line in page.low_confidence:
            if abs(line.box.x - c.x) < 0.01 and abs(line.box.y - c.y) < 0.01 and line.corrected_from is None:
                line.corrected_from, line.original_confidence = line.text, line.confidence
                line.text, line.confidence = c.new, c.new_confidence
                break
        for t in tables:
            if t.page != page.number:
                continue
            for row in t.rows:
                for i, cell in enumerate(row):
                    if cell.strip() == c.old.strip():
                        row[i] = c.new
                    elif c.old in cell:
                        row[i] = cell.replace(c.old, c.new, 1)
        for b in page.blocks:
            if b.table_index is not None:
                rows = tables[b.table_index].rows
                b.text = "\n".join("\t".join(r) for r in rows)
            elif c.old in b.text:
                b.text = b.text.replace(c.old, c.new, 1)
        for old, new in ((_md_escape(c.old), _md_escape(c.new)), (c.old, c.new)):
            if old in markdown:
                markdown = markdown.replace(old, new, 1)
                break
    return markdown


def _squash(s: str) -> str:
    return "".join(s.split()).replace("\\", "")


def anchor_text(block: Block, tables: list[Table]) -> str:
    """Markdown 内でブロックを探すための先頭文字列。"""
    if block.table_index is not None:
        for row in tables[block.table_index].rows:
            for cell in row:
                if cell.strip():
                    return cell.strip()[:_ANCHOR_LEN]
        return ""
    return block.text.strip().split()[0][:_ANCHOR_LEN] if block.text.strip() else ""


def link_blocks(markdown: str, pages: list[PageLayout], tables: list[Table]) -> None:
    """各ブロックが Markdown のどこに対応するかを記録する(読み順に前方検索)。"""
    found: list[Block] = []
    cursor = 0
    for page in pages:
        for block in page.blocks:
            a = anchor_text(block, tables)
            if not a:
                continue
            pos = markdown.find(a, cursor)
            if pos < 0:
                continue
            line_start = markdown.rfind("\n", 0, pos) + 1  # 見出し記号・表の | を含める
            block.md_start = line_start
            found.append(block)
            cursor = pos + len(a)
    for cur, nxt in zip(found, found[1:] + [None]):
        cur.md_end = nxt.md_start if nxt else len(markdown)
        if cur.md_end <= cur.md_start:  # 同じ行に複数ブロックがある場合はその行まで
            nl = markdown.find("\n", cur.md_start)
            cur.md_end = nl if nl > cur.md_start else len(markdown)


def block_at(pages: list[PageLayout], md_pos: int) -> Optional[tuple[int, int]]:
    """Markdown 内の位置に対応する (ページ添字, ブロック添字)。"""
    for pi, page in enumerate(pages):
        for bi, b in enumerate(page.blocks):
            if b.md_start is not None and b.md_start <= md_pos < (b.md_end or 0):
                return pi, bi
    return None


def block_containing(pages: list[PageLayout], text: str) -> Optional[tuple[int, int]]:
    """表示テキスト(段落や表のセル)を含むブロック。"""
    needle = _squash(text)[:_ANCHOR_LEN * 2]
    if not needle:
        return None
    for pi, page in enumerate(pages):
        for bi, b in enumerate(page.blocks):
            if needle in _squash(b.text):
                return pi, bi
    return None
