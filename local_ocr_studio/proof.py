"""校正チェック: 2つの版の文言比較と、指示書(PDF注釈)の修正指示が新しい版に反映されたかの確認。

GUI 非依存。文字は PDF の文字レイヤーを優先し、無い部分だけ OCR(OCRia-nano-1)で補う。
ラベルのデザインでは縦書きや斜めの英字が本文の途中に1文字ずつ混ざるため、本文(横書き)・縦書き・
斜めの文字を分けて比較の単位(Unit)を作る。
"""
from __future__ import annotations

import difflib
import math
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from liteparse import LiteParse

from .export import write_xlsx
from .layout import Box
from .text_utils import normalize_radicals

MATCH_RATIO = 0.6  # これ以上似ていれば「同じ箇所の変更」とみなす
REFLECTED = 0.95  # 指示の文字がこの割合以上見つかれば反映済み
PARTIAL = 0.6
MIN_PIECE = 4  # 指示の照合で使う最短の一致文字数
VISUAL_WORDS = ("差し替え", "差替", "削除", "移動", "太い", "細い", "大きく", "小さく", "色", "位置",
                "レイアウト", "ピクトグラム", "マーク", "ロゴ", "画像", "イラスト", "写真", "入れ替え")
ALTERNATIVE = re.compile(r"\s*(?:または|もしくは|or)\s*", re.I)


def norm(s: str) -> str:
    """比較用の正規化: 全角半角・空白・改行の違いを無視する。"""
    return "".join(unicodedata.normalize("NFKC", normalize_radicals(s)).split())


@dataclass
class Unit:
    """比較の単位: 横書きの1行、縦書きの1列、斜めの文字列のいずれか。"""
    page: int
    box: Box
    text: str
    kind: str = "line"  # line / vertical / rotated
    ocr: bool = False  # OCR で読んだ(誤認識の可能性がある)

    @property
    def key(self) -> str:
        return norm(self.text)


@dataclass
class Annotation:
    page: int
    box: Box
    text: str


@dataclass
class DocText:
    path: Path
    page_sizes: list[tuple[float, float]]
    units: list[Unit]
    annotations: list[Annotation] = field(default_factory=list)

    def flow_text(self) -> str:
        return "".join(u.key for u in self.units)


def _union(boxes: list[Box]) -> Box:
    x0 = min(b.x for b in boxes)
    y0 = min(b.y for b in boxes)
    x1 = max(b.x + b.w for b in boxes)
    y1 = max(b.y + b.h for b in boxes)
    return Box(x0, y0, x1 - x0, y1 - y0)


def _vertical_runs(items: list[Any]) -> list[list[Any]]:
    """中心の x が揃って縦に3文字以上並ぶ1文字の項目を、縦書きの列として取り出す。"""
    singles = [t for t in items if len(t.text.strip()) == 1]
    cols: dict[int, list[Any]] = defaultdict(list)
    for t in singles:
        cols[round((t.x + t.width / 2) / 3)].append(t)
    runs, used = [], set()
    for k in sorted(cols):
        group = [t for kk in (k - 1, k, k + 1) for t in cols.get(kk, []) if id(t) not in used]
        group.sort(key=lambda t: t.y)
        run: list[Any] = []
        for t in group:
            if run and not (0 <= t.y - run[-1].y <= max(t.height, run[-1].height) * 1.6):
                if len(run) >= 3:
                    runs.append(run)
                    used.update(id(x) for x in run)
                run = []
            run.append(t)
        if len(run) >= 3:
            runs.append(run)
            used.update(id(x) for x in run)
    return runs


def units_of_page(page_num: int, items: list[Any]) -> list[Unit]:
    units: list[Unit] = []
    straight = [t for t in items if t.text.strip() and not round(t.rotation or 0)]
    rotated: dict[int, list[Any]] = defaultdict(list)
    for t in items:
        if t.text.strip() and round(t.rotation or 0):
            rotated[round(t.rotation)].append(t)
    vertical = _vertical_runs(straight)
    in_vertical = {id(t) for run in vertical for t in run}
    def is_ocr(group) -> bool:  # confidence があるのは OCR で読んだ文字
        return any(t.confidence is not None for t in group)

    for t in straight:
        if id(t) not in in_vertical:
            units.append(Unit(page_num, Box(t.x, t.y, t.width, t.height), normalize_radicals(t.text.strip()),
                              ocr=is_ocr([t])))
    for run in vertical:
        units.append(Unit(page_num, _union([Box(t.x, t.y, t.width, t.height) for t in run]),
                          normalize_radicals("".join(t.text.strip() for t in run)), "vertical", is_ocr(run)))
    for angle, group in rotated.items():  # 斜めの文字は角度ごとに1つの文字列にまとめる
        rad = math.radians(angle)  # rotation は左上原点で時計回り。文字の進む向き (cos, sin) に沿って並べる
        group.sort(key=lambda t: t.x * math.cos(rad) + t.y * math.sin(rad))
        units.append(Unit(page_num, _union([Box(t.x, t.y, t.width, t.height) for t in group]),
                          normalize_radicals("".join(t.text for t in group)).strip(), "rotated", is_ocr(group)))
    return units


