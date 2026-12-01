"""OCR結果テキストの後処理。"""
from __future__ import annotations

import re
import unicodedata

# 康熙部首(U+2F00–U+2FD5)・CJK部首補助(U+2E80–U+2EF3)。
# OCRia-nano-1 は「用」を「⽤」(U+2F64) のように部首の文字で出すことがある。
# 全角記号まで半角になる NFKC を全体にかけたくないので、この範囲だけ変換する。
_RADICALS = re.compile("[⺀-⻳⼀-⿕]")


def normalize_radicals(text: str) -> str:
    return _RADICALS.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text)


_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")
_HEADING = re.compile(r"^#{1,6}\s+")


def markdown_to_plain(md: str) -> str:
    """Markdown をプレーンテキストにする。表はタブ区切りにして Excel に貼れる形にする。"""
    out = []
    for line in md.splitlines():
        stripped = line.strip()
        if _TABLE_SEPARATOR.match(stripped) and "|" in stripped:
            continue
        if stripped.startswith("|") and stripped.endswith("|") and len(stripped) > 1:
            cells = [c.strip().replace("\\\\", "\\").replace("\\|", "|") for c in stripped[1:-1].split("|")]
            out.append("\t".join(cells))
            continue
        out.append(_HEADING.sub("", line))
    return "\n".join(out)
