"""Step 0: 日本語テスト用PDFを生成する。

スキャン相当(画像のみ・文字レイヤーなし)のPDFと、正解テキスト(ground truth)を
poc/samples/ に書き出す。比較用に文字レイヤー付きPDFも1つ作る。
"""
from __future__ import annotations

import io
import json
import random
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).parent / "samples"
FONTS = Path("C:/Windows/Fonts")
DPI = 200
W, H = int(8.27 * DPI), int(11.69 * DPI)  # A4
MARGIN = 150


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def new_page() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("L", (W, H), 255)
    return img, ImageDraw.Draw(img)


def draw_lines(d, lines, f, x=MARGIN, y=MARGIN, gap=1.6):
    for line in lines:
        d.text((x, y), line, font=f, fill=0)
        y += int(f.size * gap)
    return y


# ---------- 1. 社内文書(明朝・横書き) ----------
MEMO = [
    "令和八年十一月二十日",
    "総務部各位",
    "情報システム課",
    "年末年始の社内システム停止について",
    "平素より業務へのご協力をいただき、誠にありがとうございます。",
    "下記の日程で、基幹システムの定期保守作業を実施いたします。",
    "作業期間中は勤怠管理および経費精算システムがご利用いただけません。",
    "停止期間：十二月二十九日（火）午後六時から一月四日（月）午前八時まで",
    "対象：勤怠管理、経費精算、社内ポータル、ファイル共有サーバー",
    "緊急の連絡は内線一二三四番、または情報システム課までお願いします。",
    "ご不便をおかけしますが、何卒ご理解のほどよろしくお願い申し上げます。",
    "以上",
]


def page_memo():
    img, d = new_page()
    draw_lines(d, MEMO, font("msmincho.ttc", 40), gap=1.9)
    return img, MEMO


# ---------- 2. 請求書(ゴシック・表) ----------
INV_HEAD = ["御請求書", "株式会社サンプル商事 御中", "請求番号：INV-2026-0451", "発行日：2026年11月30日"]
INV_ROWS = [
    ["品名", "数量", "単価", "金額"],
    ["ノートパソコン保守契約", "3", "¥12,000", "¥36,000"],
    ["クラウドストレージ月額", "10", "¥1,500", "¥15,000"],
    ["出張設定作業費", "2", "¥8,800", "¥17,600"],
    ["USB-Cドッキングステーション", "5", "¥9,980", "¥49,900"],
    ["小計", "", "", "¥118,500"],
    ["消費税（10%）", "", "", "¥11,850"],
    ["合計", "", "", "¥130,350"],
]
INV_FOOT = ["お振込期限：2026年12月25日", "振込先：さくら銀行 本店営業部 普通 1234567"]


def page_invoice():
    img, d = new_page()
    y = draw_lines(d, INV_HEAD[:1], font("YuGothB.ttc", 64))
    y = draw_lines(d, INV_HEAD[1:], font("YuGothM.ttc", 36), y=y + 30)
    f = font("YuGothM.ttc", 34)
    cols = [MARGIN, MARGIN + 640, MARGIN + 820, MARGIN + 1080, W - MARGIN]
    rh = 80
    top = y + 60
    for r, row in enumerate(INV_ROWS):
        yy = top + r * rh
        d.line((cols[0], yy, cols[-1], yy), fill=0, width=3)
        for c, cell in enumerate(row):
            d.text((cols[c] + 15, yy + 20), cell, font=f, fill=0)
    bottom = top + len(INV_ROWS) * rh
    d.line((cols[0], bottom, cols[-1], bottom), fill=0, width=3)
    for x in cols:
        d.line((x, top, x, bottom), fill=0, width=3)
    draw_lines(d, INV_FOOT, f, y=bottom + 60)
    truth = INV_HEAD + [" ".join(c for c in row if c) for row in INV_ROWS] + INV_FOOT
    return img, truth


# ---------- 3. 日英混在の技術メモ(メイリオ) ----------
TECH = [
    "開発メモ：OCRパイプラインの検証",
    "Python 3.12 と ONNX Runtime 1.31 を使い、CPU のみで推論する。",
    "入力は PDF / PNG / JPEG で、出力は Markdown と JSON を想定。",
    "Batch size = 16, workers = 4 のとき約 27.8 pages/s を目標とする。",
    "注意：PDFium is not thread-safe なので、並列化はプロセス単位で行う。",
    "参考URL：https://developers.llamaindex.ai/liteparse/",
    "課題1. 縦書き文書の精度が未確認（要検証）",
    "課題2. 手書き文字・印影・FAX原稿は対象外とする",
    "The quick brown fox jumps over the lazy dog. 0123456789",
]


def page_tech():
    img, d = new_page()
    draw_lines(d, TECH, font("meiryo.ttc", 34), gap=2.0)
    return img, TECH


# ---------- 4. 縦書き(明朝) ----------
VERT = [
    "吾輩は猫である。名前はまだ無い。",
    "どこで生れたかとんと見当がつかぬ。",
    "何でも薄暗いじめじめした所で",
    "ニャーニャー泣いていた事だけは記憶している。",
    "吾輩はここで始めて人間というものを見た。",
]


def page_vertical():
    img, d = new_page()
    f = font("msmincho.ttc", 52)
    step = int(52 * 1.1)
    x = W - MARGIN - 52
    for line in VERT:
        y = MARGIN + 50
        for ch in line:
            if ch in "。、":
                d.text((x + 25, y - 20), ch, font=f, fill=0)
            elif ch == "ー":
                d.text((x, y), "｜", font=f, fill=0)
            else:
                d.text((x, y), ch, font=f, fill=0)
            y += step
        x -= int(52 * 2.0)
    return img, VERT


# ---------- スキャン劣化 ----------
def degrade(img: Image.Image, strength: float, seed: int) -> Image.Image:
    rnd = random.Random(seed)
    img = img.rotate(rnd.uniform(-0.8, 0.8) * strength, fillcolor=255, resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(0.6 * strength))
    px = img.load()
    for _ in range(int(W * H * 0.002 * strength)):
        px[rnd.randrange(W), rnd.randrange(H)] = rnd.choice((0, 255))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=int(85 - 25 * strength))
    return Image.open(buf)


def save_image_pdf(img: Image.Image, path: Path):
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=92)
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path)


def save_text_pdf(lines, path: Path):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="mincho", fontfile=str(FONTS / "msmincho.ttc"))
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontname="mincho", fontsize=12)
        y += 22
    doc.subset_fonts()  # 使う文字だけ埋め込む(フォント丸ごとだと約10MB)
    doc.save(path, garbage=4, deflate=True)


def main():
    OUT.mkdir(exist_ok=True)
    truths = {}
    cases = {
        "01_memo": page_memo,
        "02_invoice_table": page_invoice,
        "03_mixed_jp_en": page_tech,
        "04_vertical": page_vertical,
    }
    for i, (name, fn) in enumerate(cases.items()):
        img, truth = fn()
        save_image_pdf(degrade(img, 0.5, i), OUT / f"{name}_scan.pdf")
        truths[f"{name}_scan"] = truth
    # 強めの劣化(古いコピー・FAX相当)
    img, truth = page_memo()
    save_image_pdf(degrade(img, 1.6, 99), OUT / "05_memo_bad_scan.pdf")
    truths["05_memo_bad_scan"] = truth
    # 文字レイヤー付き(OCR不要ページの判定確認用)
    save_text_pdf(MEMO, OUT / "06_memo_textlayer.pdf")
    truths["06_memo_textlayer"] = MEMO
    (OUT / "ground_truth.json").write_text(json.dumps(truths, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written:", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
