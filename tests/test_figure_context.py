import threading

from hypothesis import given, strategies as st

from doc2md.figures.context import (
    CONTEXT_MAX_CHARS,
    apply_figure_context,
    detect_caption,
    extract_figure_context,
    figure_shape_text,
    ocr_figure_text,
)
from doc2md.model import FigurePosition, Heading, ImageRef, Paragraph, Section, TextRun
from doc2md.ocr.engine import OcrLine, OcrResult
from doc2md.parsers.pdf_layout import TextItem


def para(text):
    return Paragraph([TextRun(text)])


def img():
    return ImageRef("f1", "", "assets/a.png", None, None, None, FigurePosition("p1", 1))


def test_caption_detected_for_prefixes():
    for text in ("図1 構成", "Figure 2: x", "Fig. 3 y"):
        assert detect_caption(para(text)) == text


def test_no_caption_when_not_prefixed_or_not_paragraph():
    assert detect_caption(para("説明文")) is None
    assert detect_caption(Heading(1, "図")) is None
    assert detect_caption(None) is None


def test_context_edges_are_empty():
    ctx = extract_figure_context([img()], 0)
    assert (ctx.caption, ctx.before, ctx.after) == (None, None, None)


def test_context_with_caption_skips_caption_for_after():
    blocks = [para("前"), img(), para("図1 題"), para("後")]
    ctx = extract_figure_context(blocks, 1)
    assert (ctx.caption, ctx.before, ctx.after) == ("図1 題", "前", "後")


def test_context_without_caption_uses_next_paragraph():
    ctx = extract_figure_context([para("前"), img(), para("後")], 1)
    assert (ctx.caption, ctx.after) == (None, "後")


def test_non_paragraph_neighbors_give_none():
    ctx = extract_figure_context([Heading(1, "h"), img()], 1)
    assert ctx.before is None


@given(st.text(min_size=1, max_size=1200).filter(lambda t: not t.startswith(("図", "Figure", "Fig."))))
def test_context_truncated_to_500(text):
    ctx = extract_figure_context([para(text), img(), para(text)], 1)
    assert ctx.before == text[:CONTEXT_MAX_CHARS]
    assert len(ctx.after) <= CONTEXT_MAX_CHARS


def test_apply_figure_context_sets_fields():
    section = Section("page 1", [para("前"), img(), para("Figure 1"), para("後")])
    apply_figure_context(section)
    ref = section.blocks[1]
    assert (ref.caption, ref.context_before, ref.context_after) == ("Figure 1", "前", "後")


def test_apply_removes_adopted_caption_paragraph():
    section = Section("page 1", [para("前"), img(), para("図1 題"), para("後")])
    apply_figure_context(section)
    assert len(section.blocks) == 3
    assert section.blocks[1].caption == "図1 題"
    assert section.blocks[2].runs[0].text == "後"
    assert section.blocks[1].context_after == "後"


def test_apply_keeps_non_caption_paragraph():
    section = Section("page 1", [img(), para("説明文")])
    apply_figure_context(section)
    assert len(section.blocks) == 2
    assert section.blocks[0].caption is None


def test_apply_does_not_readopt_when_parser_set_caption():
    ref = img()
    ref.caption = "図9 既存"
    section = Section("page 1", [ref, para("図1 題")])
    apply_figure_context(section)
    assert len(section.blocks) == 2
    assert ref.caption == "図9 既存"


def test_failed_figure_restores_caption_paragraph():
    import io
    from datetime import datetime
    from pathlib import Path

    from doc2md.figures.extractor import extract_figures
    from doc2md.model import DocumentMetadata, DocumentModel, Placeholder

    ref = img()  # image_bytes is None -> extraction fails
    section = Section("page 1", [ref, para("図1 題")])
    apply_figure_context(section)
    model = DocumentModel(
        Path("a.docx"),
        "docx",
        DocumentMetadata("a.docx", "docx", datetime(2024, 1, 1), "0"),
        [section],
        [ref],
    )
    extract_figures(model)
    blocks = model.sections[0].blocks
    # No placeholder and no caption restore; the caption is recorded as an exclusion.
    assert blocks == []
    assert not any(isinstance(b, Placeholder) for b in blocks)
    assert [(x.category, x.excerpt) for x in model.exclusions] == [
        ("failed_figure_caption", "図1 題")
    ]


_block_kind = st.sampled_from(["img", "cap", "plain"])


@given(st.lists(_block_kind, max_size=12))
def test_adopted_caption_appears_once(kinds):
    def build(k, n):
        if k == "img":
            r = img()
            r.figure_id = f"f{n}"
            return r
        return para(f"図{n} 題" if k == "cap" else f"本文{n}")

    blocks = [build(k, n) for n, k in enumerate(kinds)]
    section = Section("page 1", blocks)
    apply_figure_context(section)
    captions = [b.caption for b in section.blocks if isinstance(b, ImageRef) and b.caption]
    remaining = [
        "".join(r.text for r in b.runs) for b in section.blocks if isinstance(b, Paragraph)
    ]
    for c in captions:
        assert c not in remaining
    assert len(captions) == len(set(captions))
    assert len(section.blocks) + len(captions) == len(kinds)


def test_figure_shape_text_reading_order():
    items = [
        TextItem("C", 0, 10, 50, 60),
        TextItem("B", 50, 60, 0, 10),
        TextItem("A", 0, 10, 0, 10),
    ]
    assert figure_shape_text(items) == ["A", "B", "C"]


class _Engine:
    def recognize(self, image, lang):
        return OcrResult(lang, [OcrLine("hello", 0.9)])


class _SlowEngine:
    def __init__(self):
        self.release = threading.Event()

    def recognize(self, image, lang):
        self.release.wait(5)
        return OcrResult(lang, [])


class _FailEngine:
    def recognize(self, image, lang):
        raise RuntimeError("boom")


def test_ocr_text_extracted():
    r = ocr_figure_text(object(), _Engine(), "eng")
    assert r.text == "hello" and r.warning is None


def test_ocr_skipped_without_engine():
    r = ocr_figure_text(object(), None, "eng")
    assert r.text is None and r.warning is None


def test_ocr_timeout_omits_text_with_warning():
    engine = _SlowEngine()
    r = ocr_figure_text(object(), engine, "eng", location="page 1", timeout_sec=0.1)
    engine.release.set()
    assert r.text is None
    assert r.warning is not None and r.warning.location == "page 1"


def test_ocr_failure_omits_text_with_warning():
    r = ocr_figure_text(object(), _FailEngine(), "eng")
    assert r.text is None and "boom" in r.warning.message
