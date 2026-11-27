from datetime import datetime, timezone
from pathlib import Path

from doc2md.fidelity.notation import strip_converter_notation
from doc2md.model import (
    Cell, CharConfidence, DocumentMetadata, DocumentModel, FigurePosition, Heading,
    ImageRef, ListItem, OcrTextBlock, PageBreakMarker, Paragraph, Placeholder,
    Section, ShapeRelation, ShapeText, Table, TextRun, VisionDescription,
)
from doc2md.render.markdown_renderer import RenderOptions, render

NO_FM = RenderOptions(include_front_matter=False)


def _model(blocks, label="Sheet1", fmt="xlsx"):
    meta = DocumentMetadata("a.xlsx", fmt, datetime(2024, 1, 1, tzinfo=timezone.utc), "0.1")
    return DocumentModel(Path("a"), fmt, meta, [Section(label, blocks)])


def test_heading_saturates_and_records_original_level():
    out = render(_model([Heading(7, "T"), Heading(2, "U")]), NO_FM)
    assert "<!-- original-heading-level: 7 -->\n###### T" in out
    assert "## U" in out


def test_runs_and_whitespace_preserved():
    p = Paragraph([TextRun(" a ", bold=True), TextRun("b", italic=True), TextRun("c", link_url="http://x")])
    out = render(_model([p]), NO_FM)
    assert " **a** *b*[c](http://x)" in out


def test_list_depth_clamped_to_nine_levels():
    out = render(_model([ListItem(0, False, [TextRun("a")]), ListItem(20, True, [TextRun("z")])]), NO_FM)
    assert "- a\n" + "   " * 8 + "1. z" in out


def test_grid_table_escapes_and_roundtrips():
    t = Table([[Cell("h|1"), Cell("h2")], [Cell("a\\b"), Cell("x\ny")]])
    out = render(_model([t]), NO_FM)
    assert "| h\\|1 | h2 |\n| --- | --- |\n| a\\\\b | x<br>y |" in out
    restored = [l for l in strip_converter_notation(out).split("\n") if l]
    assert restored == ["h|1", "h2", "a\\b", "x", "y"]


def test_html_table_for_merged_cells():
    t = Table([[Cell("A", colspan=2), Cell("", is_merge_origin=False)], [Cell("1"), Cell("2")]], is_html_required=True)
    out = render(_model([t]), NO_FM)
    assert '<th colspan="2">A</th>' in out and out.count("<td>") == 2


def test_figure_metadata_alt_and_context_limit():
    img = ImageRef("f1", "", "assets/p003-001.png", None, "x" * 600, "after", FigurePosition("page 3", 1))
    out = render(_model([img], "page 3", "pdf"), NO_FM)
    assert "![page 3-001](assets/p003-001.png)" in out
    assert "<!-- figure-id: \"f1\" -->" in out
    assert '"' + "x" * 500 + '"' in out and "x" * 501 not in out
    assert "figure-context-after" in out
    cap = ImageRef("f2", "", "a.png", "図1 説明", None, None, FigurePosition("p", 2))
    out2 = render(_model([cap]), NO_FM)
    assert "![図1 説明](a.png)\n\n図1 説明" in out2


def test_pdf_page_marker_and_placeholder_ocr_vision():
    ocr = OcrTextBlock(2, "jpn", "認識", [CharConfidence("認", 0.5, True)], "assets/p002.png")
    blocks = [PageBreakMarker(2), Placeholder("figure_extraction_failed", "page 2", "図"), ocr,
              VisionDescription("f1", "desc", "m")]
    out = render(_model(blocks, "page 2", "pdf"), NO_FM)
    assert out.startswith("<!-- page: 2 -->\n\n> [Figure抽出失敗: page 2 / 図]")
    assert "ocr-low-confidence" in out and '"language": "jpn"' in out and "assets/p002.png" in out
    assert "<!-- auto-generated:" in out and "> desc" in out
    assert out.count("<!-- page: 2 -->") == 1


def test_deterministic_and_front_matter():
    m = _model([Paragraph([TextRun("x")])])
    assert render(m) == render(m)
    assert render(m).startswith("---\n")
    assert render(m).endswith("<!-- sheet: \"Sheet1\" -->\n\nx\n")


def test_shape_text_with_range_and_name_keeps_paragraphs_verbatim():
    out = render(_model([ShapeText("正方形/長方形 1", [" *A* ", "B\nC"], "A12:B21")]), NO_FM)
    assert out.endswith(
        '<!-- shape: {"range": "A12:B21", "name": "正方形/長方形 1"} -->\n *A* \nB\nC\n'
    )


def test_shape_text_without_range_omits_key():
    out = render(_model([ShapeText("box", ["x"])], fmt="docx"), NO_FM)
    assert '<!-- shape: {"name": "box"} -->\nx' in out
    assert "range" not in out


def test_shape_text_without_range_and_name_has_no_comment():
    out = render(_model([ShapeText("", ["x"])], fmt="docx"), NO_FM)
    assert "shape:" not in out
    assert out.endswith("\n\nx\n")


def test_shape_relation_forms():
    out = render(_model([
        ShapeRelation("AA", "BB", "→"),
        ShapeRelation(None, "B\nB", "→"),
        ShapeRelation("AA", None, "↔"),
    ]), NO_FM)
    assert "> [図形の関係: AA → BB]" in out
    assert "> [図形の関係: 不明 → B B]" in out
    assert "> [図形の関係: AA ↔ 不明]" in out


def test_ocr_block_emits_visible_image_link_before_comment():
    ocr = OcrTextBlock(3, "jpn", "認識", [], "assets/my doc (1)/p003-scan.png")
    out = render(_model([ocr], "page 3", "pdf"), NO_FM)
    link = "![page 3](assets/my%20doc%20%281%29/p003-scan.png)"
    assert out.count(link) == 1
    assert f"{link}\n<!-- ocr-text: " in out
