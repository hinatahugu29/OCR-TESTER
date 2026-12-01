"""Step 0: OCRia-nano-1 (LiteParse) の日本語精度と速度を測る。

poc/samples/*.pdf を変換し、正解テキストとの文字誤り率(CER)と処理時間を出す。
変換結果は output/poc/ に保存する。
"""
from __future__ import annotations

import json
import time
import unicodedata
from pathlib import Path

from liteparse import LiteParse

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "poc" / "samples"
OUT = ROOT / "output" / "poc"


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    for ch in "|#*-`>":  # Markdownの記号は比較から除く
        s = s.replace(ch, "")
    return "".join(s.split())


def levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(truth: str, hyp: str) -> float:
    t, h = normalize(truth), normalize(hyp)
    return levenshtein(t, h) / max(len(t), 1)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    truths = json.loads((SAMPLES / "ground_truth.json").read_text(encoding="utf-8"))
    md_parser = LiteParse(ocr_backend="ocria-nano", output_format="markdown", keep_headers_footers=True)
    txt_parser = LiteParse(ocr_backend="ocria-nano", output_format="text", keep_headers_footers=True)

    t0 = time.perf_counter()
    md_parser.parse(str(SAMPLES / "01_memo_scan.pdf"))  # ウォームアップ(モデル読み込み)
    print(f"warm-up: {time.perf_counter() - t0:.2f}s\n")

    rows = []
    for pdf in sorted(SAMPLES.glob("*.pdf")):
        name = pdf.stem
        complexity = md_parser.is_complex(str(pdf))
        t0 = time.perf_counter()
        md = md_parser.parse(str(pdf)).text
        elapsed = time.perf_counter() - t0
        txt = txt_parser.parse(str(pdf)).text
        (OUT / f"{name}.md").write_text(md, encoding="utf-8")
        (OUT / f"{name}.txt").write_text(txt, encoding="utf-8")
        truth = "".join(truths[name])
        rows.append((name, cer(truth, txt), elapsed, complexity))

    print(f"{'file':28} {'CER':>7} {'time':>7}  is_complex")
    for name, c, e, cx in rows:
        print(f"{name:28} {c:7.1%} {e:6.2f}s  {cx}")


if __name__ == "__main__":
    main()
