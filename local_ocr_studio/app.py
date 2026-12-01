"""アプリの起動処理。"""
from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtWidgets import QApplication

from . import APP_NAME
from .engine import ensure_libreoffice_on_path


def _setup_logging() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "LocalOCRStudio" / "logs"
    base.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(base / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handlers: list[logging.Handler] = [handler]
    if sys.stderr is not None:  # windowed exe では None
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return base


def main() -> int:
    log_dir = _setup_logging()
    sys.excepthook = lambda *exc: logging.getLogger("unhandled").error("unhandled", exc_info=exc)
    ensure_libreoffice_on_path()

    if "--convert" in sys.argv or "--proof" in sys.argv:  # 画面を出さずに変換・校正チェックする
        from PySide6.QtGui import QGuiApplication

        from .cli import run

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _app = QGuiApplication(sys.argv[:1])  # 読み直しの画像処理(QImage)用
        return run(sys.argv[1:])

    from .main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    win = MainWindow()
    win.show()
    files = [Path(a) for a in sys.argv[1:] if Path(a).exists()]
    if files:
        win.add_paths(files)
    logging.info("started (logs: %s)", log_dir)
    return app.exec()
