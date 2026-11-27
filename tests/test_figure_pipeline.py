"""Tests for figures/pipeline.py (Req 8.1, 8.2, 8.14, 9.5, 9.9)."""

import io
from datetime import datetime
from pathlib import Path

from PIL import Image

from doc2md.figures.pipeline import apply_figure_result, process_figures
from doc2md.model import (
    DocumentMetadata,
    DocumentModel,
    FigurePosition,
    FileResult,
    ImageRef,
    Paragraph,
    Placeholder,
    Section,
    TextRun,
)


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (10, 20, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _para(text: str) -> Paragraph:
    return Paragraph(runs=[TextRun(text)])


def _fig(fid: str, order: int, data: bytes | None) -> ImageRef:
    return ImageRef(
        figure_id=fid,
        alt_text="",
        relative_path="",
        caption=None,
        context_before=None,
        context_after=None,
        position=FigurePosition(container="Page 1", order_in_container=order),
        image_bytes=data,
    )


def _model(blocks, figures) -> DocumentModel:
    meta = DocumentMetadata("a.pdf", "pdf", datetime(2024, 1, 1), "0")
    return DocumentModel(
        source_path=Path("a.pdf"),
        source_format="pdf",
        metadata=meta,
        sections=[Section("Page 1", blocks)],
        figures=figures,
    )


def test_pipeline_fills_path_context_caption_alt_and_sizes():
    fig = _fig("p001-001", 1, _png(30, 20))
    model = _model([_para("before"), fig, _para("図1 caption"), _para("after")], [fig])

    result = process_figures(model)

    assert fig.relative_path == "assets/p001-001.png"
    assert fig.caption == "図1 caption"
    assert fig.context_before == "before"
    assert fig.context_after == "after"
    assert fig.alt_text == "図1 caption"
    assert fig.position == FigurePosition("Page 1", 1)
    assert list(result.files) == ["p001-001.png"]
    assert [(s.figure_id, s.width, s.height) for s in result.sizes] == [("p001-001", 30, 20)]

    fr = FileResult(source_path="a.pdf", status="success")
    apply_figure_result(fr, result)
    assert fr.figures_extracted == 1
    assert fr.figure_sizes == result.sizes


def test_pipeline_failed_figure_becomes_placeholder_and_warning():
    bad = _fig("p001-001", 1, None)
    model = _model([bad], [bad])

    result = process_figures(model)

    assert result.figures_extracted == 0
    assert not any(isinstance(b, Placeholder) for b in model.sections[0].blocks)
    fr = FileResult(source_path="a.pdf", status="success")
    apply_figure_result(fr, result)
    assert len(fr.warnings) == 1 and not fr.errors


from hypothesis import given, strategies as st  # noqa: E402


@given(st.lists(st.booleans(), min_size=1, max_size=8))
def test_pipeline_warning_count_equals_failed_figure_count_property(ok_flags):
    figs = [_fig(f"p001-{i + 1:03d}", i + 1, _png(2 + i, 3) if ok else None) for i, ok in enumerate(ok_flags)]
    model = _model(list(figs), list(figs))

    result = process_figures(model)
    fr = FileResult(source_path="a.pdf", status="success")
    apply_figure_result(fr, result)

    assert len(fr.warnings) == ok_flags.count(False)
    assert model.warnings == []
    assert fr.figures_extracted == ok_flags.count(True)


def test_apply_figure_result_records_failed_caption_exclusion_in_report_format():
    from doc2md.report import _exclusion

    bad = _fig("p001-001", 1, None)
    bad.caption = "図1 売上"
    model = _model([bad], [bad])
    result = process_figures(model)
    fr = FileResult(source_path="a.pdf", status="success")
    apply_figure_result(fr, result)
    assert len(fr.exclusions) == 1  # parse 時点の記録(空)と二重にならない
    assert _exclusion(fr.exclusions[0]) == {
        "category": "failed_figure_caption",
        "excerpt": "図1 売上",
        "location": "page 1",
    }


def test_failed_figure_renders_no_failure_line_or_figure_comments():
    from doc2md.render.markdown_renderer import render

    bad = _fig("p001-001", 1, None)
    ok = _fig("p001-002", 2, _png(5, 5))
    model = _model([bad, ok], [bad, ok])
    process_figures(model)
    md = render(model)
    assert "Figure抽出失敗" not in md
    assert "p001-001" not in md
    assert "p001-002" in md and "figure-id" in md
