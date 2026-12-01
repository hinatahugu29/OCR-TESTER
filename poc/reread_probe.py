"""認識器の前処理(正規化・白黒の向き)を実験で特定する。

LiteParse が読んだ行の座標でページ画像を切り出し、rec_cjk / rec_latin に直接通して、
どの前処理なら元の読みを再現できるかを比べる。
"""
import io
import json
import os
import sys

import numpy as np
import onnxruntime as ort
from liteparse import LiteParse
from PIL import Image

D = os.path.join(os.environ["LOCALAPPDATA"], "liteparse", "models", "ocria-nano")
DPI = 250


def load(name):
    s = ort.InferenceSession(os.path.join(D, f"{name}.onnx"), providers=["CPUExecutionProvider"])
    cs = json.load(open(os.path.join(D, f"{name}.charset.json"), encoding="utf-8"))
    return s, cs


def decode(ids, conf, cs, blank_first):
    out, confs, prev = [], [], -1
    for i, c in zip(ids, conf):
        if i != prev:
            k = i - 1 if blank_first else i
            if (blank_first and i != 0) or (not blank_first and 0 <= k < len(cs)):
                if 0 <= k < len(cs):
                    out.append(cs[k])
                    confs.append(c)
        prev = i
    return "".join(out), (float(np.mean(confs)) if confs else 0.0)


def crop(page_img, item, pad=2):
    s = DPI / 72
    x0, y0 = max(0, int(item.x * s) - pad), max(0, int(item.y * s) - pad)
    x1, y1 = int((item.x + item.width) * s) + pad, int((item.y + item.height) * s) + pad
    return page_img.crop((x0, y0, x1, y1))


def to_tensor(img, mode):
    g = img.convert("L")
    w = max(8, round(g.width * 32 / g.height))
    a = np.asarray(g.resize((w, 32), Image.BILINEAR), dtype=np.float32) / 255.0
    if mode == "inv01":
        a = 1 - a
    elif mode == "pm1":
        a = a * 2 - 1
    elif mode == "invpm1":
        a = (1 - a) * 2 - 1
    return a[None, None]


def main(pdf):
    p = LiteParse(ocr_backend="ocria-nano", keep_headers_footers=True, dpi=DPI, quiet=True)
    page = p.parse(pdf).pages[0]
    shot = p.screenshot(pdf, page_numbers=[1])[0]
    img = Image.open(io.BytesIO(shot.image_bytes))
    print("page px", img.size, "pts", page.width, page.height)
    models = {n: load(n) for n in ("rec_cjk", "rec_latin")}
    items = page.text_items[:3]
    for mode in ("01", "inv01", "pm1", "invpm1"):
        for blank_first in (True, False):
            hits = 0
            for it in items:
                x = to_tensor(crop(img, it), mode)
                s, cs = models["rec_cjk"]
                ids, conf = s.run(None, {"x": x})
                txt, _ = decode(ids[0], conf[0], cs, blank_first)
                hits += txt == it.text
            print(f"mode={mode:7} blank_first={blank_first}: {hits}/{len(items)} exact")


if __name__ == "__main__":
    main(sys.argv[1])
