"""Preservation tests for addendum 2 (task 6.14) of
shape-text-and-connector-extraction.

**Validates: Requirements 3.13, 3.14, 3.15, 3.16, 3.17, 3.18, 3.19**

Behaviour that must be identical before and after failed figures were removed
from the Markdown: successful figures, Scanned_Page placeholders, notation
stripping, warnings, the ``exclusions`` shape and determinism.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")
openpyxl = pytest.importorskip("openpyxl")
from PIL import Image  # noqa: E402

from doc2md.config import Config  # noqa: E402
from doc2md.fidelity.notation import strip_converter_notation  # noqa: E402
from doc2md.orchestrator import convert_document  # noqa: E402
from doc2md.report import file_result_to_dict  # noqa: E402

from test_figure_failure_hidden_exploration import (  # noqa: E402
    CAPTION,
    PDF_CAPTION,
    _fail_warnings,
    _make_docx,
    _make_pdf,
    _pdf_bytes,
    _xlsx_tests3_like,
)

_OK_CAPTION = "図1 題"
_WARN_RE = re.compile(r"^Figure抽出失敗 \(.+, 位置: .+\): .+")


def _ok_docx(path: Path) -> Path:
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(buf, "PNG")
    png = path.parent / "ok.png"
    png.write_bytes(buf.getvalue())
    d = docx.Document()
    d.add_paragraph("本文です。")
    d.add_picture(str(png))
    d.add_paragraph(_OK_CAPTION, style="Caption")
    d.add_paragraph("後続。")
    d.save(path)
    return path


def _run(path: Path, out: Path, **kw):
    result = convert_document(path, path.parent, Config(output_dir=out, overwrite=True, **kw))
    mds = list(out.rglob("*.md"))
    return result, (mds[0].read_text(encoding="utf-8") if mds else "")


def _body(md: str) -> str:
    """Markdown without the front matter (which holds the conversion time)."""
    return re.sub(r"(?m)^converted_at: .*$", "", md)


def test_successful_figure_output_unchanged(tmp_path):
    result, md = _run(_ok_docx(tmp_path / "a.docx"), tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    lines = md.splitlines()
    assert "![図1 題](assets/a/document-001.png)" in lines
    assert '<!-- figure-id: "docx-001" -->' in lines
    assert any(ln.startswith("<!-- figure-position:") for ln in lines)
    assert any(ln.startswith("<!-- figure-context-before:") for ln in lines)
    # the caption appears exactly once, directly below the image reference
    assert lines.count(_OK_CAPTION) == 1
    between = lines[lines.index("![図1 題](assets/a/document-001.png)") + 1 : lines.index(_OK_CAPTION)]
    assert all(not ln.strip() for ln in between), between
    assert (tmp_path / "out" / "assets" / "a" / "document-001.png").is_file()
    assert not any("Figure抽出失敗" in ln for ln in lines)
    assert _fail_warnings(result) == []


def test_successful_figure_caption_not_in_exclusions_nor_subtracted(tmp_path):
    result, _ = _run(_ok_docx(tmp_path / "a.docx"), tmp_path / "out", strict=True)
    rep = file_result_to_dict(result)
    assert not [x for x in rep["exclusions"] if x["category"] == "failed_figure_caption"]
    assert rep["exclusions"] == []
    # the caption stays in the expected text: dropping it from Markdown is reported
    from doc2md.orchestrator import _Job

    job = _Job(tmp_path / "a.docx", tmp_path, Config(output_dir=tmp_path / "o2", overwrite=True))
    files = job.parse()
    job.figures(files)
    from doc2md.render.markdown_renderer import render

    md = render(job.model)
    assert job.fidelity(md).diffs == []
    lines = md.splitlines()
    lines.remove(_OK_CAPTION)
    fid = job.fidelity("\n".join(lines))
    assert any(d.kind == "missing" for d in fid.diffs), fid.diffs


def test_scanned_page_placeholder_unchanged(tmp_path):
    # a page without a text layer stays a Scanned_Page Placeholder at parse level
    from doc2md.model import Placeholder
    from doc2md.parsers.pdf_parser import PdfParser

    p = tmp_path / "scan.pdf"
    p.write_bytes(_pdf_bytes(b""))
    model = PdfParser().parse(p)
    assert all(isinstance(s.blocks[1], Placeholder) for s in model.sections)
    # figure extraction does not touch it
    from doc2md.render.markdown_renderer import render

    assert any(ln.startswith("> [") for ln in render(model).splitlines())

def test_notation_stripping_unchanged():
    text = "<!-- section: \"document\" -->\n> [テキスト出力不可: x]\n> [図形の関係: AA → BB]\n本文\n"
    out = strip_converter_notation(text)
    assert "section:" not in out and "図形の関係" not in out and "本文" in out


def test_failed_figure_warning_count_and_wording_and_exclusion_shape(tmp_path):
    p = _make_docx(tmp_path / "f.docx", caption=CAPTION)
    result, _ = _run(p, tmp_path / "out")
    msgs = _fail_warnings(result)
    assert len(msgs) == 1 and _WARN_RE.match(msgs[0])
    rep = file_result_to_dict(result)
    assert rep["exclusions"], rep
    for x in rep["exclusions"]:
        assert set(x) == {"category", "excerpt", "location"}


def test_xlsx_warnings_and_exclusions_unchanged(tmp_path):
    result, _ = _run(_xlsx_tests3_like(tmp_path / "t3.xlsx"), tmp_path / "out")
    assert len(_fail_warnings(result)) == 5
    assert all(_WARN_RE.match(m) for m in _fail_warnings(result))
    assert file_result_to_dict(result)["exclusions"] == []


@pytest.mark.parametrize("kind", ["docx", "pdf", "xlsx"])
def test_double_conversion_is_deterministic(tmp_path, kind):
    if kind == "docx":
        p = _make_docx(tmp_path / "f.docx", caption=CAPTION)
    elif kind == "pdf":
        p = _make_pdf(tmp_path / "f.pdf", caption=PDF_CAPTION)
    else:
        p = _xlsx_tests3_like(tmp_path / "f.xlsx")
    r1, md1 = _run(p, tmp_path / "o1")
    r2, md2 = _run(p, tmp_path / "o2")
    assert _body(md1) == _body(md2)
    assert [w.message for w in r1.warnings] == [w.message for w in r2.warnings]
    assert file_result_to_dict(r1)["exclusions"] == file_result_to_dict(r2)["exclusions"]
