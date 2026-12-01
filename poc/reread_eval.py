"""低信頼度の行を CJK / Latin 両方の認識器で読み直すと精度が上がるかを測る。

OCRia-nano-1 は行ごとに認識器を1つ選ぶ。CJK 認識器は ASCII を含むが ¥ を含まず、
Latin 認識器は ¥ を含むが日本語を含まない。そこで信頼度 < 0.95 の行だけ両方で読み直し、
平均信頼度が最も高い読みを採用する。
"""
import io
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort
from liteparse import LiteParse
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluate import cer  # noqa: E402

D = os.path.join(os.environ["LOCALAPPDATA"], "liteparse", "models", "ocria-nano")
SAMPLES = Path(__file__).resolve().parent / "samples"
DPI = 250
THRESH = 0.95
MARGIN = 0.02


def load(name):
    s = ort.InferenceSession(os.path.join(D, f"{name}.onnx"), providers=["CPUExecutionProvider"])
    return s, json.load(open(os.path.join(D, f"{name}.charset.json"), encoding="utf-8"))


MODELS = {n: load(n) for n in ("rec_cjk", "rec_latin")}


def recognize(img, name):
    s, cs = MODELS[name]
    g = img.convert("L")
    w = max(8, round(g.width * 32 / g.height))
    x = (np.asarray(g.resize((w, 32), Image.BILINEAR), dtype=np.float32) / 255.0)[None, None]
    ids, conf = s.run(None, {"x": x})
    out, confs, prev = [], [], 0
    for i, c in zip(ids[0], conf[0]):
        if i != prev and i != 0:
            out.append(cs[i - 1])
            confs.append(float(c))
        prev = i
    return "".join(out), (float(np.mean(confs)) if confs else 0.0)


def cjk_count(s):
    return sum(1 for ch in s if '぀' <= ch <= 'ヿ' or '㐀' <= ch <= '鿿' or '가' <= ch <= '힯')


def crop(img, it, pad=3):
    s = DPI / 72
    return img.crop((max(0, int(it.x * s) - pad), max(0, int(it.y * s) - pad),
                     int((it.x + it.width) * s) + pad, int((it.y + it.height) * s) + pad))


def main():
    truths = json.loads((SAMPLES / "ground_truth.json").read_text(encoding="utf-8"))
    p = LiteParse(ocr_backend="ocria-nano", keep_headers_footers=True, dpi=DPI, quiet=True)
    print(f"{'file':24} {'before':>7} {'after':>7} {'reread':>7} {'extra':>7}")
    for pdf in sorted(SAMPLES.glob("*_scan.pdf")):
        page = p.parse(str(pdf)).pages[0]
        img = Image.open(io.BytesIO(p.screenshot(str(pdf), page_numbers=[1])[0].image_bytes))
        before, after, changes = [], [], []
        t0 = time.perf_counter()
        n = 0
        for it in page.text_items:
            before.append(it.text)
            text = it.text
            if it.confidence is not None and it.confidence < THRESH:
                n += 1
                cands = [(m, *recognize(crop(img, it), m)) for m in MODELS]
                # Latin は日本語を出せない。元の読みに漢字かなが2文字以上あれば Latin の読みは採らない
                ok = [(t, c) for m, t, c in cands if m == "rec_cjk" or cjk_count(it.text) <= 1]
                best_text, best_conf = max(ok, key=lambda c: c[1]) if ok else (it.text, 0.0)
                if best_conf > it.confidence + MARGIN and best_text != it.text:
                    changes.append((it.text, best_text, it.confidence, best_conf))
                    text = best_text
            after.append(text)
        extra = time.perf_counter() - t0
        truth = "".join(truths[pdf.stem])
        print(f"{pdf.stem:24} {cer(truth, ''.join(before)):7.1%} {cer(truth, ''.join(after)):7.1%} "
              f"{n:7d} {extra:6.2f}s")
        for old, new, c0, c1 in changes:
            print(f"    {c0:.2f} {old[:34]!r}\n -> {c1:.2f} {new[:34]!r}")


if __name__ == "__main__":
    main()
