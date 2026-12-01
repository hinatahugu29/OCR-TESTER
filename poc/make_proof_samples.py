"""校正チェック用の合成サンプル(架空の製品ラベル)を poc/samples/proof/ に作る。

- label_v1.pdf / label_v2.pdf: 文字レイヤー付き。横書きの本文・縦書き・斜めの英字を含む。v2 は文言を一部変更
- instructions.pdf: v1 に修正指示を FreeText 注釈で書き込んだ指示書
"""
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.annotations import FreeText
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

OUT = Path(__file__).parent / "samples" / "proof"
FONT = "HeiseiKakuGo-W5"
W, H = 595, 842

BODY_V1 = [
    "製品名 サンプルクリーナー",
    "用途 機械部品の油汚れ落とし。",
    "使用上の注意 静電気放電に対する予防措置を取ること。",
    "火気の近くで使用しないこと。",
    "保管方法 直射日光を避けて保管してください。",
    "品質保持期限：4年",
    "品番 000999（1-1）A",
]
BODY_V2 = [
    "製品名 サンプルクリーナー",
    "用途 機械部品の油汚れ落とし。",
    "使用上の注意 静電気放電に対する予防措置を講ずること。",
    "火気の近くで使用しないこと。",
    "保管方法 直射日光を避けて保管してください。",
    "必要に応じて保護手袋を着用すること。",
    "品質保持期限：2年",
    "品番 000999（2-1）B",
]
VERTICAL = "使用前によく振ってください。"


def draw_label(path: Path, body: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=(W, H))
    c.setFont(FONT, 11)
    y = H - 120
    for line in body:
        c.drawString(250, y, line)
        y -= 22
    c.setFont(FONT, 12)  # 縦書き: 1文字ずつ縦に並べる
    for i, ch in enumerate(VERTICAL):
        c.drawString(90, H - 140 - i * 15, ch)
    c.saveState()  # 斜めの英字
    c.translate(150, 300)
    c.rotate(70)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(0, 0, "Super clean formula")
    c.restoreState()
    c.showPage()
    c.save()


def add_instructions(src: Path, dst: Path) -> None:
    writer = PdfWriter(clone_from=PdfReader(str(src)))
    notes = [
        ("必要に応じて保護手袋を着用すること。", (380, 420, 560, 450)),
        ("2年", (420, 380, 470, 400)),
        ("(2-1)B\rまたは\r(3-1)C", (420, 330, 500, 370)),
        ("注意マークを差し替え（線が太い）", (60, 60, 240, 90)),
        ("保管中は錆の発生しやすい場所に置かないこと。", (60, 100, 300, 130)),
    ]
    for text, rect in notes:
        writer.add_annotation(0, FreeText(text=text, rect=rect, font_size="9pt"))
    with open(dst, "wb") as f:
        writer.write(f)


def main() -> None:
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    OUT.mkdir(parents=True, exist_ok=True)
    draw_label(OUT / "label_v1.pdf", BODY_V1)
    draw_label(OUT / "label_v2.pdf", BODY_V2)
    add_instructions(OUT / "label_v1.pdf", OUT / "instructions.pdf")
    print("written:", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
