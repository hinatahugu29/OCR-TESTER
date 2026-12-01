"""OCR結果を透明テキストとして重ねた「検索・コピーできるPDF」を作る。

見た目は元のページ(画像)のまま、OCRで読んだ行の位置に見えない文字(描画モード3)を置く。
日本語は PDF 標準の CID フォント(HeiseiKakuGo-W5)を参照するだけで埋め込まないので、
フォントのライセンスやファイルサイズの問題が出ない。
"""
from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Optional

from pypdf import PdfReader, PdfWriter, Transformation
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

from .engine import IMAGE_EXTS, PDF_EXTS, ConvertResult
from .layout import PageLayout

log = logging.getLogger(__name__)

FONT = "HeiseiKakuGo-W5"
_font_ready = False


def _ensure_font() -> None:
    global _font_ready
    if not _font_ready:
        pdfmetrics.registerFont(UnicodeCIDFont(FONT))
        _font_ready = True


def can_make(source: Path) -> bool:
    return source.suffix.lower() in PDF_EXTS | IMAGE_EXTS


def _draw_text(c: canvas.Canvas, layout: PageLayout) -> int:
    """layout の座標系(左上原点・ポイント)で透明テキストを置く。置いた行数を返す。"""
    n = 0
    for line in layout.ocr_lines:
        box, text = line.box, line.text.strip()
        if not text or box.w <= 0 or box.h <= 0:
            continue
        size = box.h * 0.85
        try:
            width = pdfmetrics.stringWidth(text, FONT, size)
            t = c.beginText()
            t.setTextRenderMode(3)  # 見えない文字(検索・選択はできる)
            t.setFont(FONT, size)
            if width > 0:
                t.setHorizScale(box.w / width * 100)  # 選択範囲を行の幅に合わせる
            t.setTextOrigin(box.x, layout.height - box.y - box.h * 0.85)
            t.textOut(text)
            c.drawText(t)
            n += 1
        except Exception:  # noqa: BLE001 - CIDフォントに無い文字(ハングル等)を含む行は飛ばす
            log.info("skip line not encodable: %r", text)
    return n


def _overlay_page(layout: PageLayout):
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(layout.width, layout.height))
    _draw_text(c, layout)
    c.showPage()
    c.save()
    return PdfReader(buf).pages[0]


def write_searchable_pdf(source: Path, result: ConvertResult, out: Path,
                         password: Optional[str] = None) -> int:
    """検索できるPDFを書き出し、文字を重ねたページ数を返す。

    PDF はページをそのまま使い、OCR したページにだけ文字を重ねる(文字レイヤーのあるページは元から検索できる)。
    画像ファイルは画像を1ページに貼ったPDFにする。Office 文書は未対応。
    """
    _ensure_font()
    suffix = source.suffix.lower()
    if suffix in IMAGE_EXTS:
        layout = result.pages[0]
        c = canvas.Canvas(str(out), pagesize=(layout.width, layout.height))
        c.drawImage(ImageReader(str(source)), 0, 0, layout.width, layout.height)
        added = 1 if _draw_text(c, layout) else 0
        c.showPage()
        c.save()
        return added
    if suffix not in PDF_EXTS:
        raise ValueError("検索できるPDFは、PDFと画像ファイルからのみ作れます")

    reader = PdfReader(str(source))
    if reader.is_encrypted:
        reader.decrypt(password or "")
    writer = PdfWriter(clone_from=reader)  # 元のPDFをそのまま複製して文字を重ねる
    added = 0
    for i, page in enumerate(writer.pages):
        layout = result.pages[i] if i < len(result.pages) else None
        if layout and layout.ocr_lines and layout.width > 0:
            if page.rotation % 360:
                log.info("page %d is rotated (%d); text layer skipped", i + 1, page.rotation)
            else:
                box = page.cropbox
                sx, sy = float(box.width) / layout.width, float(box.height) / layout.height
                page.merge_transformed_page(
                    _overlay_page(layout),
                    Transformation().scale(sx, sy).translate(float(box.left), float(box.bottom)))
                added += 1
    with open(out, "wb") as f:
        writer.write(f)
    return added
