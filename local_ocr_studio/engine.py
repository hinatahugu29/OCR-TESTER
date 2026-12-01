"""LiteParse + OCRia-nano-1 を包む変換エンジン(GUI 非依存)。"""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from liteparse import LiteParse, models
from liteparse.types import ParseError

from .layout import PageLayout, Table, apply_corrections, extract_page, link_blocks
from .reread import THRESHOLD as REREAD_BELOW
from .reread import Correction, Rereader, use_python_onnxruntime
from .text_utils import normalize_radicals

use_python_onnxruntime()  # LiteParse が onnxruntime.dll を読む前に設定する
log = logging.getLogger(__name__)

MODEL_NAME = "ocria-nano"
MODEL_LICENSE_URL = "https://huggingface.co/llamaindex/OCRia-nano-1"
BATCH_SIZE = 10  # 進捗表示の単位(ページ)
RENDER_DPI = 110  # プレビュー用ページ画像の解像度
PAGE_SEPARATOR = "\n\n---\n\n"  # LiteParse の Markdown 出力と同じページ区切り

PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
OFFICE_EXTS = {
    ".doc", ".docx", ".odt", ".rtf",
    ".ppt", ".pptx", ".odp",
    ".xls", ".xlsx", ".ods", ".csv",
}
SUPPORTED_EXTS = PDF_EXTS | IMAGE_EXTS | OFFICE_EXTS

_LIBREOFFICE_DIRS = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "LibreOffice" / "program",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "LibreOffice" / "program",
]


class PasswordRequired(Exception):
    """PDF にパスワードが必要(または間違っている)。"""


class ConvertCancelled(Exception):
    pass


@dataclass(frozen=True)
class ConvertOptions:
    keep_headers_footers: bool = True
    password: Optional[str] = None
    reread: bool = True  # 信頼度の低い行を別の認識器でも読み直す


@dataclass
class ConvertResult:
    source: Path
    markdown: str
    total_pages: int
    ocr_pages: list[int] = field(default_factory=list)
    elapsed: float = 0.0
    pages: list[PageLayout] = field(default_factory=list)
    tables: list[Table] = field(default_factory=list)
    corrections: list[Correction] = field(default_factory=list)


def ensure_libreoffice_on_path() -> bool:
    """Office 文書の変換に使う LibreOffice を PATH に追加する。見つかれば True。"""
    path = os.environ.get("PATH", "")
    if "libreoffice" in path.lower():
        return True
    for d in _LIBREOFFICE_DIRS:
        if (d / "soffice.exe").exists():
            os.environ["PATH"] = f"{path}{os.pathsep}{d}"
            return True
    return False


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTS


def model_installed() -> bool:
    return any(m.name == MODEL_NAME and m.complete for m in models.list())


def model_dir() -> Optional[Path]:
    for m in models.list():
        if m.name == MODEL_NAME:
            return Path(m.path)
    return None


def install_model(from_dir: Optional[str] = None) -> str:
    return models.pull(MODEL_NAME, from_dir=from_dir, quiet=True)


def _wrap_error(e: Exception) -> Exception:
    if "password" in str(e).lower():
        return PasswordRequired(str(e))
    return e


def _needs_reread(page) -> bool:
    return any(t.confidence is not None and t.confidence < REREAD_BELOW for t in page.text_items or [])


class Engine:
    """変換とページ画像生成。モデル読み込みを使い回すため parser をキャッシュする。"""

    def __init__(self) -> None:
        self._parsers: dict[tuple, LiteParse] = {}
        self._renderer: Optional[LiteParse] = None
        self._rereader: Optional[Rereader] = None

    @property
    def rereader(self) -> Rereader:
        if self._rereader is None or not self._rereader.available:  # モデルを後から導入した場合に備える
            self._rereader = Rereader(model_dir())
        return self._rereader

    def _parser(self, options: ConvertOptions) -> LiteParse:
        key = (options.keep_headers_footers, options.password)
        if key not in self._parsers:
            self._parsers[key] = LiteParse(
                ocr_backend=MODEL_NAME,
                output_format="markdown",
                keep_headers_footers=options.keep_headers_footers,
                password=options.password,
                continue_on_page_error=True,
                extract_blocks=True,
                quiet=True,
            )
        return self._parsers[key]

    def convert(
        self,
        path: Path,
        options: ConvertOptions = ConvertOptions(),
        progress: Optional[Callable[[int, int], None]] = None,
        cancelled: Optional[Callable[[], bool]] = None,
    ) -> ConvertResult:
        parser = self._parser(options)
        rereader = self.rereader if options.reread and self.rereader.available else None
        t0 = time.perf_counter()
        ocr_pages: list[int] = []
        if path.suffix.lower() in PDF_EXTS:
            try:
                ocr_pages = [s.page_number for s in parser.is_complex(path) if s.needs_ocr]
            except ParseError as e:
                raise _wrap_error(e) from e
        parts: list[str] = []
        pages: list[PageLayout] = []
        tables: list[Table] = []
        corrections: list[Correction] = []
        total = 0
        try:
            for batch in parser.parse_batches(path, batch_size=BATCH_SIZE):
                total = batch.total_pages
                images = self._page_images(parser, path, batch.result.pages) if rereader else {}
                for p in batch.result.pages:
                    layout = extract_page(p, tables)
                    md = normalize_radicals((p.markdown or "").strip())
                    if p.page_num in images:
                        fixes = rereader.reread_page(p, images[p.page_num])
                        for fx in fixes:
                            fx.old, fx.new = normalize_radicals(fx.old), normalize_radicals(fx.new)
                        md = apply_corrections(md, layout, tables, fixes)
                        corrections += fixes
                    pages.append(layout)
                    parts.append(md)
                if progress:
                    progress(batch.end_page, total)
                if cancelled and cancelled():
                    raise ConvertCancelled()
        except ParseError as e:
            raise _wrap_error(e) from e
        markdown = PAGE_SEPARATOR.join(p for p in parts if p)
        link_blocks(markdown, pages, tables)
        return ConvertResult(path, markdown, total, ocr_pages, time.perf_counter() - t0,
                             pages, tables, corrections)

    def _page_images(self, parser: LiteParse, path: Path, pages) -> dict[int, bytes]:
        """読み直しが必要なページだけ、変換と同じ解像度で画像にする。"""
        need = [p.page_num for p in pages if _needs_reread(p)]
        if not need:
            return {}
        try:
            return {s.page_num: s.image_bytes for s in parser.screenshot(path, page_numbers=need)}
        except ParseError as e:  # パスワード付きPDFなど。読み直しなしで続ける
            log.info("reread skipped for %s: %s", path, e)
            return {}

    def render_pages(self, path: Path) -> list[bytes]:
        """各ページの PNG。画像ファイルはそのまま返す。"""
        if path.suffix.lower() in IMAGE_EXTS:
            return [path.read_bytes()]
        if self._renderer is None:
            self._renderer = LiteParse(ocr_enabled=False, dpi=RENDER_DPI, quiet=True)
        try:
            return [s.image_bytes for s in self._renderer.screenshot(path)]
        except ParseError as e:
            raise _wrap_error(e) from e
