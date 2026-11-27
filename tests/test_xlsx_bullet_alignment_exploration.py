"""Bug condition exploration tests for pdf-bullet-alignment-fix (task 1, Excel).

**Validates: Requirements 1.6**

Assert EXPECTED (fixed) behavior. Cases that fail on unfixed code reproduce the bug;
cases that pass do not reproduce and are preservation cases (requirement 3.12).
"""
from __future__ import annotations

import pytest

openpyxl = pytest.importorskip("openpyxl")

from doc2md.parsers.xlsx_parser import parse_xlsx  # noqa: E402
from doc2md.render.markdown_renderer import render  # noqa: E402


def _md(tmp_path, fill):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    fill(ws)
    p = tmp_path / "b.xlsx"
    wb.save(p)
    model = parse_xlsx(p)
    return model, render(model)


def _bullets(md: str) -> list[str]:
    body = md.split("\n---\n", 1)[-1]
    return [ln for ln in body.splitlines() if ln.startswith("- ")]


def _no_bad_forms(md: str):
    assert "• |" not in md and "| •" not in md, md
    assert "•本文" not in md, md


def test_a_adjacent_marker_and_text(tmp_path):
    def f(ws):
        ws["A1"], ws["B1"] = "•", "本文1"
        ws["A2"], ws["B2"] = "•", "本文2"
    _, md = _md(tmp_path, f)
    assert _bullets(md) == ["- 本文1", "- 本文2"], md
    _no_bad_forms(md)


def test_b_marker_and_text_with_gap(tmp_path):
    def f(ws):
        ws["A1"], ws["C1"] = "•", "本文1"
        ws["A2"], ws["C2"] = "•", "本文2"
    _, md = _md(tmp_path, f)
    assert _bullets(md) == ["- 本文1", "- 本文2"], md
    _no_bad_forms(md)


def test_c_marker_next_to_merged_text_cell(tmp_path):
    def f(ws):
        ws["A1"], ws["B1"] = "•", "結合本文"
        ws.merge_cells("B1:D1")
        ws["A2"], ws["B2"] = "•", "結合本文2"
        ws.merge_cells("B2:D2")
    _, md = _md(tmp_path, f)
    assert _bullets(md) == ["- 結合本文", "- 結合本文2"], md
    _no_bad_forms(md)


def test_d_marker_without_text_kept_with_one_warning(tmp_path):
    def f(ws):
        ws["A1"] = "•"
    model, md = _md(tmp_path, f)
    assert "•" in md, md
    assert len([w for w in model.warnings if "箇条書き" in w.message]) == 1, model.warnings
