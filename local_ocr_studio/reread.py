"""信頼度の低い行を CJK・Latin 両方の認識器で読み直す。

OCRia-nano-1 は行ごとに認識器を1つだけ選ぶ。CJK 認識器は ASCII を含むが `¥` を含まず、
Latin 認識器は `¥` を含むが日本語を含まない。このため日本語ページの `¥` や、英語の多い行に
混ざった日本語が化ける。信頼度の低い行だけ両方で読み直し、最も自信のある読みを採る。
(検証結果: poc/RESULTS.md の 2.5 節)
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

log = logging.getLogger(__name__)

try:
    import numpy as np
    import onnxruntime as ort
except ImportError:  # 読み直しは任意機能。無ければ無効にする
    np = ort = None

THRESHOLD = 0.95  # これ未満の行を読み直す
MARGIN = 0.02  # 元の信頼度よりこれ以上高いときだけ採用
LINE_HEIGHT = 32  # 認識器の入力の高さ
PAD = 3
RECOGNIZERS = ("rec_cjk", "rec_latin")


def use_python_onnxruntime() -> None:
    """LiteParse にも Python 版 onnxruntime の DLL を使わせる。

    LiteParse は既定でモデルフォルダ同梱の onnxruntime.dll を読み込むが、Windows では同名 DLL が
    1つしか載らず、Python 版と版が食い違う。LiteParse が DLL を読む前(最初の OCR の前)に呼ぶこと。
    """
    if ort is None or os.environ.get("ORT_DYLIB_PATH"):
        return
    dll = Path(ort.__file__).parent / "capi" / "onnxruntime.dll"
    if dll.exists():
        os.environ["ORT_DYLIB_PATH"] = str(dll)


def cjk_count(s: str) -> int:
    return sum(1 for ch in s if "぀" <= ch <= "ヿ" or "㐀" <= ch <= "鿿"
               or "가" <= ch <= "힯")


@dataclass
class Correction:
    page: int
    x: float
    y: float
    old: str
    new: str
    old_confidence: float
    new_confidence: float


class Rereader:
    def __init__(self, model_dir: Optional[Path]) -> None:
        self._dir = model_dir
        self._models: Optional[dict[str, tuple[Any, list[str]]]] = None

    @property
    def available(self) -> bool:
        return ort is not None and self._dir is not None and all(
            (self._dir / f"{n}.onnx").exists() for n in RECOGNIZERS)

    def _load(self) -> dict[str, tuple[Any, list[str]]]:
        if self._models is None:
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            self._models = {}
            for n in RECOGNIZERS:
                sess = ort.InferenceSession(str(self._dir / f"{n}.onnx"), opts,
                                            providers=["CPUExecutionProvider"])
                chars = json.loads((self._dir / f"{n}.charset.json").read_text(encoding="utf-8"))
                self._models[n] = (sess, chars)
        return self._models

    def recognize(self, line: "np.ndarray", name: str) -> tuple[str, float]:
        """line: 高さ32pxのグレースケール画像(0〜1, shape=(32, W))。CTC の貪欲デコード。"""
        sess, chars = self._load()[name]
        ids, conf = sess.run(None, {"x": line[None, None].astype(np.float32)})
        out, confs, prev = [], [], 0
        for i, c in zip(ids[0], conf[0]):
            if i != prev and i != 0:  # 0 = blank
                out.append(chars[i - 1])
                confs.append(float(c))
            prev = i
        return "".join(out), (float(np.mean(confs)) if confs else 0.0)

    def reread_page(self, page: Any, png: bytes) -> list[Correction]:
        """ParsedPage の低信頼度の行を読み直し、採用した修正を返す。"""
        targets = [t for t in page.text_items or []
                   if t.confidence is not None and t.confidence < THRESHOLD and t.text.strip()]
        if not targets or not self.available:
            return []
        gray = _decode_gray(png)
        if gray is None:
            return []
        scale = gray.shape[1] / page.width
        fixes = []
        for t in targets:
            line = _line_image(gray, t, scale)
            if line is None:
                continue
            best = (t.text, 0.0)
            for name in RECOGNIZERS:
                if name == "rec_latin" and cjk_count(t.text) > 1:
                    continue  # Latin は日本語を出せないので、日本語の多い行には使わない
                text, conf = self.recognize(line, name)
                if conf > best[1]:
                    best = (text, conf)
            if best[1] > t.confidence + MARGIN and best[0].strip() and best[0] != t.text:
                fixes.append(Correction(page.page_num, t.x, t.y, t.text, best[0], t.confidence, best[1]))
        return fixes


def _decode_gray(png: bytes) -> Optional["np.ndarray"]:
    from PySide6.QtGui import QImage

    img = QImage.fromData(png)
    if img.isNull():
        return None
    img = img.convertToFormat(QImage.Format_Grayscale8)
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return arr[:, : img.width()].copy()


def _line_image(gray: "np.ndarray", t: Any, scale: float) -> Optional["np.ndarray"]:
    from PySide6.QtGui import QImage
    from PySide6.QtCore import Qt

    h, w = gray.shape
    x0, y0 = max(0, int(t.x * scale) - PAD), max(0, int(t.y * scale) - PAD)
    x1, y1 = min(w, int((t.x + t.width) * scale) + PAD), min(h, int((t.y + t.height) * scale) + PAD)
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    crop = np.ascontiguousarray(gray[y0:y1, x0:x1])
    img = QImage(crop.data, crop.shape[1], crop.shape[0], crop.strides[0], QImage.Format_Grayscale8)
    new_w = max(8, round(crop.shape[1] * LINE_HEIGHT / crop.shape[0]))
    img = img.scaled(new_w, LINE_HEIGHT, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    return arr[:, : img.width()].astype(np.float32) / 255.0
