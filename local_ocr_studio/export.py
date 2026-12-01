"""表・テキストのファイル出力。"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Iterable, Union

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

_NUMBER = re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")
_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")


def rows_to_tsv(rows: list[list[str]]) -> str:
    return "\n".join("\t".join(c.replace("\t", " ").replace("\n", " ") for c in r) for r in rows)


def write_csv(rows: list[list[str]], path: Path) -> None:
    # BOM 付き UTF-8 にすると Excel で開いても文字化けしない
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def _cell_value(text: str) -> Union[str, int, float]:
    """「1,234」のような純粋な数値は数値として書き込む(先頭ゼロの番号は文字列のまま)。"""
    t = text.strip()
    if not _NUMBER.match(t) or (len(t) > 1 and t.startswith("0") and not t.startswith("0.")):
        return text
    n = float(t.replace(",", ""))
    return int(n) if n.is_integer() and "." not in t else n


def sheet_title(name: str, used: set[str]) -> str:
    base = _INVALID_SHEET_CHARS.sub("_", name)[:28] or "Sheet"
    title, i = base, 2
    while title in used:
        title, i = f"{base}_{i}", i + 1
    used.add(title)
    return title


def write_xlsx(tables: Iterable[tuple[str, list[list[str]]]], path: Path) -> int:
    """(シート名, 行) の並びを1つのブックに書く。書いたシート数を返す。"""
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for name, rows in tables:
        ws = wb.create_sheet(sheet_title(name, used))
        for r, row in enumerate(rows, 1):
            for c, text in enumerate(row, 1):
                cell = ws.cell(r, c, _cell_value(text))
                if isinstance(cell.value, (int, float)):
                    cell.number_format = "#,##0" if isinstance(cell.value, int) else "#,##0.##"
        if rows:
            for cell in ws[1]:
                cell.font = Font(bold=True)
        for c in range(1, max((len(r) for r in rows), default=0) + 1):
            width = max((len(str(r[c - 1])) for r in rows if len(r) >= c), default=4)
            ws.column_dimensions[get_column_letter(c)].width = min(60, max(6, width * 2 + 2))
    if not wb.sheetnames:
        return 0
    wb.save(path)
    return len(wb.sheetnames)
