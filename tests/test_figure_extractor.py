import hashlib
import io
from datetime import datetime
from pathlib import Path

from hypothesis import given, strategies as st
from PIL import Image

from doc2md.figures.extractor import container_prefix, extract_figures, write_assets
from doc2md.model import (
    DocumentMetadata,
    DocumentModel,
    FigurePosition,
    ImageRef,
    Paragraph,
    Placeholder,
    Section,
    TextRun,
)


def _png(w=4, h=3, color=(255, 0, 0)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (w, h), color).save(out, format="PNG")
    return out.getvalue()


def _fig(n, container="page 3", data=None, caption=None, group_id=None):
    return ImageRef(
        figure_id=f"f{n}",
        alt_text="",
        relative_path="",
        caption=caption,
        context_before=None,
        context_after=None,
        position=FigurePosition(container, n),
        image_bytes=data,
        source_ext="png",
        group_id=group_id,
    )


def _model(figs, container="page 3"):
    blocks = [Paragraph([TextRun("x")])] + list(figs)
    return DocumentModel(
        source_path=Path("a.pdf"),
        source_format="pdf",
        metadata=DocumentMetadata("a.pdf", "pdf", datetime(2024, 1, 1), "0"),
        sections=[Section(container, blocks)],
        figures=list(figs),
    )


def test_naming_and_size():
    m = _model([_fig(1, data=_png(4, 3))])
    r = extract_figures(m, "png")
    assert list(r.files) == ["p003-001.png"]
    assert m.figures[0].relative_path == "assets/p003-001.png"
    assert (r.sizes[0].width, r.sizes[0].height) == (4, 3)
    assert r.figures_extracted == 1


def test_sheet_name_prefix_sanitized():
    assert container_prefix("My Sheet/1") == "My_Sheet_1"


def test_jpeg_conversion():
    m = _model([_fig(1, data=_png())])
    r = extract_figures(m, "jpeg")
    name = next(iter(r.files))
    assert name.endswith(".jpg")
    assert Image.open(io.BytesIO(r.files[name])).format == "JPEG"


def test_dedup_identical_bytes():
    data = _png()
    m = _model([_fig(1, data=data), _fig(2, data=data)])
    r = extract_figures(m, "png")
    assert len(r.files) == 1
    assert m.figures[0].relative_path == m.figures[1].relative_path
    assert r.figures_extracted == 2


def test_same_caption_merged_into_one():
    m = _model(
        [
            _fig(1, data=_png(4, 3), caption="図1"),
            _fig(2, data=_png(6, 2, (0, 0, 255)), caption="図1"),
        ]
    )
    r = extract_figures(m, "png")
    assert len(r.files) == 1
    assert (r.sizes[0].width, r.sizes[0].height) == (6, 5)
    assert len(m.figures) == 1
    assert sum(isinstance(b, ImageRef) for b in m.sections[0].blocks) == 1


def test_group_id_merged():
    m = _model([_fig(1, data=_png(), group_id="g"), _fig(2, data=_png(), group_id="g")])
    extract_figures(m, "png")
    assert len(m.figures) == 1


def test_failure_gives_placeholder_and_continues():
    m = _model([_fig(1, data=None), _fig(2, data=b"garbage"), _fig(3, data=_png())])
    r = extract_figures(m, "png")
    assert len(r.failures) == 2
    assert r.failures[0].page_number == 3
    assert "f1" in r.failures[0].message
    blocks = m.sections[0].blocks
    assert not any(isinstance(b, Placeholder) for b in blocks)
    assert [f.figure_id for f in m.figures] == ["f3"]
    assert r.figures_extracted == 1


def test_write_assets(tmp_path):
    m = _model([_fig(1, data=_png())])
    r = extract_figures(m, "png")
    write_assets(r.files, tmp_path / "assets")
    assert (tmp_path / "assets" / "p003-001.png").exists()


@given(st.lists(st.tuples(st.integers(1, 8), st.integers(1, 8), st.integers(0, 3)), min_size=1, max_size=6))
def test_deterministic_and_dedup_property(specs):
    """Same input yields same names; files are unique by SHA-256."""

    def build():
        return _model([_fig(i + 1, data=_png(w, h, (c * 50, 0, 0))) for i, (w, h, c) in enumerate(specs)])

    m1, m2 = build(), build()
    r1, r2 = extract_figures(m1, "png"), extract_figures(m2, "png")
    assert list(r1.files) == list(r2.files)
    assert [f.relative_path for f in m1.figures] == [f.relative_path for f in m2.figures]
    digests = [hashlib.sha256(b).hexdigest() for b in r1.files.values()]
    assert len(digests) == len(set(digests))


def test_failure_is_reported_once_and_not_added_to_model_warnings():
    m = _model([_fig(1, data=None)])
    r = extract_figures(m, "png")
    assert len(r.failures) == 1
    assert m.warnings == []


