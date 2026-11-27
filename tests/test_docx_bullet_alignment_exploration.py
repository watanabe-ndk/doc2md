"""Bug condition exploration tests for pdf-bullet-alignment-fix (task 1, Word).

**Validates: Requirements 1.5**

Assert EXPECTED (fixed) behavior. Cases that fail on unfixed code reproduce the bug;
cases that pass do not reproduce and are preservation cases (requirement 3.12).
"""
from __future__ import annotations

from pathlib import Path

import docx

from doc2md.parsers.docx_parser import parse_docx
from doc2md.render.markdown_renderer import render
from tests.test_shape_text_exploration import _anchor_para, _make_docx, _txbx  # noqa: F401


def _md(path: Path):
    model = parse_docx(path)
    return model, render(model)


def _save(tmp_path, build) -> Path:
    d = docx.Document()
    build(d)
    p = tmp_path / "m.docx"
    d.save(p)
    return p


def _bullets(md: str) -> list[str]:
    body = md.split("\n---\n", 1)[-1]
    return [ln for ln in body.splitlines() if ln.startswith("- ")]


def test_a_marker_only_paragraph_then_text_paragraph(tmp_path):
    def b(d):
        d.add_paragraph("•")
        d.add_paragraph("本文A")
    model, md = _md(_save(tmp_path, b))
    assert _bullets(md) == ["- 本文A"], md
    assert "•" not in md, md


def test_b_marker_tab_text_single_paragraph(tmp_path):
    def b(d):
        d.add_paragraph("•\t本文B")
    model, md = _md(_save(tmp_path, b))
    assert _bullets(md) == ["- 本文B"], md
    assert "•" not in md, md


def test_c_typed_middle_dot_with_space(tmp_path):
    def b(d):
        d.add_paragraph("・ 本文C")
    model, md = _md(_save(tmp_path, b))
    assert _bullets(md) == ["- 本文C"], md
    assert "・" not in md, md


def test_d_marker_without_following_text_kept_with_one_warning(tmp_path):
    def b(d):
        d.add_paragraph("•")
    model, md = _md(_save(tmp_path, b))
    assert "•" in md, md
    assert len([w for w in model.warnings if "箇条書き" in w.message]) == 1, model.warnings


def test_e_textbox_marker_paragraphs(tmp_path):
    inner = (
        '<w:drawing><wp:anchor><wp:docPr id="1" name="TB"/><a:graphic>'
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        "<wps:wsp><wps:txbx><w:txbxContent>"
        "<w:p><w:r><w:t>•</w:t></w:r></w:p><w:p><w:r><w:t>箱本文1</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>•\t箱本文2</w:t></w:r></w:p>"
        "</w:txbxContent></wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing>"
    )
    p = _make_docx(tmp_path / "tb.docx", _anchor_para("ANCHOR", inner))
    model, md = _md(p)
    assert _bullets(md) == ["- 箱本文1", "- 箱本文2"], md
    assert "•" not in md, md
