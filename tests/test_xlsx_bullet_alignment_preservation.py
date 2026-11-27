"""保存(Preservation)のプロパティテスト(pdf-bullet-alignment-fix タスク2、Excel)。

記号セルを含まない .xlsx のラベル/値の組と描画結果が、修正前後で変わらないことを表明する。
修正前のコードで成功し、修正後も成功し続ける。

**Validates: Requirements 3.11, 3.12**
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")
from hypothesis import given, settings, strategies as st  # noqa: E402
from openpyxl.utils import get_column_letter  # noqa: E402

from doc2md.model import Paragraph, Table  # noqa: E402
from doc2md.parsers.grid_sheet import merge_label_value_pairs  # noqa: E402
from doc2md.parsers.xlsx_parser import parse_xlsx  # noqa: E402

_SETTINGS = settings(max_examples=20, deadline=None)

_WORD = st.text(alphabet=st.sampled_from(list("abcdefghmnoprstuvwxyz")), min_size=2, max_size=8)


def _parse(wb):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "p.xlsx"
        wb.save(path)
        return parse_xlsx(path)


def _grid_workbook(rows, merged: bool):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "G"
    for c in range(1, 11):
        ws.column_dimensions[get_column_letter(c)].width = 2
    for r, (label, value) in enumerate(rows, 1):
        ws.cell(r, 1, label)
        ws.cell(r, 5, value)  # 間の空きセルで別項目になる
        if merged:
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
            ws.merge_cells(start_row=r, start_column=5, end_row=r, end_column=7)
    return wb


@given(st.lists(st.tuples(_WORD, _WORD), min_size=1, max_size=6), st.booleans())
@_SETTINGS
def test_label_value_grid_pairs_and_rendering_are_preserved(rows, merged):
    """離れたセルのラベル/値(結合セルを含む)は「ラベル: 値」の段落として出る。"""
    model = _parse(_grid_workbook(rows, merged))
    paras = [b for b in model.sections[0].blocks if isinstance(b, Paragraph)]
    assert [p.runs[0].text for p in paras] == [f"{a}: {b}" for a, b in rows]
    assert [g.sheet_name for g in model.grid_sheets] == ["G"]
    assert model.grid_sheets[0].is_grid
    assert model.warnings == []


@given(st.lists(st.tuples(_WORD, _WORD, _WORD), min_size=1, max_size=5))
@_SETTINGS
def test_pairs_in_twos_and_adjacent_cells_concatenate(rows):
    """隣り合うセルは区切りなしで連結し、項目は(ラベル, 値)の二つ組になる。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    for r, (a, b, c) in enumerate(rows, 1):
        ws.cell(r, 1, a)
        ws.cell(r, 2, b)  # A と B は隣り合い、1つの項目 a+b になる
        ws.cell(r, 4, c)  # 空き列を挟み、値になる
    pairs = merge_label_value_pairs(ws)
    assert [(p.row, p.label, p.value) for p in pairs] == [
        (r, a + b, c) for r, (a, b, c) in enumerate(rows, 1)
    ]


def test_single_item_rows_fall_back_to_cell_text_with_warning(tmp_path):
    """ラベル/値の組が作れないグリッドは、行順テキストと警告になる。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "F"
    for c in range(1, 11):
        ws.column_dimensions[get_column_letter(c)].width = 2
    ws["A1"] = "alpha"
    ws["A2"] = "beta"
    p = tmp_path / "f.xlsx"
    wb.save(p)
    model = parse_xlsx(p, grid_sheet_mode="force")
    texts = [
        b.runs[0].text for b in model.sections[0].blocks if isinstance(b, Paragraph)
    ]
    assert texts == ["alpha", "beta"]
    assert len(model.warnings) == 1 and "F" in model.warnings[0].message


@given(st.lists(st.lists(_WORD, min_size=3, max_size=3), min_size=1, max_size=5))
@_SETTINGS
def test_regular_table_sheet_is_preserved(rows):
    """幅が通常の(グリッドでない)シートは Table になり、セルの値が変わらない。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "T"
    for r, row in enumerate(rows, 1):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    model = parse_xlsx(_parse_path(wb))
    tables = [b for b in model.sections[0].blocks if isinstance(b, Table)]
    assert len(tables) == 1
    assert [[c.text for c in row] for row in tables[0].rows] == rows
    assert not model.grid_sheets or not model.grid_sheets[0].is_grid


def _parse_path(wb) -> Path:
    # テーブルのテストでは一時ファイルを呼び出し側で解析するため、永続パスに保存する
    d = Path(tempfile.mkdtemp())
    path = d / "t.xlsx"
    wb.save(path)
    return path
