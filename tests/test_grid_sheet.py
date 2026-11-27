import pytest

openpyxl = pytest.importorskip("openpyxl")

from hypothesis import given, strategies as st  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from doc2md.parsers.grid_sheet import (  # noqa: E402
    analyze_grid_sheet,
    is_grid_sheet,
    merge_label_value_pairs,
)


def _sheet(n_cols, narrow, width=2.0):
    ws = openpyxl.Workbook().active
    ws.title = "S"
    for c in range(1, n_cols + 1):
        ws.cell(row=1, column=c)  # creates the cell so max_column counts it
        if c <= narrow:
            ws.column_dimensions[get_column_letter(c)].width = width
        else:
            ws.column_dimensions[get_column_letter(c)].width = 20
    return ws


def test_grid_boundary_ratio():
    assert is_grid_sheet(_sheet(5, 4)).is_grid  # 80%
    assert not is_grid_sheet(_sheet(5, 3)).is_grid  # 60%
    assert not is_grid_sheet(_sheet(4, 4)).is_grid  # fewer than 5 columns
    assert is_grid_sheet(_sheet(5, 5, width=2.5)).is_grid
    assert not is_grid_sheet(_sheet(5, 5, width=2.6)).is_grid


def test_override_and_threshold_reported():
    ws = _sheet(5, 0)
    d = is_grid_sheet(ws, "force")
    assert d.is_grid and d.override_applied and not d.auto_result
    assert d.width_threshold == 2.5
    d = is_grid_sheet(_sheet(5, 5), "off")
    assert not d.is_grid and d.override_applied and d.auto_result


def test_pairs_keep_whitespace_and_concat_adjacent():
    ws = _sheet(10, 10)
    ws["A1"] = " 氏"  # adjacent cells form the label with no separator
    ws["B1"] = "名 "
    ws["E1"] = " 山田 "
    pairs = merge_label_value_pairs(ws)
    assert len(pairs) == 1
    assert pairs[0].label == " 氏名 "
    assert pairs[0].value == " 山田 "
    assert pairs[0].text == " 氏名 :  山田 "


def test_merged_cells_counted_once():
    ws = _sheet(10, 10)
    ws["A1"] = "ラベル"
    ws.merge_cells("A1:C2")
    ws["E1"] = "値"
    ws.merge_cells("E1:H1")
    pairs = merge_label_value_pairs(ws)
    assert [(p.label, p.value) for p in pairs] == [("ラベル", "値")]


def test_fallback_when_unstructurable():
    ws = openpyxl.Workbook().active
    ws.title = "Sheet"
    for c in range(1, 7):
        ws.column_dimensions[get_column_letter(c)].width = 2
    ws["A1"] = "a"
    ws["A2"] = " b "
    res = analyze_grid_sheet(ws, "force")
    assert res.fallback_lines == ["a", " b "]
    assert res.warnings and "Sheet" in res.warnings[0].message


_TXT = st.text(
    alphabet=st.sampled_from(list(" 　abcあいう漢字1")), min_size=1, max_size=10
)


@given(_TXT, _TXT)
def test_pair_text_preserves_cell_chars(label, value):
    """**Validates: Requirements 5.3, 5.7**"""
    ws = _sheet(10, 10)
    ws["A1"] = label
    ws["D1"] = value
    pairs = merge_label_value_pairs(ws)
    assert pairs[0].text == f"{label}: {value}"


def test_adjacent_merged_ranges_are_separate_items():
    ws = _sheet(30, 30)
    ws["B4"] = "申請者"
    ws.merge_cells("B4:G4")
    ws["H4"] = "山田 太郎"
    ws.merge_cells("H4:AC4")
    pairs = merge_label_value_pairs(ws)
    assert [p.text for p in pairs] == ["申請者: 山田 太郎"]
    res = analyze_grid_sheet(ws, "force")
    assert res.fallback_lines is None and not res.warnings


def test_merged_range_and_single_cell_are_separate():
    ws = _sheet(10, 10)
    ws["A1"] = "ラ"
    ws.merge_cells("A1:C1")
    ws["D1"] = "値"
    assert [(p.label, p.value) for p in merge_label_value_pairs(ws)] == [("ラ", "値")]
    ws2 = _sheet(10, 10)
    ws2["A1"] = "値"
    ws2["B1"] = "ラ"
    ws2.merge_cells("B1:D1")
    assert [(p.label, p.value) for p in merge_label_value_pairs(ws2)] == [("値", "ラ")]


def test_plain_adjacent_cells_still_concatenate():
    ws = _sheet(10, 10)
    ws["A1"] = "氏"
    ws["B1"] = "名"
    ws["C1"] = "山"
    pairs = merge_label_value_pairs(ws)
    assert [(p.label, p.value) for p in pairs] == [("氏名山", None)]


def test_merged_range_in_middle_splits_chain():
    ws = _sheet(10, 10)
    ws["A1"] = "a"
    ws["B1"] = "b"
    ws.merge_cells("B1:C1")
    ws["D1"] = "c"
    pairs = merge_label_value_pairs(ws)
    assert [(p.label, p.value) for p in pairs] == [("a", "b"), ("c", None)]


@given(_TXT, _TXT, st.integers(1, 5), st.integers(1, 5), st.integers(1, 3))
def test_adjacent_merged_ranges_pair_up(label, value, w1, w2, start):
    """**Validates: Requirements 2.6, 3.9**"""
    ws = _sheet(20, 20)
    ws.cell(row=1, column=start, value=label)
    ws.merge_cells(start_row=1, start_column=start, end_row=1, end_column=start + w1 - 1)
    c2 = start + w1
    ws.cell(row=1, column=c2, value=value)
    ws.merge_cells(start_row=1, start_column=c2, end_row=1, end_column=c2 + w2 - 1)
    pairs = merge_label_value_pairs(ws)
    assert [p.text for p in pairs] == [f"{label}: {value}"]


@given(st.lists(_TXT, min_size=2, max_size=6))
def test_unmerged_adjacent_cells_form_single_item(texts):
    """**Validates: Requirements 3.9, 3.10**"""
    ws = _sheet(10, 10)
    for i, t in enumerate(texts, start=1):
        ws.cell(row=1, column=i, value=t)
    pairs = merge_label_value_pairs(ws)
    assert [(p.label, p.value) for p in pairs] == [("".join(texts), None)]
