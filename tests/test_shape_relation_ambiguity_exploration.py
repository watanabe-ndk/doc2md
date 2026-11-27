"""Bug condition exploration tests for the addendum (task 6.1): ambiguous relations.
**Validates: Requirements 1.7, 1.8, 1.9**
Property 3: Bug Condition (addendum) - ambiguous relations are wrongly emitted.

These tests assert the EXPECTED (fixed) behavior and are expected to FAIL on the
code before the addendum; the failures are the counterexamples.
Layout mirrors tests3.xlsx: AA, right arrow 2, BB, right arrow 4, CC (no connectors).
"""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("openpyxl")

from doc2md.config import Config  # noqa: E402
from doc2md.orchestrator import convert_document  # noqa: E402

# Reuse the zip-based xlsx builders of the first exploration test module.
from test_shape_text_exploration import (  # noqa: E402
    SHEET,
    _anchor,
    _cxn,
    _make_xlsx,
    _sp,
)

REL_AB = "> [図形の関係: AA → BB]"


def _tests3_anchors() -> str:
    return (
        _anchor((0, 561975, 11, 0), (1, 409575, 20, 19050), _sp(2, "AA", paras=["AA"]))
        + _anchor((2, 180975, 13, 142875), (3, 447675, 17, 114300), _sp(3, "矢印: 右 2", "rightArrow"))
        + _anchor((4, 28575, 10, 123825), (4, 561975, 19, 142875), _sp(4, "BB", paras=["BB"]))
        + _anchor((2, 180975, 19, 100000), (3, 447675, 24, 100000), _sp(5, "矢印: 右 4", "rightArrow"))
        + _anchor((2, 0, 26, 0), (4, 0, 36, 0), _sp(6, "CC", paras=["CC"]))
    )


def _run(tmp_path: Path, anchors: str, strict: bool = False):
    p = _make_xlsx(tmp_path / "shapes.xlsx", anchors)
    out = tmp_path / "out"
    result = convert_document(p, p.parent, Config(output_dir=out, overwrite=True, strict=strict))
    mds = list(out.rglob("*.md"))
    md = mds[0].read_text(encoding="utf-8") if mds else ""
    return result, md


def _relation_lines(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.startswith("> [図形の関係:")]


def _ambiguity_warnings(result) -> list:
    return [w for w in result.warnings if "図形の関係を特定できません" in w.message]


def test_tests3_single_relation_line_and_one_warning(tmp_path):
    result, md = _run(tmp_path, _tests3_anchors(), strict=True)
    assert result.status == "success", result.errors
    assert _relation_lines(md) == [REL_AB], _relation_lines(md)
    warns = _ambiguity_warnings(result)
    assert len(warns) == 1, [w.message for w in result.warnings]
    assert warns[0].message == "図形の関係を特定できません: 矢印: 右 4 (C20:D25)"
    assert warns[0].sheet_name == SHEET


def test_tests3_surroundings_unchanged(tmp_path):
    result, md = _run(tmp_path, _tests3_anchors())
    lines = md.splitlines()
    for text in ("AA", "BB", "CC"):
        assert text in lines, md
    assert "A12:B21" in md and "E11:E20" in md and "C27:D36" in md, md
    figure_warns = [w for w in result.warnings if "Figure抽出失敗" in w.message]
    assert len(figure_warns) == 5, [w.message for w in result.warnings]
    assert not any("不明" in ln for ln in _relation_lines(md)), md


def test_connector_with_only_one_end_is_ambiguous(tmp_path):
    anchors = (
        _anchor((0, 0, 0, 0), (1, 0, 3, 0), _sp(2, "開始図形", paras=["開始"]))
        + _anchor((4, 0, 0, 0), (5, 0, 3, 0), _sp(3, "終了図形", paras=["終了"]))
        + _anchor((1, 0, 5, 0), (4, 0, 6, 0), _cxn(6, "コネクタ 5", None, 3))
    )
    result, md = _run(tmp_path, anchors, strict=True)
    assert result.status == "success", result.errors
    assert _relation_lines(md) == [], md
    assert "不明" not in md
    assert len(_ambiguity_warnings(result)) == 1, [w.message for w in result.warnings]


def test_duplicate_relation_is_emitted_once(tmp_path):
    anchors = (
        _anchor((0, 0, 0, 0), (1, 0, 5, 0), _sp(2, "AA", paras=["AA"]))
        + _anchor((1, 0, 1, 0), (2, 0, 3, 0), _sp(3, "矢印: 右 1", "rightArrow"))
        + _anchor((2, 0, 0, 0), (3, 0, 5, 0), _sp(4, "BB", paras=["BB"]))
        + _anchor((1, 0, 2, 0), (2, 0, 4, 0), _sp(5, "矢印: 右 2", "rightArrow"))
    )
    result, md = _run(tmp_path, anchors)
    assert result.status == "success", result.errors
    assert _relation_lines(md) == [REL_AB], _relation_lines(md)
