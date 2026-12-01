"""実データで OCR 精度を測る: 文字レイヤーのある PDF をあえて画像にして OCR し、文字レイヤーを正解として比べる。

読み順の違いで不当に低く出ないよう、正解の各行について OCR 結果の中で最も近い行との一致率を取る。
usage: python poc/real_ocr_accuracy.py <pdf>...   (出力は表示のみ。実データの中身は保存しない)
"""
import difflib
import sys
import tempfile
from pathlib import Path

from liteparse import LiteParse

from local_ocr_studio.engine import ConvertOptions, Engine


def lines_of(pages):
    return [t.text.strip() for p in pages for t in p.text_items if len(t.text.strip()) >= 4]


def score(truth, ocr):
    ratios = []
    for t in truth:
        cand = difflib.get_close_matches(t, ocr, n=1, cutoff=0)
        ratios.append(difflib.SequenceMatcher(None, t, cand[0]).ratio() if cand else 0.0)
    exact = sum(r == 1.0 for r in ratios) / len(ratios)
    good = sum(r >= 0.9 for r in ratios) / len(ratios)
    return sum(ratios) / len(ratios), exact, good


def main(pdfs):
    engine = Engine()
    text_parser = LiteParse(ocr_enabled=False, quiet=True)
    shot = LiteParse(ocr_enabled=False, dpi=250, quiet=True)
    print(f"{'file':44} {'lines':>5} | {'mean':>5} {'exact':>6} {'>=0.9':>6} | reread: {'mean':>5} {'exact':>6} {'>=0.9':>6}")
    with tempfile.TemporaryDirectory() as tmp:
        for f in map(Path, pdfs):
            truth = lines_of(text_parser.parse(str(f)).pages)
            png = Path(tmp) / "page.png"
            png.write_bytes(shot.screenshot(str(f), page_numbers=[1])[0].image_bytes)
            res = {}
            for reread in (False, True):
                r = engine.convert(png, ConvertOptions(reread=reread))
                ocr = [ln.text.strip() for p in r.pages for ln in p.ocr_lines]
                res[reread] = score(truth, ocr)
            a, b = res[False], res[True]
            print(f"{f.name[:44]:44} {len(truth):5d} | {a[0]:5.1%} {a[1]:6.1%} {a[2]:6.1%} |         {b[0]:5.1%} {b[1]:6.1%} {b[2]:6.1%}")


if __name__ == "__main__":
    main(sys.argv[1:])
