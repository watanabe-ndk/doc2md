"""保存(Preservation)のプロパティテスト(pdf-duplicate-image-capture-fix タスク2)。

背景画像にも下敷き画像にも当たらない入力(isBugCondition が偽)の出力が、修正の前後で変わらないことを表明する。
修正前のコードで成功し、修正後も成功し続ける。期待値は、修正前のコードの観察結果
(図の数、図 ID=上から下・左から右の並び、範囲、画像データ=_render_region の出力、警告なし、ブロック列)
を幾何から導いたもの。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.11**
"""

from __future__ import annotations

import io
import tempfile
from dataclasses import replace
from pathlib import Path

import pdfplumber
from hypothesis import assume, given, settings, strategies as st

from doc2md.model import Heading, ImageRef, Paragraph, Placeholder
from doc2md.parsers.pdf_parser import PdfParser, vector_figure_boxes

_SETTINGS = settings(max_examples=15, deadline=None)

PAGE_W, PAGE_H = 600, 400
BACKGROUND_PAGE_COVERAGE = 0.90
MIN_ON_PAGE_RATIO = 0.50
CONTAINMENT_RATIO = 0.90
MIN_INNER_AREA_RATIO = 0.50

Box = tuple[float, float, float, float]  # x0, top, x1, bottom (top-left origin)


# --- PDF fixture (multiple images at given boxes, drawn in the given order) -------------


def _assemble(objs: list[bytes]) -> bytes:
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


def _t(size: int, y: int, s: str, x: int = 72) -> bytes:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET\n".encode()


def _page_pdf(content: bytes, with_image: bool = True, w: int = PAGE_W, h: int = PAGE_H) -> bytes:
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {w} {h}] /Resources << /Font << /F1 5 0 R >> "
            f"/XObject << /Im1 6 0 R >> >> /Contents 4 0 R >>".encode(),
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB "
            b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
        ]
    )


def _image_ops(boxes: list[Box]) -> bytes:
    ops = b""
    for x0, top, x1, bottom in boxes:
        w, h = x1 - x0, bottom - top
        ops += f"q {w} 0 0 {h} {x0} {PAGE_H - bottom} cm /Im1 Do Q\n".encode()
    return ops


def _images_pdf(boxes: list[Box], text: str = "caption") -> bytes:
    return _page_pdf(_t(10, 380, text) + _image_ops(boxes))


def _parse(data: bytes, **kw):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "doc.pdf"
        path.write_bytes(data)
        parser = PdfParser(**kw)
        model = parser.parse(path)
        with pdfplumber.open(str(path)) as pdf:
            page = pdf.pages[0]
            rendered = {}
            for img in page.images:
                box = (float(img["x0"]), float(img["top"]), float(img["x1"]), float(img["bottom"]))
                rendered[box] = PdfParser._render_region(page, box)
        return model, parser, rendered


# --- reference predicates (geometry only; design isBackground / isUnderlay) ---------------


