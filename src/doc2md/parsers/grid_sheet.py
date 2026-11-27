"""Grid_Sheet (方眼紙) detection and label/value merging for Excel sheets.

Cell text is never modified (no strip/normalize); only the Converter_Notation
separator ": " is added between a label and its value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from doc2md.model import Warning

MIN_GRID_COLUMNS = 5
NARROW_WIDTH_THRESHOLD = 2.5  # character widths
NARROW_COLUMN_RATIO = 0.8
DEFAULT_COLUMN_WIDTH = 8.43
LABEL_VALUE_SEPARATOR = ": "

GridMode = Literal["auto", "force", "off"]


@dataclass
class GridDecision:
    """Result of Grid_Sheet detection, including the data for the report (5.5, 5.6)."""

    sheet_name: str
    is_grid: bool
    auto_result: bool  # result of the width-based rule alone
    mode: GridMode
    override_applied: bool
    column_count: int
    narrow_column_count: int
    width_threshold: float = NARROW_WIDTH_THRESHOLD
    min_columns: int = MIN_GRID_COLUMNS
    narrow_ratio: float = NARROW_COLUMN_RATIO


@dataclass
class LabelValuePair:
    row: int
    label: str
    value: str | None = None  # None when the row item has no right-hand value

    @property
    def text(self) -> str:
        if self.value is None:
            return self.label
        return f"{self.label}{LABEL_VALUE_SEPARATOR}{self.value}"


@dataclass
class GridAnalysis:
    decision: GridDecision
    pairs: list[LabelValuePair] = field(default_factory=list)
    # Set only when the sheet could not be structured (5.8): one entry per
    # non-empty cell, top-to-bottom, left-to-right, text unchanged.
    fallback_lines: list[str] | None = None
    warnings: list[Warning] = field(default_factory=list)


def _default_text(value: Any) -> str:
    return value if isinstance(value, str) else str(value)


def _column_widths(sheet: Any, column_count: int) -> list[float]:
    default = getattr(getattr(sheet, "sheet_format", None), "defaultColWidth", None)
    if not default:
        default = DEFAULT_COLUMN_WIDTH
    widths = [float(default)] * column_count
    for key, dim in sheet.column_dimensions.items():
        width = getattr(dim, "width", None)
        if width is None:
            continue
        lo = getattr(dim, "min", None)
        hi = getattr(dim, "max", None)
        if lo is None or hi is None:
            from openpyxl.utils import column_index_from_string

            lo = hi = column_index_from_string(key)
        for col in range(max(lo, 1), min(hi, column_count) + 1):
            widths[col - 1] = float(width)
    return widths


def is_grid_sheet(sheet: Any, override: GridMode = "auto") -> GridDecision:
    """Decide whether ``sheet`` is a Grid_Sheet.

    Auto rule (5.4): at least 5 columns and at least 80% of columns whose
    width is <= 2.5 characters. ``force``/``off`` override the result (5.6).
    """
    column_count = int(sheet.max_column or 0)
    widths = _column_widths(sheet, column_count) if column_count else []
    narrow = sum(1 for w in widths if w <= NARROW_WIDTH_THRESHOLD)
    auto = (
        column_count >= MIN_GRID_COLUMNS
        and narrow >= NARROW_COLUMN_RATIO * column_count
    )
    if override == "force":
        result, applied = True, True
    elif override == "off":
        result, applied = False, True
    else:
        result, applied = auto, False
    return GridDecision(
        sheet_name=sheet.title,
        is_grid=result,
        auto_result=auto,
        mode=override,
        override_applied=applied,
        column_count=column_count,
        narrow_column_count=narrow,
    )


def _merge_spans(sheet: Any) -> tuple[dict[tuple[int, int], int], set[tuple[int, int]]]:
    """Return (origin -> column span, non-origin cells of merged ranges)."""
    origins: dict[tuple[int, int], int] = {}
    covered: set[tuple[int, int]] = set()
    for rng in sheet.merged_cells.ranges:
        origins[(rng.min_row, rng.min_col)] = rng.max_col - rng.min_col + 1
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                if (r, c) != (rng.min_row, rng.min_col):
                    covered.add((r, c))
    return origins, covered


def _row_items(
    sheet: Any, to_text: Callable[[Any], str]
) -> list[tuple[int, list[str]]]:
    """Per row, group adjacent non-empty cells into items (5.3).

    A merged range counts as one cell spanning its columns; its non-origin
    cells are empty (5.9) and it is always an item boundary: it is never
    concatenated with adjacent cells. Plain adjacent cells in one item are
    concatenated with no separator and no whitespace change.
    """
    origins, covered = _merge_spans(sheet)
    rows: list[tuple[int, list[str]]] = []
    for row in sheet.iter_rows():
        items: list[str] = []
        current: list[str] = []
        next_col = None  # column right after the last cell of the current item
        prev_merged = False
        for cell in row:
            pos = (cell.row, cell.column)
            if pos in covered or cell.value is None:
                continue
            text = to_text(cell.value)
            if text == "":
                continue
            is_merged = pos in origins
            # A merged range is an item boundary: never joined to neighbours.
            if (
                current
                and next_col == cell.column
                and not is_merged
                and not prev_merged
            ):
                current.append(text)
            else:
                if current:
                    items.append("".join(current))
                current = [text]
            prev_merged = is_merged
            next_col = cell.column + origins.get(pos, 1)
        if current:
            items.append("".join(current))
        if items:
            rows.append((row[0].row, items))
    return rows


def merge_label_value_pairs(
    sheet: Any, to_text: Callable[[Any], str] = _default_text
) -> list[LabelValuePair]:
    """Build label/value pairs per row (5.3, 5.7).

    Within a row, items are taken left to right in (label, value) twos; a
    trailing odd item becomes a label without value.
    """
    pairs: list[LabelValuePair] = []
    for row_no, items in _row_items(sheet, to_text):
        for i in range(0, len(items), 2):
            value = items[i + 1] if i + 1 < len(items) else None
            pairs.append(LabelValuePair(row=row_no, label=items[i], value=value))
    return pairs


def flatten_sheet_text(
    sheet: Any, to_text: Callable[[Any], str] = _default_text
) -> list[str]:
    """Fallback (5.8): every non-empty cell value, top-to-bottom, left-to-right.

    Merged ranges contribute their origin value once (5.9).
    """
    _, covered = _merge_spans(sheet)
    lines: list[str] = []
    for row in sheet.iter_rows():
        for cell in row:
            if (cell.row, cell.column) in covered or cell.value is None:
                continue
            text = to_text(cell.value)
            if text != "":
                lines.append(text)
    return lines


def analyze_grid_sheet(
    sheet: Any,
    override: GridMode = "auto",
    to_text: Callable[[Any], str] = _default_text,
) -> GridAnalysis:
    """Detect, then structure a Grid_Sheet or fall back to row-order text.

    A Grid_Sheet is "unstructurable" when it has non-empty cells but no row
    yields a label/value pair; the fallback then returns the cell texts and a
    warning with the sheet name.
    """
    decision = is_grid_sheet(sheet, override)
    analysis = GridAnalysis(decision=decision)
    if not decision.is_grid:
        return analysis
    try:
        pairs = merge_label_value_pairs(sheet, to_text)
        has_pair = any(p.value is not None for p in pairs)
        has_text = bool(pairs)
        failed = has_text and not has_pair
        error: str | None = "ラベルと値の組を構成できませんでした" if failed else None
    except Exception as exc:  # structuring must never abort the conversion
        pairs, failed, error = [], True, f"解析中に例外が発生しました: {exc!r}"
    if failed:
        analysis.fallback_lines = flatten_sheet_text(sheet, to_text)
        analysis.warnings.append(
            Warning(
                message=(
                    f"シート「{sheet.title}」を表として構造化できなかったため、"
                    f"行順テキストとして出力しました: {error}"
                ),
                location=sheet.title,
            )
        )
    else:
        analysis.pairs = pairs
    return analysis
