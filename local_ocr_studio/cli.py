"""画面を出さずに変換・保存する(スクリプトやタスクスケジューラ向け)。

    LocalOCRStudio.exe --convert 入力... --out 保存先 [--formats md,txt,xlsx,pdf] [--overwrite]
    LocalOCRStudio.exe --proof 基準 比較対象 --out レポート.xlsx

結果はログ(%LOCALAPPDATA%\\LocalOCRStudio\\logs\\app.log)と終了コード(0=成功, 1=失敗あり, 2=引数誤り)で返す。
"""
from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .batch_save import BatchItem, BatchSettings, save_batch
from .engine import ConvertOptions, Engine, is_supported, model_installed

log = logging.getLogger(__name__)
FORMATS = {"md", "txt", "xlsx", "pdf"}


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="LocalOCRStudio --convert", exit_on_error=False)
    p.add_argument("--convert", nargs="+", required=True, metavar="FILE_OR_DIR")
    p.add_argument("--out", required=True)
    p.add_argument("--formats", default="md,xlsx")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--no-reread", action="store_true")
    return p.parse_args(argv)


def run_proof_cli(argv: list[str]) -> int:
    """LocalOCRStudio.exe --proof 基準 比較対象 --out レポート.xlsx"""
    from .proof import run_proof, write_report

    p = argparse.ArgumentParser(prog="LocalOCRStudio --proof", exit_on_error=False)
    p.add_argument("--proof", nargs=2, required=True, metavar=("BASE", "TARGET"))
    p.add_argument("--out", required=True)
    try:
        args = p.parse_args(argv)
    except (argparse.ArgumentError, SystemExit) as e:
        log.error("invalid arguments: %s", e)
        return 2
    old, new = map(Path, args.proof)
    if not (old.is_file() and new.is_file()):
        log.error("file not found: %s / %s", old, new)
        return 2
    try:
        r = run_proof(old, new)
        write_report(r, Path(args.out))
    except Exception:  # noqa: BLE001
        log.exception("proof: failed")
        return 1
    log.info("proof: %d differences, %d instructions (%s) -> %s", len(r.diffs), len(r.checks),
             ", ".join(f"{c.label}" for c in r.checks), args.out)
    return 0


def run(argv: list[str]) -> int:
    if "--proof" in argv:
        return run_proof_cli(argv)
    try:
        args = parse_args(argv)
    except (argparse.ArgumentError, SystemExit) as e:
        log.error("invalid arguments: %s", e)
        return 2
    formats = {f.strip() for f in args.formats.split(",") if f.strip()}
    if not formats or formats - FORMATS:
        log.error("unknown formats: %s (use %s)", args.formats, ",".join(sorted(FORMATS)))
        return 2
    if not model_installed():
        log.error("OCR model is not installed; start the app once to install it")
        return 1

    files: list[Path] = []
    for a in args.convert:
        p = Path(a)
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.is_file() and is_supported(f))
        elif p.is_file() and is_supported(p):
            files.append(p)
        else:
            log.warning("skip (not found or unsupported): %s", p)
    settings = BatchSettings(Path(args.out), markdown="md" in formats, text="txt" in formats,
                             excel="xlsx" in formats, overwrite=args.overwrite,
                             searchable_pdf="pdf" in formats)
    engine = Engine()
    failed = 0
    for f in files:
        try:
            r = engine.convert(f, ConvertOptions(reread=not args.no_reread))
            saved, skipped = save_batch([BatchItem(f, r.markdown, r.tables, r)], settings)
            log.info("cli: %s -> %s (skipped %d)", f, [s.name for s in saved], len(skipped))
        except Exception:  # noqa: BLE001 - 1ファイルの失敗で全体を止めない
            failed += 1
            log.exception("cli: failed %s", f)
    log.info("cli: done %d files, %d failed", len(files), failed)
    return 1 if failed or not files else 0
