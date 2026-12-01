"""LiteParse + OCRia-nano-1 を包む変換エンジン(GUI 非依存)。"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from liteparse import LiteParse, models
from liteparse.types import ParseError

from .text_utils import normalize_radicals

MODEL_NAME = "ocria-nano"
MODEL_LICENSE_URL = "https://huggingface.co/llamaindex/OCRia-nano-1"
BATCH_SIZE = 10  # 進捗表示の単位(ページ)
RENDER_DPI = 110  # プレビュー用ページ画像の解像度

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


@dataclass
class ConvertResult:
    source: Path
    markdown: str
    total_pages: int
    ocr_pages: list[int] = field(default_factory=list)
    elapsed: float = 0.0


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


class Engine:
    """変換とページ画像生成。モデル読み込みを使い回すため parser をキャッシュする。"""

    def __init__(self) -> None:
        self._parsers: dict[ConvertOptions, LiteParse] = {}
        self._renderer: Optional[LiteParse] = None

    def _parser(self, options: ConvertOptions) -> LiteParse:
        if options not in self._parsers:
            self._parsers[options] = LiteParse(
                ocr_backend=MODEL_NAME,
                output_format="markdown",
                keep_headers_footers=options.keep_headers_footers,
                password=options.password,
                continue_on_page_error=True,
                quiet=True,
            )
        return self._parsers[options]

    def convert(
        self,
        path: Path,
        options: ConvertOptions = ConvertOptions(),
        progress: Optional[Callable[[int, int], None]] = None,
        cancelled: Optional[Callable[[], bool]] = None,
    ) -> ConvertResult:
        parser = self._parser(options)
        t0 = time.perf_counter()
        ocr_pages: list[int] = []
        if path.suffix.lower() in PDF_EXTS:
            try:
                ocr_pages = [s.page_number for s in parser.is_complex(path) if s.needs_ocr]
            except ParseError as e:
                raise _wrap_error(e) from e
        parts: list[str] = []
        total = 0
        try:
            for batch in parser.parse_batches(path, batch_size=BATCH_SIZE):
                total = batch.total_pages
                parts.append(batch.result.text)
                if progress:
                    progress(batch.end_page, total)
                if cancelled and cancelled():
                    raise ConvertCancelled()
        except ParseError as e:
            raise _wrap_error(e) from e
        markdown = normalize_radicals("\n\n".join(p.strip() for p in parts if p.strip()))
        return ConvertResult(path, markdown, total, ocr_pages, time.perf_counter() - t0)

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
