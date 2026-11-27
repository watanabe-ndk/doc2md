"""シート内の矩形データ領域の検出(要件4.7、4.11、16.12、16.13)。

完全な空行(全セルが空)と完全な空列で区切られた矩形領域を検出し、
上から下、同じ高さなら左から右の順に返す。
空白文字のみのセルは「文字を含む」ため空とみなさない(原文の文字を失わない)。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from doc2md.model import ExclusionRecord

Grid = Sequence[Sequence["str | None"]]


@dataclass
class Region:
    """矩形データ領域。インデックスは0始まり、end は含まない。"""

    top: int
    left: int
    bottom: int
    right: int
    rows: list[list[str | None]] = field(default_factory=list)


@dataclass
class RegionDetectionResult:
    regions: list[Region]
    exclusions: list[ExclusionRecord]


def _is_empty(value: str | None) -> bool:
    return value is None or value == ""


def _runs(flags: list[bool]) -> list[tuple[int, int]]:
    """True の連続区間を (start, end_exclusive) のリストで返す。"""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for i, flag in enumerate(flags):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(flags)))
    return runs


def detect_regions(grid: Grid, sheet_name: str = "") -> RegionDetectionResult:
    """grid(行のリスト)から矩形データ領域と除外記録を返す。

    除外記録は完全空行・完全空列ごとに1件(category は empty_row / empty_column、
    location は「シート名!行N」「シート名!列N」、1始まり)。全セルが空のため excerpt は None。
    """
    n_rows = len(grid)
    n_cols = max((len(r) for r in grid), default=0)

    def cell(r: int, c: int) -> str | None:
        row = grid[r]
        return row[c] if c < len(row) else None

    row_filled = [any(not _is_empty(cell(r, c)) for c in range(n_cols)) for r in range(n_rows)]
    col_filled = [any(not _is_empty(cell(r, c)) for r in range(n_rows)) for c in range(n_cols)]

    prefix = f"{sheet_name}!" if sheet_name else ""
    exclusions: list[ExclusionRecord] = []
    for r, filled in enumerate(row_filled):
        if not filled:
            exclusions.append(ExclusionRecord("empty_row", None, f"{prefix}行{r + 1}"))
    for c, filled in enumerate(col_filled):
        if not filled:
            exclusions.append(ExclusionRecord("empty_column", None, f"{prefix}列{c + 1}"))

    regions: list[Region] = []
    for top, bottom in _runs(row_filled):  # 上から下
        band_cols = [
            any(not _is_empty(cell(r, c)) for r in range(top, bottom)) for c in range(n_cols)
        ]
        for left, right in _runs(band_cols):  # 左から右
            rows = [[cell(r, c) for c in range(left, right)] for r in range(top, bottom)]
            regions.append(Region(top, left, bottom, right, rows))
    return RegionDetectionResult(regions, exclusions)