def _area(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _inter(a: Box, b: Box) -> Box:
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


_PAGE_BOX: Box = (0.0, 0.0, float(PAGE_W), float(PAGE_H))


def _is_bug(boxes: list[Box]) -> bool:
    for n, x in enumerate(boxes):
        on_page = _area(_inter(x, _PAGE_BOX))
        if _area(x) and on_page / _area(x) < MIN_ON_PAGE_RATIO:
            return True
        if on_page / _area(_PAGE_BOX) >= BACKGROUND_PAGE_COVERAGE:
            others = [
                o for m, o in enumerate(boxes)
                if m != n and _area(_inter(o, _PAGE_BOX)) / _area(_PAGE_BOX) < BACKGROUND_PAGE_COVERAGE
            ]
            if others:
                return True
        for m, y in enumerate(boxes):
            if m == n or not _area(x) or not _area(y):
                continue
            if (
                _area(_inter(x, y)) / _area(y) >= CONTAINMENT_RATIO
                and _area(y) / _area(x) >= MIN_INNER_AREA_RATIO
                and n < m
            ):
                return True
    return False


def _expected(boxes: list[Box]) -> list[Box]:
    return sorted(boxes, key=lambda b: (b[1], b[0]))


def _check_images_kept(boxes: list[Box]) -> None:
    model, _, rendered = _parse(_images_pdf(boxes))
    want = _expected(boxes)
    assert [f.figure_id for f in model.figures] == [f"p001-{n:03d}" for n in range(1, len(want) + 1)]
    assert [f.bbox for f in model.figures] == want
    assert all(f.kind == "image" and f.source_ext == "png" for f in model.figures)
    for f in model.figures:
        assert f.image_bytes and f.image_bytes == rendered[f.bbox]
    assert model.warnings == []


# --- strategies ----------------------------------------------------------------------------

_box = st.builds(
    lambda x, y, w, h: (float(x), float(y), float(x + w), float(y + h)),
    st.integers(-150, 550),
    st.integers(-150, 350),
    st.integers(20, 450),
    st.integers(20, 350),
)


# --- 3.1 / 3.2 / 3.4 / 3.5 / 3.8: any non-background, non-underlay placement ---------------


@given(st.lists(_box, min_size=1, max_size=3))
@_SETTINGS
def test_non_bug_image_layouts_keep_all_figures_unchanged(boxes):
    """背景にも下敷きにも当たらない配置では、図の数・ID・範囲・画像データが変わらない。"""
    assume(not _is_bug(boxes))
    _check_images_kept(boxes)


def test_large_diagram_with_small_icon_keeps_both():
    """内側の面積が外側の50%未満なら、両方残る(3.1)。"""
    _check_images_kept([(50.0, 50.0, 450.0, 350.0), (100.0, 100.0, 160.0, 160.0)])


def test_side_by_side_images_keep_both():
    _check_images_kept([(20.0, 100.0, 220.0, 300.0), (260.0, 100.0, 460.0, 300.0)])


def test_slight_overhang_keeps_image_clipped():
    """ページ外に50%未満はみ出した画像は、ページに切り詰められて残る(3.4)。"""
    _check_images_kept([(450.0, 100.0, 650.0, 300.0)])
    model, _, _ = _parse(_images_pdf([(450.0, 100.0, 650.0, 300.0)]))
    from PIL import Image

    img = Image.open(io.BytesIO(model.figures[0].image_bytes))
    assert img.width <= 150 * 200 / 72 + 4


def test_threshold_boundaries_are_not_excluded():
    """しきい値の境界: ページ上ちょうど50%、包含90%未満、内側の面積比50%未満(3.1, 3.4)。"""
    _check_images_kept([(500.0, 100.0, 700.0, 300.0)])  # 100/200 = 50% on page
    # X is 400x300; Y covers 80% of X's width... Y inside X fully but only 49% of X's area
    _check_images_kept([(100.0, 50.0, 500.0, 350.0), (150.0, 100.0, 450.0, 280.0)])
    # Y sticks out of X: containment of Y by X < 90%, overlap order X then Y
    _check_images_kept([(50.0, 100.0, 350.0, 300.0), (200.0, 100.0, 500.0, 300.0)])


# --- 3.3: single full-page image only ------------------------------------------------------


@given(
    st.integers(0, 20), st.integers(0, 20), st.integers(0, 20), st.integers(0, 20)
)
@_SETTINGS
def test_single_full_page_image_is_kept(l, t, r, b):
    """他の画像もベクター図形もないページでは、ページ全面の画像が残る。"""
    box = (float(-l), float(-t), float(PAGE_W + r), float(PAGE_H + b))
    assume(_area(_inter(box, _PAGE_BOX)) / _area(box) >= MIN_ON_PAGE_RATIO)
    _check_images_kept([box])
    model, _, _ = _parse(_images_pdf([box]))
    assert len(model.figures) == 1


# --- 3.6 / 3.5: vector figures alongside raster images --------------------------------------


@given(st.integers(0, 3), st.integers(0, 150))
@_SETTINGS
def test_vector_figures_and_raster_ids_are_preserved(side, dx):
    """ベクター図形の検出と、画像との並びによる図 ID が変わらない。"""
    # vector figure: two rects (merged), in the left half; image in the right half
    rects = b"0.5 w\n60 250 m 130 320 l S\n60 320 m 130 250 l S\n"
    img = (300.0 + dx, 100.0, 300.0 + dx + 100.0, 200.0)
    if side % 2:  # image below the vector figure instead of beside it
        img = (60.0, 250.0, 160.0, 350.0)
    data = _page_pdf(_t(10, 20, "caption") + rects + _image_ops([img]))
    model, _, rendered = _parse(data)
    vec = vector_figure_boxes([(60.0, 80.0, 130.0, 150.0), (60.0, 80.0, 130.0, 150.0)], [img], (PAGE_W, PAGE_H))
    expected = sorted([(img, "image")] + [(v, "vector") for v in vec], key=lambda t: (t[0][1], t[0][0]))
    assert [(f.bbox, f.kind) for f in model.figures] == [(b, k) for b, k in expected]
    assert [f.figure_id for f in model.figures] == [f"p001-{n:03d}" for n in range(1, len(expected) + 1)]
    for f in model.figures:
        if f.kind == "image":
            assert f.image_bytes == rendered[f.bbox]
    assert model.warnings == []


# --- 3.7: scanned page --------------------------------------------------------------------


@given(st.integers(1, 3))
@_SETTINGS
def test_scanned_pages_still_go_to_hook_or_placeholder(n_pages):
    """テキストレイヤのないページは、OCR フックに渡される。フックがなければプレースホルダーと警告。"""
    from doc2md.model import Warning

    data = _page_pdf(_image_ops([(0.0, 0.0, 600.0, 400.0)]))  # image only, no text layer
    seen = []

    def hook(ctx):
        seen.append(ctx.page_number)
        return None

    model, parser, _ = _parse(data, scanned_page_hook=hook)
    assert seen == [1]
    assert parser.last_details.scanned_pages == [1] and parser.last_details.all_pages_scanned
    assert model.figures == []
    assert isinstance(model.sections[0].blocks[1], Placeholder)

    model2, _, _ = _parse(data)
    assert model2.figures == []
    assert [w.message for w in model2.warnings if isinstance(w, Warning)][0].startswith("テキストレイヤがない")
    assert isinstance(model2.sections[0].blocks[1], Placeholder)


# --- 3.9: block sequence with a kept image --------------------------------------------------


@given(st.integers(0, 150))
@_SETTINGS
def test_block_sequence_with_text_and_kept_image_is_preserved(dx):
    """見出し・段落・図のブロック列が変わらない(図は縦位置の順に並ぶ)。"""
    content = (
        _t(24, 380, "Title")
        + _t(10, 340, "mmmmmmmm")
        + _t(10, 328, "mmmmmmmm")
        + _image_ops([(100.0 + dx, 150.0, 250.0 + dx, 250.0)])
        + _t(10, 80, "tail text")
    )
    model, _, _ = _parse(_page_pdf(content))
    blocks = model.sections[0].blocks[1:]
    assert [type(b) for b in blocks] == [Heading, Paragraph, ImageRef, Paragraph]
    assert (blocks[0].level, blocks[0].text) == (1, "Title")
    assert "".join(r.text for r in blocks[1].runs) == "mmmmmmmm mmmmmmmm"
    assert blocks[2].figure_id == "p001-001"
    assert "".join(r.text for r in blocks[3].runs) == "tail text"
    assert model.warnings == []


# --- 3.11: determinism ------------------------------------------------------------------


@given(st.lists(_box, min_size=1, max_size=3))
@_SETTINGS
def test_two_conversions_are_identical_except_timestamp(boxes):
    assume(not _is_bug(boxes))
    data = _images_pdf(boxes)
    a, _, _ = _parse(data)
    b, _, _ = _parse(data)
    a.metadata = replace(a.metadata, converted_at=None)
    b.metadata = replace(b.metadata, converted_at=None)
    assert a.sections == b.sections
    assert a.figures == b.figures
    assert a.warnings == b.warnings
    assert a.metadata == b.metadata
