"""重い処理を UI スレッドの外で動かす QThread 群。LiteParse は処理中 GIL を解放する。"""
from __future__ import annotations

import logging
import queue
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal

from .engine import ConvertCancelled, ConvertOptions, Engine, PasswordRequired, install_model

log = logging.getLogger(__name__)


class ConvertWorker(QThread):
    """キューに積まれたファイルを順番に変換する常駐スレッド。"""

    started_file = Signal(str)
    progress = Signal(str, int, int)
    finished_file = Signal(str, object)  # ConvertResult
    password_needed = Signal(str)
    failed = Signal(str, str)

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self._engine = engine
        self._queue: "queue.Queue[Optional[tuple[str, ConvertOptions]]]" = queue.Queue()
        self._cancelled: set[str] = set()

    def enqueue(self, path: str, options: ConvertOptions) -> None:
        self._queue.put((path, options))

    def cancel(self, path: str) -> None:
        self._cancelled.add(path)

    def stop(self) -> None:
        self._queue.put(None)

    def run(self) -> None:
        while (job := self._queue.get()) is not None:
            path, options = job
            if path in self._cancelled:
                self._cancelled.discard(path)
                continue
            self.started_file.emit(path)
            try:
                result = self._engine.convert(
                    Path(path),
                    options,
                    progress=lambda done, total, p=path: self.progress.emit(p, done, total),
                    cancelled=lambda p=path: p in self._cancelled,
                )
                log.info("converted %s: %d pages, %.2fs, %d lines re-read", path, result.total_pages,
                         result.elapsed, len(result.corrections))
                self.finished_file.emit(path, result)
            except ConvertCancelled:
                self._cancelled.discard(path)
                self.failed.emit(path, "キャンセルしました")
            except PasswordRequired:
                self.password_needed.emit(path)
            except Exception as e:  # noqa: BLE001 - 1ファイルの失敗で全体を止めない
                log.exception("convert failed: %s", path)
                self.failed.emit(path, str(e))


class RenderWorker(QThread):
    """選択中ファイルのページ画像を作る。新しい依頼が来たら古い結果は捨てる。"""

    rendered = Signal(str, list)  # path, [png bytes]
    failed = Signal(str, str)

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self._engine = engine
        self._queue: "queue.Queue[Optional[str]]" = queue.Queue()

    def request(self, path: str) -> None:
        self._queue.put(path)

    def stop(self) -> None:
        self._queue.put(None)

    def run(self) -> None:
        while (path := self._queue.get()) is not None:
            while not self._queue.empty():  # 溜まった依頼は最新だけ処理
                newer = self._queue.get()
                if newer is None:
                    return
                path = newer
            try:
                self.rendered.emit(path, self._engine.render_pages(Path(path)))
            except PasswordRequired:
                self.failed.emit(path, "パスワード付きPDFのためプレビューできません")
            except Exception as e:  # noqa: BLE001
                log.exception("render failed: %s", path)
                self.failed.emit(path, str(e))


class ModelInstallWorker(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, from_dir: Optional[str] = None) -> None:
        super().__init__()
        self._from_dir = from_dir

    def run(self) -> None:
        try:
            self.done.emit(install_model(self._from_dir))
        except Exception as e:  # noqa: BLE001
            log.exception("model install failed")
            self.failed.emit(str(e))
