"""Bug condition exploration tests for addendum 2 (task 6.9) of
shape-text-and-connector-extraction: failed figures must not appear in Markdown.

**Validates: Requirements 1.10, 1.11**

These tests assert the EXPECTED (fixed) behavior. They are expected to FAIL on the
code before addendum 2; the failures are the counterexamples proving the bug.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

docx = pytest.importorskip("docx")
openpyxl = pytest.importorskip("openpyxl")
from PIL import Image  # noqa: E402

from doc2md.config import Config  # noqa: E402
from doc2md.fidelity.checker import is_strict_failure  # noqa: E402
from doc2md.orchestrator import _Job, convert_document  # noqa: E402
from doc2md.render.markdown_renderer import render  # noqa: E402
from doc2md.report import file_result_to_dict  # noqa: E402

from test_shape_text_exploration import (  # noqa: E402
    _anchor,
    _make_xlsx,
    _sample_anchors,
    _sp,
)

CAPTION = "図1 四半期別売上推移"
PDF_CAPTION = "Figure 1 Quarterly Sales"
_WARN_RE = re.compile(r"^Figure抽出失敗 \(.+, 位置: .+\): .+")


# ------------------------------------------------------------------ builders
def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(buf, "PNG")
    return buf.getvalue()


def _make_docx(path: Path, *, caption: str | None, trailing_dup: bool = False) -> Path:
    """docx with a picture whose image data is corrupted (so extraction fails)."""
    tmp = path.with_suffix(".tmp.docx")
    d = docx.Document()
    d.add_paragraph("四半期ごとの売上推移を示します。")
    png = path.parent / "chart.png"
    png.write_bytes(_png())
    d.add_picture(str(png))
    if caption:
        d.add_paragraph(caption, style="Caption")
    d.add_paragraph("第4四半期に最も高い売上を記録しました。")
    if trailing_dup and caption:
        d.add_paragraph(caption)
    d.save(tmp)
    with zipfile.ZipFile(tmp) as src, zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("word/media/"):
                data = b"this is not an image"
            out.writestr(item, data)
    tmp.unlink()
    return path


def _pdf_bytes(content: bytes) -> bytes:
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def _make_pdf(path: Path, *, caption: str | None) -> Path:
    """pdf with a vector figure (no image data -> extraction fails) and a caption below."""
    ops = [
        b"BT /F1 12 Tf 50 800 Td (Quarterly report body text.) Tj ET",
        # diagonal strokes (not table-like): merge into one vector figure cluster
        b"100 600 m 200 660 l S 120 660 m 220 600 l S 150 610 m 250 670 l S",
    ]
    if caption:
        ops.append(b"BT /F1 12 Tf 50 570 Td (" + caption.encode("latin-1") + b") Tj ET")
    ops.append(b"BT /F1 12 Tf 50 520 Td (Closing paragraph of the report.) Tj ET")
    path.write_bytes(_pdf_bytes(b" ".join(ops)))
    return path


def _xlsx_tests3_like(path: Path) -> Path:
    """Five shapes like tests3.xlsx: AA, arrow, BB, CC and a second arrow (ambiguous)."""
    anchors = (
        _sample_anchors()
        + _anchor((8, 0, 28, 0), (9, 0, 36, 0), _sp(5, "正方形/長方形 5", paras=["CC"]))
        + _anchor((2, 180975, 29, 0), (3, 447675, 34, 0), _sp(6, "矢印: 右 4", "rightArrow"))
    )
    return _make_xlsx(path, anchors)


def _convert(path: Path, out: Path, **kw):
    result = convert_document(path, path.parent, Config(output_dir=out, overwrite=True, **kw))
    mds = list(out.rglob("*.md"))
    md = mds[0].read_text(encoding="utf-8") if mds else ""
    return result, md


def _fail_warnings(result) -> list[str]:
    return [w.message for w in result.warnings if "Figure抽出失敗" in w.message]


def _assert_no_failure_markup(md: str) -> None:
    assert not any("Figure抽出失敗" in ln for ln in md.splitlines()), md
    for token in ("figure-id", "figure-position", "figure-context-"):
        assert token not in md, (token, md)


def _stages(path: Path, out: Path, strict: bool = False):
    job = _Job(path, path.parent, Config(output_dir=out, overwrite=True, strict=strict))
    files = job.parse()
    job.figures(files)
    md = render(job.model)
    return job, md


# ------------------------------------------------------------------ docx
@pytest.mark.parametrize("caption", [None, CAPTION])
def test_docx_failed_figure_has_no_markdown_trace(tmp_path, caption):
    p = _make_docx(tmp_path / "f.docx", caption=caption)
    result, md = _convert(p, tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    _assert_no_failure_markup(md)
    assert len(_fail_warnings(result)) == 1
    assert all(_WARN_RE.match(m) for m in _fail_warnings(result))


def test_docx_failed_figure_caption_dropped_and_recorded(tmp_path):
    p = _make_docx(tmp_path / "f.docx", caption=CAPTION)
    result, md = _convert(p, tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    assert CAPTION not in md, md  # neither as paragraph nor under an image reference
    rep = file_result_to_dict(result)
    assert {"category": "failed_figure_caption", "excerpt": CAPTION, "location": "document"} in rep["exclusions"]
    assert [x for x in rep["exclusions"] if x["category"] == "failed_figure_caption"].__len__() == 1
    assert result.fidelity is not None and result.fidelity.diffs == []


def test_docx_missing_same_text_paragraph_elsewhere_is_reported(tmp_path):
    p = _make_docx(tmp_path / "f.docx", caption=CAPTION, trailing_dup=True)
    job, md = _stages(p, tmp_path / "out")
    lines = md.splitlines()
    idx = max(i for i, ln in enumerate(lines) if ln.strip() == CAPTION)
    del lines[idx]
    fid = job.fidelity("\n".join(lines))
    assert fid is not None and any(d.kind == "missing" for d in fid.diffs), fid.diffs


def test_docx_real_body_loss_still_reported_and_fails_strict(tmp_path):
    p = _make_docx(tmp_path / "f.docx", caption=CAPTION)
    job, md = _stages(p, tmp_path / "out", strict=True)
    mutated = md.replace("第4四半期に最も高い売上を記録しました。", "第4四半期に最も高い売上を記録しまし。")
    assert mutated != md
    fid = job.fidelity(mutated)
    assert fid is not None and fid.diffs, "a lost body character must be reported"
    assert is_strict_failure(fid, True)


# ------------------------------------------------------------------ pdf
@pytest.mark.parametrize("caption", [None, PDF_CAPTION])
def test_pdf_failed_figure_has_no_markdown_trace(tmp_path, caption):
    p = _make_pdf(tmp_path / "f.pdf", caption=caption)
    result, md = _convert(p, tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    _assert_no_failure_markup(md)
    assert len(_fail_warnings(result)) == 1
    assert all(_WARN_RE.match(m) for m in _fail_warnings(result))


def test_pdf_failed_figure_caption_dropped_and_recorded(tmp_path):
    p = _make_pdf(tmp_path / "f.pdf", caption=PDF_CAPTION)
    result, md = _convert(p, tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    assert PDF_CAPTION not in md, md
    rep = file_result_to_dict(result)
    assert {"category": "failed_figure_caption", "excerpt": PDF_CAPTION, "location": "page 1"} in rep["exclusions"]
    assert result.fidelity is not None and result.fidelity.diffs == []


# ------------------------------------------------------------------ xlsx
def test_xlsx_tests3_like_failure_lines_are_warnings_only(tmp_path):
    p = _xlsx_tests3_like(tmp_path / "t3.xlsx")
    result, md = _convert(p, tmp_path / "out", strict=True)
    assert result.status == "success", result.errors
    _assert_no_failure_markup(md)
    assert len(_fail_warnings(result)) == 5, [w.message for w in result.warnings]
    assert all(_WARN_RE.match(m) for m in _fail_warnings(result))
    assert len([w for w in result.warnings if "図形の関係を特定できません" in w.message]) == 1
    assert md.splitlines().count("> [図形の関係: AA → BB]") == 1, md
    rep = file_result_to_dict(result)
    assert not [x for x in rep["exclusions"] if x["category"] == "failed_figure_caption"]
