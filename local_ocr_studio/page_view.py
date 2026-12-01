"""ページ画像を縦に並べ、見出し・段落・表などの枠と「要確認」の行を重ねて表示するビュー。"""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from .layout import PageLayout

PAGE_GAP = 28
KIND_COLORS = {
    "heading": QColor(37, 99, 235),
    "paragraph": QColor(16, 150, 120),
    "list_item": QColor(13, 148, 136),
    "table": QColor(234, 88, 12),
    "merged_table": QColor(234, 88, 12),
    "grid_fallback": QColor(234, 88, 12),
    "figure": QColor(147, 51, 234),
    # 校正チェック
    "diff_changed": QColor(234, 88, 12),
    "diff_removed": QColor(225, 29, 72),
    "diff_added": QColor(22, 163, 74),
    "instruction": QColor(147, 51, 234),
    "found": QColor(37, 99, 235),
}
DEFAULT_COLOR = QColor(100, 116, 139)
PROOF_KINDS = {"diff_changed", "diff_removed", "diff_added", "instruction", "found"}
LOW_CONF_COLOR = QColor(250, 204, 21, 110)
REREAD_COLOR = QColor(56, 189, 248, 90)  # 読み直しで修正した行
HIGHLIGHT_COLOR = QColor(220, 38, 38)


class BlockItem(QGraphicsRectItem):
    def __init__(self, rect: QRectF, color: QColor, page: int, index: int, view: "PageView") -> None:
        super().__init__(rect)
        self.page, self.index, self._view = page, index, view
        self._color = color
        self.setCursor(Qt.PointingHandCursor)
        self.setAcceptHoverEvents(True)
        self.set_highlighted(False)

    def set_highlighted(self, on: bool) -> None:
        color = HIGHLIGHT_COLOR if on else self._color
        pen = QPen(color, 3 if on else 1.5)
        pen.setCosmetic(True)
        self.setPen(pen)
        fill = QColor(color)
        fill.setAlpha(55 if on else 22)
        self.setBrush(QBrush(fill))
        self.setZValue(3 if on else 1)

    def mousePressEvent(self, event) -> None:
        self._view.block_clicked.emit(self.page, self.index)
        event.accept()


class PageView(QGraphicsView):
    block_clicked = Signal(int, int)  # ページ添字, ブロック添字

    def __init__(self) -> None:
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setBackgroundBrush(self.palette().window())
        self.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self._pages: list[QGraphicsPixmapItem] = []
        self._blocks: dict[tuple[int, int], BlockItem] = {}
        self._low_conf: list[QGraphicsItem] = []
        self._labels: list[QGraphicsSimpleTextItem] = []
        self._layouts: list[PageLayout] = []
        self._ocr_pages: set[int] = set()
        self._highlighted: Optional[BlockItem] = None
        self._zoom = 1.0  # 横幅に合わせた倍率に対する追加倍率
        self.show_blocks = True
        self.show_low_conf = True

    # ---------- 内容 ----------
    def clear_document(self) -> None:
        self.scene().clear()
        self._pages, self._blocks, self._low_conf, self._labels = [], {}, [], []
        self._layouts, self._highlighted = [], None

    def set_pages(self, pixmaps: list[QPixmap], layouts: list[PageLayout], ocr_pages: set[int]) -> None:
        self.clear_document()
        self._ocr_pages = ocr_pages
        y = 0.0
        width = max((p.width() for p in pixmaps), default=0)
        for i, pm in enumerate(pixmaps):
            label = QGraphicsSimpleTextItem(f"p.{i + 1}" + ("  OCR" if i + 1 in ocr_pages else ""))
            label.setBrush(self.palette().text())
            font = label.font()
            font.setPointSizeF(max(10.0, pm.width() / 60))  # 縮小表示でも読める大きさ
            label.setFont(font)
            label.setPos((width - pm.width()) / 2, y)
            self.scene().addItem(label)
            self._labels.append(label)
            y += label.boundingRect().height() + 4
            item = self.scene().addPixmap(pm)
            item.setTransformationMode(Qt.SmoothTransformation)
            item.setPos((width - pm.width()) / 2, y)
            self._pages.append(item)
            y += pm.height() + PAGE_GAP
        self.scene().setSceneRect(QRectF(0, 0, width, max(y - PAGE_GAP, 0)))
        self.set_layouts(layouts)
        self._fit()

    def set_layouts(self, layouts: list[PageLayout]) -> None:
        for it in list(self._blocks.values()) + self._low_conf:
            self.scene().removeItem(it)
        self._blocks, self._low_conf, self._highlighted = {}, [], None
        self._layouts = layouts
        for pi, (page_item, layout) in enumerate(zip(self._pages, layouts)):
            if layout.width <= 0:
                continue
            s = page_item.pixmap().width() / layout.width
            for bi, b in enumerate(layout.blocks):
                rect = QRectF(b.box.x * s, b.box.y * s, b.box.w * s, b.box.h * s)
                item = BlockItem(rect, KIND_COLORS.get(b.kind, DEFAULT_COLOR), pi, bi, self)
                item.setToolTip(f"{b.label}: {b.text[:80]}" if b.kind in PROOF_KINDS else b.label)
                item.setParentItem(page_item)
                item.setVisible(self.show_blocks)
                self._blocks[(pi, bi)] = item
            for line in layout.low_confidence:
                rect = QRectF(line.box.x * s, line.box.y * s, line.box.w * s, line.box.h * s)
                item = QGraphicsRectItem(rect, page_item)
                item.setPen(QPen(Qt.NoPen))
                item.setBrush(QBrush(REREAD_COLOR if line.resolved else LOW_CONF_COLOR))
                item.setZValue(2)
                if line.corrected_from is not None:
                    state = "読み直しで修正" if line.resolved else "読み直したが要確認"
                    item.setToolTip(f"{state}（信頼度 {line.original_confidence:.2f} → {line.confidence:.2f}）\n"
                                    f"{line.corrected_from} → {line.text}")
                else:
                    item.setToolTip(f"要確認（信頼度 {line.confidence:.2f}）: {line.text}")
                item.setVisible(self.show_low_conf)
                self._low_conf.append(item)

    def set_show_blocks(self, on: bool) -> None:
        self.show_blocks = on
        for it in self._blocks.values():
            it.setVisible(on)

    def set_show_low_conf(self, on: bool) -> None:
        self.show_low_conf = on
        for it in self._low_conf:
            it.setVisible(on)

    def highlight(self, page: int, index: int, scroll: bool = True) -> None:
        if self._highlighted:
            self._highlighted.set_highlighted(False)
        self._highlighted = self._blocks.get((page, index))
        if self._highlighted:
            self._highlighted.set_highlighted(True)
            if scroll:
                self.ensureVisible(self._highlighted.sceneBoundingRect(), 40, 60)

    def highlighted(self) -> Optional[tuple[int, int]]:
        return (self._highlighted.page, self._highlighted.index) if self._highlighted else None

    # ---------- 拡大縮小 ----------
    def _fit(self) -> None:
        rect = self.scene().sceneRect()
        if rect.width() <= 0:
            return
        avail = self.viewport().width() - 24
        self.resetTransform()
        k = max(avail / rect.width(), 0.05) * self._zoom
        self.scale(k, k)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            self._zoom = min(6.0, max(0.3, self._zoom * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15)))
            self._fit()
            event.accept()
        else:
            super().wheelEvent(event)

    def reset_zoom(self) -> None:
        self._zoom = 1.0
        self._fit()
