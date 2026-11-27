"""PDFレイアウト補助関数(要件6.1〜6.5、6.9、9.6)。

読み順ソート、段組検出、見出しレベル量子化、ヘッダー・フッター検出、
表の結合セル処理を提供する。いずれも座標・数値のみで判断し、
文字列は一切変更しない(strip/normalize等を呼ばない)。
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from doc2md.model import Cell, ExclusionRecord
from doc2md.parsers.bullet_markers import is_marker_only as _bullet_is_marker_only

MAX_HEADING_LEVELS = 6
HEADER_FOOTER_MIN_PAGES = 3
HEADER_FOOTER_RATIO = 0.8
POSITION_TOLERANCE = 0.01  # ページ高さに対する相対位置の許容差


@dataclass(frozen=True)
class TextItem:
    """座標付きテキスト要素。座標はページ左上原点(top は上端からの距離)。"""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float = 0.0


# ---------------------------------------------------------------- 読み順

def _line_groups(items: Sequence[TextItem]) -> list[list[TextItem]]:
    """上から下へ行にまとめる。縦方向の重なりが小さい要素は別行とする。"""
    ordered = sorted(items, key=lambda i: (i.top, i.x0))
    lines: list[list[TextItem]] = []
    line_top = line_bottom = 0.0
    for item in ordered:
        if lines:
            overlap = min(line_bottom, item.bottom) - max(line_top, item.top)
            height = min(line_bottom - line_top, item.bottom - item.top)
            if overlap > 0 and (height <= 0 or overlap >= 0.5 * height):
                lines[-1].append(item)
                line_top = min(line_top, item.top)
                line_bottom = max(line_bottom, item.bottom)
                continue
            if height <= 0 and abs(item.top - line_top) < 1e-9:
                lines[-1].append(item)
                continue
        lines.append([item])
        line_top, line_bottom = item.top, item.bottom
    return lines


def sort_reading_order(items: Sequence[TextItem]) -> list[TextItem]:
    """上から下、同一行は左から右に並べ替える(要件6.1)。"""
    result: list[TextItem] = []
    for line in _line_groups(items):
        result.extend(sorted(line, key=lambda i: i.x0))
    return result


# ---------------------------------------------------------------- 段組

def detect_columns(
    items: Sequence[TextItem], min_gap: float = 12.0, span_ratio: float = 0.6
) -> list[tuple[float, float]]:
    """x座標の区間を併合し、min_gap 以上の空きで区切られた段の (x0, x1) を左から返す。

    ページ内容の全幅に対し span_ratio 以上の幅を持つ要素(見出し等)は段検出から除く。
    """
    if not items:
        return []
    total = max(i.x1 for i in items) - min(i.x0 for i in items)
    narrow = [i for i in items if (i.x1 - i.x0) < span_ratio * total] or list(items)
    merged: list[list[float]] = []
    for x0, x1 in sorted((i.x0, i.x1) for i in narrow):
        if merged and x0 - merged[-1][1] < min_gap:
            merged[-1][1] = max(merged[-1][1], x1)
        else:
            merged.append([x0, x1])
    return [(a, b) for a, b in merged]

def _column_index(item: TextItem, columns: list[tuple[float, float]]) -> int:
    """要素が重なる段の添字。複数にまたがる場合は -1。"""
    hit = [
        n for n, (a, b) in enumerate(columns) if item.x0 < b and item.x1 > a
    ]
    if len(hit) == 1:
        return hit[0]
    return -1 if len(hit) > 1 else 0


def sort_with_columns(
    items: Sequence[TextItem], min_gap: float = 12.0, min_column_items: int = 2
) -> list[TextItem]:
    """段組を考慮した読み順(要件6.5)。左の段から順に、各段は上から下。

    複数段にまたがる要素は区切りとして扱い、その上下で段ごとに読む。
    """
    if not items:
        return []
    columns = detect_columns(items, min_gap)
    if len(columns) <= 1:
        return sort_reading_order(items)
    # 段にまたがる要素(=2つ以上の段区間に重なる)を境界とする
    tagged = [(i, _column_index(i, columns)) for i in items]
    # 各段の要素数が少なすぎる場合は段組とみなさない
    counts = Counter(c for _, c in tagged if c >= 0)
    if sum(1 for n in counts.values() if n >= min_column_items) < 2:
        return sort_reading_order(items)
    result: list[TextItem] = []
    band: list[tuple[TextItem, int]] = []

    def flush() -> None:
        for col in range(len(columns)):
            result.extend(
                sort_reading_order([i for i, c in band if c == col])
            )
        band.clear()

    for item, col in sorted(tagged, key=lambda t: (t[0].top, t[0].x0)):
        if col == -1:
            flush()
            result.append(item)
        else:
            band.append((item, col))
    flush()
    return result


# ---------------------------------------------------------------- 見出し

def body_font_size(sizes: Sequence[tuple[float, int]]) -> float | None:
    """(フォントサイズ, 文字数) の列から最頻サイズを返す。同数なら小さい方。"""
    counter: Counter[float] = Counter()
    for size, weight in sizes:
        counter[round(size, 1)] += weight
    if not counter:
        return None
    top = max(counter.values())
    return min(s for s, n in counter.items() if n == top)


def quantize_heading_levels(
    sizes: Sequence[tuple[float, int]], max_levels: int = MAX_HEADING_LEVELS
) -> dict[float, int]:
    """本文(最頻サイズ)より大きいサイズを大きい順に最大6段階へ量子化する(要件6.2)。

    戻り値のキーは小数第1位に丸めたフォントサイズ、値は見出しレベル(1が最大)。
    本文以下のサイズは含まれない。
    """
    body = body_font_size(sizes)
    if body is None:
        return {}
    larger = sorted({round(s, 1) for s, _ in sizes if round(s, 1) > body}, reverse=True)
    n = len(larger)
    if n == 0:
        return {}
    if n <= max_levels:
        return {s: rank + 1 for rank, s in enumerate(larger)}
    return {s: rank * max_levels // n + 1 for rank, s in enumerate(larger)}


def heading_level_for(size: float, levels: dict[float, int]) -> int | None:
    """フォントサイズに対する見出しレベル。本文なら None。"""
    return levels.get(round(size, 1))


# ---------------------------------------------------------------- ヘッダー・フッター

@dataclass(frozen=True)
class LineItem:
    """ヘッダー・フッター判定用の1行。"""

    text: str
    top: float
    bottom: float


@dataclass
class HeaderFooterResult:
    excluded: dict[int, set[int]]  # ページ添字 -> 除外する行添字
    records: list[ExclusionRecord]


def detect_headers_footers(
    pages: Sequence[Sequence[LineItem]],
    page_heights: Sequence[float],
    min_pages: int = HEADER_FOOTER_MIN_PAGES,
    ratio: float = HEADER_FOOTER_RATIO,
    tolerance: float = POSITION_TOLERANCE,
) -> HeaderFooterResult:
    """全ページの80%以上かつ3ページ以上で同一テキストが同一相対位置に現れる行を検出する(要件6.9)。"""
    total = len(pages)
    result = HeaderFooterResult(excluded={}, records=[])
    if total < min_pages:
        return result
    required = math.ceil(total * ratio)

    # テキスト -> [(相対位置, ページ, 行)]
    by_text: dict[str, list[tuple[float, int, int]]] = {}
    for p, lines in enumerate(pages):
        height = page_heights[p]
        if height <= 0:
            continue
        for n, line in enumerate(lines):
            if line.text == "" or line.text.isspace():
                continue
            by_text.setdefault(line.text, []).append((line.top / height, p, n))

    for text, occ in by_text.items():
        occ.sort()
        group: list[tuple[float, int, int]] = []
        groups: list[list[tuple[float, int, int]]] = []
        for o in occ:
            if group and o[0] - group[0][0] > tolerance:
                groups.append(group)
                group = []
            group.append(o)
        if group:
            groups.append(group)
        for g in groups:
            if len({p for _, p, _ in g}) < required:
                continue
            # 同一ページに複数ある場合は最初の1行のみ対象
            seen: set[int] = set()
            for rel, p, n in sorted(g, key=lambda t: (t[1], t[2])):
                if p in seen:
                    continue
                seen.add(p)
                result.excluded.setdefault(p, set()).add(n)
                result.records.append(
                    ExclusionRecord(
                        category="header" if rel < 0.5 else "footer",
                        excerpt=text,
                        location=f"page {p + 1}",
                    )
                )
    result.records.sort(key=lambda r: (int(r.location.split()[1]), r.category))
    return result


# ---------------------------------------------------------------- 表

def normalize_table_rows(rows: Sequence[Sequence["str | None"]]) -> list[list[Cell]]:
    """pdfplumber の表を結合セル処理して Cell 行列にする(要件6.3、6.4)。

    None(結合範囲の先頭以外)は空文字のセルにし、行数・列数を保持する。
    行の長さが不揃いな場合は最大列数まで空セルで埋める。セル文字は変更しない。
    """
    width = max((len(r) for r in rows), default=0)
    table: list[list[Cell]] = []
    for row in rows:
        out: list[Cell] = []
        for value in row:
            if value is None:
                out.append(Cell(text="", is_merge_origin=False))
            else:
                out.append(Cell(text=value))
        while len(out) < width:
            out.append(Cell(text="", is_merge_origin=False))
        table.append(out)
    return table


# ---------------------------------------------------------------- 段落行の連結

PARA_GAP_RATIO = 0.5  # 行間(top - 直前の bottom)の上限。size に対する比
RIGHT_EDGE_TOLERANCE = 1.5  # 直前行の x1 が段の右端から離れてよい距離。size に対する比

_LIST_START = re.compile(r"(?:[•・●○■◆\-]|\d{1,3}(?:\.\d{1,3})*[.)]?\s)")


@dataclass(frozen=True)
class ParaLine:
    """段落連結判定用の本文1行。座標はページ左上原点。"""

    text: str
    x0: float
    x1: float
    top: float
    bottom: float
    size: float


def _is_japanese_char(ch: str) -> bool:
    o = ord(ch)
    return (
        0x3000 <= o <= 0x30FF
        or 0x3400 <= o <= 0x4DBF
        or 0x4E00 <= o <= 0x9FFF
        or 0xFF00 <= o <= 0xFFEF
    )


def _starts_list(text: str) -> bool:
    return _LIST_START.match(text.lstrip()) is not None


def _column_right_edge(lines: Sequence[ParaLine], ref: ParaLine) -> float:
    """ref と水平方向に重なる行の x1 の最大値(同じ段の本文の右端)。"""
    return max(
        (l.x1 for l in lines if l.x0 < ref.x1 and l.x1 > ref.x0),
        default=ref.x1,
    )


def _should_join(
    prev: ParaLine,
    nxt: ParaLine,
    right_edge: float,
    gap_ratio: float,
    edge_tolerance: float,
) -> bool:
    gap = nxt.top - prev.bottom
    if gap < 0 or gap >= gap_ratio * prev.size:
        return False
    if round(prev.size, 1) != round(nxt.size, 1):
        return False
    if abs(nxt.x0 - prev.x0) > prev.size:
        return False
    if right_edge - prev.x1 > edge_tolerance * prev.size:
        return False
    if _starts_list(prev.text) or _starts_list(nxt.text):
        return False
    return True


def join_paragraph_lines(
    lines: Sequence[ParaLine],
    gap_ratio: float = PARA_GAP_RATIO,
    edge_tolerance: float = RIGHT_EDGE_TOLERANCE,
) -> list[list[int]]:
    """読み順の本文行を、同じ段落に属する行の添字グループに分ける(要件2.4)。

    グループは入力順で連続し、全添字を過不足なく1回ずつ含む。
    """
    groups: list[list[int]] = []
    for n, line in enumerate(lines):
        if groups:
            prev = lines[groups[-1][-1]]
            edge = _column_right_edge(lines, prev)
            if _should_join(prev, line, edge, gap_ratio, edge_tolerance):
                groups[-1].append(n)
                continue
        groups.append([n])
    return groups


def join_line_texts(texts: Sequence[str]) -> str:
    """行の文字列を連結する。両側が日本語なら空白なし、それ以外は半角空白1つ。

    行の文字は変更しない。境界にすでに空白があれば追加しない。
    """
    out = ""
    for text in texts:
        if out and text:
            a, b = out[-1], text[0]
            if not (a.isspace() or b.isspace()) and not (
                _is_japanese_char(a) and _is_japanese_char(b)
            ):
                out += " "
        out += text
    return out


# ---------------------------------------------------------------- 箇条書きマーカー

def is_marker_only(text: str) -> bool:
    """空白を除くと箇条書き記号1文字だけの行なら真。文字列は変更しない。"""
    return _bullet_is_marker_only(text)


def pair_bullet_markers(
    items: Sequence[TextItem],
) -> tuple[list[tuple[int, int]], list[int]]:
    """マーカー行と、縦位置がほぼ等しく右側にある本文行を一対一で対応づける。

    戻り値は (マーカー添字, 本文添字) の組と、対応づけられなかったマーカー添字。
    候補は水平距離が最小のものから採用する。
    """
    markers = [n for n, i in enumerate(items) if is_marker_only(i.text)]
    bodies = [
        n for n, i in enumerate(items) if i.text.strip() and not is_marker_only(i.text)
    ]
    candidates: list[tuple[float, float, int, int]] = []
    for m in markers:
        mi = items[m]
        mc = (mi.top + mi.bottom) / 2
        for b in bodies:
            bi = items[b]
            if bi.x0 < mi.x1 - 1:
                continue
            bc = (bi.top + bi.bottom) / 2
            # 縦方向の範囲が重なる行を同じ行とみなす(ベースラインのずれを許容)
            overlap = min(mi.bottom, bi.bottom) - max(mi.top, bi.top)
            if overlap > 0:
                candidates.append((bi.x0 - mi.x1, abs(mc - bc), m, b))
    candidates.sort()
    used_m: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, _, m, b in candidates:
        if m in used_m or b in used_b:
            continue
        used_m.add(m)
        used_b.add(b)
        pairs.append((m, b))
    pairs.sort()
    return pairs, [m for m in markers if m not in used_m]


# ---------------------------------------------------------------- 図形内テキスト

def sort_figure_text(items: Sequence[TextItem]) -> list[TextItem]:
    """図形内テキストを上から下、左から右の順に並べる(要件9.6)。"""
    return sort_reading_order(items)