class ProofReader:
    """文書から比較用の文字と注釈を読む。parser はモデル読み込みを使い回すため保持する。"""

    def __init__(self, use_ocr: bool = True) -> None:
        self._ocr = dict(ocr_backend="ocria-nano") if use_ocr else dict(ocr_enabled=False)
        self._parsers: dict[Optional[str], LiteParse] = {}

    def _parser(self, password: Optional[str]) -> LiteParse:
        if password not in self._parsers:
            self._parsers[password] = LiteParse(extract_text_metadata=True, extract_annotations=True,
                                                keep_headers_footers=True, password=password,
                                                quiet=True, **self._ocr)
        return self._parsers[password]

    def read(self, path: Path, password: Optional[str] = None) -> DocText:
        result = self._parser(password).parse(path)
        units, notes, sizes = [], [], []
        for p in result.pages:
            sizes.append((p.width, p.height))
            units += units_of_page(p.page_num, p.text_items or [])
            for a in p.annotations or []:
                if a.subtype in ("freetext", "text") and (a.contents or "").strip():
                    notes.append(Annotation(p.page_num, Box.of(a.rect), a.contents.replace("\r", "\n").strip()))
        return DocText(path, sizes, units, notes)


# ---------- 版の比較 ----------
@dataclass
class Segment:
    text: str
    op: str  # equal / delete / insert


@dataclass
class Difference:
    kind: str  # changed / removed / added
    old: Optional[Unit]
    new: Optional[Unit]
    segments_old: list[Segment] = field(default_factory=list)
    segments_new: list[Segment] = field(default_factory=list)

    @property
    def label(self) -> str:
        return {"changed": "変更", "removed": "削除", "added": "追加"}[self.kind]

    @property
    def from_ocr(self) -> bool:
        """どちらかが OCR で読んだ文字(誤認識による見かけの差分かもしれない)。"""
        return bool((self.old and self.old.ocr) or (self.new and self.new.ocr))


def char_diff(a: str, b: str) -> tuple[list[Segment], list[Segment]]:
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    left, right = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            left.append(Segment(a[i1:i2], "equal"))
            right.append(Segment(b[j1:j2], "equal"))
        else:
            if i2 > i1:
                left.append(Segment(a[i1:i2], "delete"))
            if j2 > j1:
                right.append(Segment(b[j1:j2], "insert"))
    return left, right


def compare(old: DocText, new: DocText) -> list[Difference]:
    """読み順に依存しない比較: 同じ文字の単位は対応済みとし、残りを似ているもの同士で組にする。"""
    remaining_new: dict[str, list[Unit]] = defaultdict(list)
    for u in new.units:
        if u.key:
            remaining_new[u.key].append(u)
    unmatched_old = []
    for u in old.units:
        if not u.key:
            continue
        if remaining_new.get(u.key):
            remaining_new[u.key].pop(0)
        else:
            unmatched_old.append(u)
    unmatched_new = [u for us in remaining_new.values() for u in us]

    diffs: list[Difference] = []
    candidates = []
    for i, a in enumerate(unmatched_old):
        for j, b in enumerate(unmatched_new):
            if a.page != b.page and len(old.page_sizes) == len(new.page_sizes):
                continue
            sm = difflib.SequenceMatcher(None, a.key, b.key, autojunk=False)
            if sm.real_quick_ratio() >= MATCH_RATIO and sm.quick_ratio() >= MATCH_RATIO:
                r = sm.ratio()
                if r >= MATCH_RATIO:
                    candidates.append((r, i, j))
    used_a, used_b = set(), set()
    for r, i, j in sorted(candidates, reverse=True):
        if i in used_a or j in used_b:
            continue
        used_a.add(i)
        used_b.add(j)
        a, b = unmatched_old[i], unmatched_new[j]
        so, sn = char_diff(a.text, b.text)
        if not any(s.op != "equal" and s.text.strip() for s in so + sn):
            continue  # 空白だけの違い
        diffs.append(Difference("changed", a, b, so, sn))
    diffs += [Difference("removed", u, None, [Segment(u.text, "delete")]) for i, u in enumerate(unmatched_old)
              if i not in used_a]
    diffs += [Difference("added", None, u, [], [Segment(u.text, "insert")]) for j, u in enumerate(unmatched_new)
              if j not in used_b]
    diffs.sort(key=lambda d: ((d.old or d.new).page, (d.old or d.new).box.y, (d.old or d.new).box.x))
    return diffs


# ---------- 指示書チェック ----------
@dataclass
class InstructionCheck:
    note: Annotation
    status: str  # reflected / partial / missing / visual
    coverage: float
    missing: str = ""  # 見つからなかった部分
    found: list[Unit] = field(default_factory=list)  # 新しい版で見つかった箇所

    @property
    def label(self) -> str:
        return {"reflected": "反映済み", "partial": "一部のみ", "missing": "未反映", "visual": "目視確認"}[self.status]


