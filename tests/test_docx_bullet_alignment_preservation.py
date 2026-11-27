"""保存(Preservation)のプロパティテスト(pdf-bullet-alignment-fix タスク2、Word)。

記号だけの段落・記号で始まる段落を含まない .docx の出力(本物のリスト、見出し、表、段落)が、
修正前後で変わらないことを表明する。修正前のコードで成功し、修正後も成功し続ける。

**Validates: Requirements 3.10, 3.12**
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import docx
from hypothesis import given, settings, strategies as st

from doc2md.model import Heading, ListItem, Paragraph, Table
from doc2md.parsers.docx_parser import parse_docx

_SETTINGS = settings(max_examples=20, deadline=None)

_WORD = st.text(alphabet=st.sampled_from(list("abcdefghmnoprstuvwxyz")), min_size=2, max_size=8)
_TEXT = st.lists(_WORD, min_size=1, max_size=3).map(" ".join)

_LIST_STYLES = {
    ("List Bullet", 0, False),
    ("List Bullet 2", 1, False),
    ("List Number", 0, True),
}

_BLOCK = st.one_of(
    st.tuples(st.just("heading"), st.integers(min_value=1, max_value=6), _TEXT),
    st.tuples(st.just("list"), st.sampled_from(sorted(_LIST_STYLES)), _TEXT),
    st.tuples(st.just("para"), st.just(None), _TEXT),
    st.tuples(
        st.just("table"),
        st.just(None),
        st.lists(st.lists(_WORD, min_size=2, max_size=2), min_size=1, max_size=3),
    ),
)


def _build_and_parse(blocks):
    d = docx.Document()
    expected: list[tuple] = []
    for kind, arg, data in blocks:
        if kind == "heading":
            d.add_heading(data, level=arg)
            expected.append(("h", arg, data))
        elif kind == "list":
            style, level, ordered = arg
            d.add_paragraph(data, style=style)
            expected.append(("li", level, ordered, data))
        elif kind == "para":
            d.add_paragraph(data)
            expected.append(("p", data))
        else:
            t = d.add_table(rows=len(data), cols=2)
            for r, row in enumerate(data):
                for c, v in enumerate(row):
                    t.cell(r, c).text = v
            expected.append(("t", data))
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "p.docx"
        d.save(path)
        model = parse_docx(path)
    return model, expected


def _plain(block) -> tuple:
    if isinstance(block, Heading):
        return ("h", block.level, block.text)
    if isinstance(block, ListItem):
        return ("li", block.level, block.ordered, "".join(r.text for r in block.runs))
    if isinstance(block, Paragraph):
        return ("p", "".join(r.text for r in block.runs))
    if isinstance(block, Table):
        return ("t", [[c.text for c in row] for row in block.rows])
    raise AssertionError(type(block))


@given(st.lists(_BLOCK, min_size=1, max_size=8))
@_SETTINGS
def test_real_lists_headings_tables_and_paragraphs_are_preserved(blocks):
    """本物のリスト・見出し・表・記号を含まない段落のブロック列とレベルが変わらない。"""
    model, expected = _build_and_parse(blocks)
    assert len(model.sections) == 1
    assert [_plain(b) for b in model.sections[0].blocks] == expected
    assert model.warnings == []


def test_non_marker_text_with_tab_and_hyphen_is_kept_as_paragraph(tmp_path):
    """記号で始まらない段落(タブ・途中のハイフンを含む)は段落のまま出力される(要件3.12)。"""
    d = docx.Document()
    d.add_paragraph("abc\tdef")
    d.add_paragraph("a - b")
    d.add_paragraph("5 items")
    p = tmp_path / "t.docx"
    d.save(p)
    model = parse_docx(p)
    out = [_plain(b) for b in model.sections[0].blocks]
    assert [o[0] for o in out] == ["p", "p", "p"]
    assert out[1] == ("p", "a - b") and out[2] == ("p", "5 items")
    assert out[0][1].replace("\t", "").replace(" ", "") == "abcdef"
    assert model.warnings == []