@given(st.lists(st.booleans(), min_size=1, max_size=8))
def test_failure_count_matches_report_entries_property(ok_flags):
    """Each failing figure yields exactly one failure entry and no model warning."""
    figs = [_fig(i + 1, data=_png(2 + i, 3) if ok else None) for i, ok in enumerate(ok_flags)]
    m = _model(figs)
    r = extract_figures(m, "png")
    bad = ok_flags.count(False)
    assert len(r.failures) == bad
    assert m.warnings == []
    assert r.figures_extracted == len(ok_flags) - bad


# --- 追補2: 失敗した図は Placeholder もキャプション復元もせず、キャプションを記録する ---


def _caption_model(fmt, container, section_label, figs, pre=()):
    blocks = [Paragraph([TextRun(t)]) for t in pre] + list(figs)
    return DocumentModel(
        source_path=Path(f"a.{fmt}"),
        source_format=fmt,
        metadata=DocumentMetadata(f"a.{fmt}", fmt, datetime(2024, 1, 1), "0"),
        sections=[Section(section_label, blocks)],
        figures=list(figs),
    )


def test_failed_figure_removed_without_placeholder_and_caption_recorded_pdf():
    bad = _fig(1, container="Page 3", data=None, caption="図1 売上")
    nocap = _fig(2, container="Page 3", data=b"garbage")
    ok = _fig(3, container="Page 3", data=_png(), caption="図3 ok")
    m = _caption_model("pdf", "Page 3", "page 3", [bad, nocap, ok], pre=["図1 売上", "x"])
    r = extract_figures(m, "png")
    blocks = m.sections[0].blocks
    assert not any(isinstance(b, Placeholder) for b in blocks)
    assert [b for b in blocks if isinstance(b, ImageRef)] == [ok]
    assert len([b for b in blocks if isinstance(b, Paragraph)]) == 2  # 復元なし
    assert len(r.failures) == 2
    assert [(x.category, x.excerpt, x.location, x.occurrence) for x in r.exclusions] == [
        ("failed_figure_caption", "図1 売上", "page 3", 1)
    ]
    assert r.exclusions[0] in m.exclusions


def test_failed_group_records_caption_per_member_docx_and_xlsx_location():
    a = _fig(1, container="document", data=None, caption="図A", group_id="g")
    b = _fig(2, container="document", data=None, caption="図B", group_id="g")
    m = _caption_model("docx", "document", "document", [a, b])
    r = extract_figures(m, "png")
    assert len(r.failures) == 1
    assert [(x.excerpt, x.location, x.occurrence) for x in r.exclusions] == [
        ("図A", "document", 0),
        ("図B", "document", 0),
    ]
    assert m.sections[0].blocks == []

    s = _fig(1, container="売上", data=None, caption="図S")
    mx = _caption_model("xlsx", "売上", "売上", [s])
    rx = extract_figures(mx, "jpeg")
    assert [(x.excerpt, x.location) for x in rx.exclusions] == [("図S", "売上")]


def test_successful_and_captionless_figures_record_no_exclusions():
    m = _model([_fig(1, data=_png(), caption="cap"), _fig(2, data=b"bad")])
    r = extract_figures(m, "png")
    assert r.exclusions == []
    assert m.exclusions == []


# --- 追補3: 警告に実行ごとに変わる値(メモリアドレス)を含めない(Property 7, 探索テスト) ---
# **Validates: Requirements 1.12, 2.19**

_UNIDENTIFIED_REASON = "画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)"


def test_corrupt_image_warning_is_deterministic_without_address():
    m = _model([_fig(1, data=b"this is not an image")])
    r = extract_figures(m, "png")
    assert len(r.failures) == 1
    msg = r.failures[0].message
    assert "0x" not in msg, msg
    assert msg == f"Figure抽出失敗 (f1, 位置: page 3 #1): {_UNIDENTIFIED_REASON}"


def test_same_corrupt_docx_converted_twice_gives_identical_warnings(tmp_path):
    from test_figure_failure_hidden_exploration import _convert, _fail_warnings, _make_docx

    p = _make_docx(tmp_path / "f.docx", caption=None)
    r1, _ = _convert(p, tmp_path / "out1")
    r2, _ = _convert(p, tmp_path / "out2")
    w1, w2 = _fail_warnings(r1), _fail_warnings(r2)
    assert len(w1) == len(w2) == 1
    assert "0x" not in w1[0], w1[0]
    assert w1[0].encode("utf-8") == w2[0].encode("utf-8")
    assert w1[0].endswith(_UNIDENTIFIED_REASON)


def test_general_exception_masks_object_repr_and_prefixes_class_name(monkeypatch):
    import pytest

    from doc2md.errors import FigureExtractionError
    from doc2md.figures import extractor

    def boom(fp, *a, **k):
        raise OSError(f"broken stream {fp!r} failed")

    monkeypatch.setattr(extractor.Image, "open", boom)
    with pytest.raises(FigureExtractionError) as ei:
        extractor._open(_fig(1, data=_png()))
    msg = str(ei.value)
    assert "0x" not in msg
    assert msg == "画像を読み込めません: OSError: broken stream <画像データ> failed"