def coverage(needle: str, hay: str) -> tuple[float, str]:
    """needle の文字が hay にどれだけ含まれるか(読み順に依存しない)。(割合, 見つからなかった部分)。"""
    if not needle:
        return 1.0, ""
    found = [False] * len(needle)
    pieces = [(0, len(needle))]
    while pieces:
        s, e = pieces.pop()
        if e - s < min(MIN_PIECE, len(needle)):
            continue
        part = needle[s:e]
        m = difflib.SequenceMatcher(None, hay, part, autojunk=False).find_longest_match(0, len(hay), 0, len(part))
        if m.size < min(MIN_PIECE, len(part)):
            continue
        for k in range(s + m.b, s + m.b + m.size):
            found[k] = True
        pieces += [(s, s + m.b), (s + m.b + m.size, e)]
    if sum(found) / len(needle) >= 0.8:
        # 行の折り返しで切れた短い残り(「…すること。」が「こ」「と。」に分かれる等)は、どこかにあれば見つかったとみなす
        for run in re.finditer(r"0+", "".join("1" if f else "0" for f in found)):
            if run.end() - run.start() < MIN_PIECE and needle[run.start():run.end()] in hay:
                for k in range(run.start(), run.end()):
                    found[k] = True
    missing = "".join(ch if not f else "…" for ch, f in zip(needle, found))
    missing = re.sub("…+", "…", missing).strip("…")
    return sum(found) / len(needle), missing


def _locate(needle: str, units: list[Unit]) -> list[Unit]:
    """指示の文字を含む(または指示に含まれる)単位。"""
    hits = [u for u in units if len(u.key) >= 2 and (needle in u.key or (len(u.key) >= MIN_PIECE and u.key in needle))]
    if hits:
        return hits[:8]
    best = max(units, key=lambda u: difflib.SequenceMatcher(None, needle, u.key, autojunk=False).ratio(), default=None)
    return [best] if best else []


def check_instructions(instructions: DocText, target: DocText) -> list[InstructionCheck]:
    hay = target.flow_text()
    checks = []
    for note in instructions.annotations:
        alternatives = [a for a in ALTERNATIVE.split(note.text.replace("\n", " ")) if norm(a)]
        if len(alternatives) > 1:  # 「(2-1)B または (3-1)C」: どれか1つがあればよい
            best = max(((coverage(norm(a), hay), a) for a in alternatives), key=lambda x: x[0][0])
            (cov, missing), alt = best
            status = "reflected" if cov >= REFLECTED else ("partial" if cov >= PARTIAL else "missing")
            checks.append(InstructionCheck(note, status, cov, missing, _locate(norm(alt), target.units)))
            continue
        key = norm(note.text)
        cov, missing = coverage(key, hay)
        if cov >= REFLECTED:
            status = "reflected"
        elif any(w in note.text for w in VISUAL_WORDS):
            status = "visual"  # 図や配置の指示は文字では確かめられない
        else:
            status = "partial" if cov >= PARTIAL else "missing"
        found = _locate(key, target.units) if status != "visual" else []
        checks.append(InstructionCheck(note, status, cov, missing, found))
    return checks


# ---------- まとめとレポート ----------
@dataclass
class ProofResult:
    old: DocText
    new: DocText
    diffs: list[Difference]
    checks: list[InstructionCheck]
    old_images: list[bytes] = field(default_factory=list)
    new_images: list[bytes] = field(default_factory=list)


def run_proof(old: Path, new: Path, reader: Optional[ProofReader] = None) -> ProofResult:
    reader = reader or ProofReader()
    a, b = reader.read(old), reader.read(new)
    return ProofResult(a, b, compare(a, b), check_instructions(a, b))


def write_report(r: ProofResult, path: Path) -> None:
    def seg(segments):
        return "".join(f"[{s.text}]" if s.op != "equal" else s.text for s in segments)

    diffs = [["No", "種別", "ページ", "基準", "比較対象", "OCR由来"]]
    for i, d in enumerate(r.diffs, 1):
        diffs.append([str(i), d.label, str((d.old or d.new).page), seg(d.segments_old), seg(d.segments_new),
                      "OCR（要確認）" if d.from_ocr else ""])
    checks = [["No", "判定", "一致率", "修正指示", "見つからない部分", "該当箇所"]]
    for i, c in enumerate(r.checks, 1):
        checks.append([str(i), c.label, f"{c.coverage:.0%}", c.note.text.replace("\n", " "), c.missing,
                       " / ".join(u.text for u in c.found[:3])])
    info = [["項目", "内容"], ["基準", str(r.old.path)], ["比較対象", str(r.new.path)],
            ["差分の表記", "[ ] で囲んだ部分が変わった文字"]]
    write_xlsx([("概要", info), ("文言の差分", diffs), ("指示書チェック", checks)], path)
