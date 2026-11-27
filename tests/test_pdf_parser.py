import io
from types import SimpleNamespace

import pytest

from doc2md.errors import DocumentParseError
from doc2md.model import Heading, PageBreakMarker, Placeholder, Table
from doc2md.parsers.pdf_parser import (
    PdfParser,
    flatten_outline,
    merge_bboxes,
    vector_figure_boxes,
)


def test_merge_bboxes_unions_overlapping():
    merged = merge_bboxes([(0, 0, 10, 10), (5, 5, 20, 20), (100, 100, 110, 110)])
    boxes = sorted(b for b, _ in merged)
    assert boxes == [(0, 0, 20, 20), (100, 100, 110, 110)]


def test_vector_figure_boxes_filters_small_single_and_page_sized():
    page = (600.0, 800.0)
    drawings = [
        (50, 50, 120, 120), (60, 60, 130, 130),  # figure (2 objects)
        (300, 300, 400, 400),                    # single rect
        (0, 0, 590, 790), (10, 10, 580, 780),    # page border
        (500, 500, 505, 505), (501, 501, 506, 506),  # too small
    ]
    assert vector_figure_boxes(drawings, [], page) == [(50, 50, 130, 130)]


def test_vector_figure_boxes_ignores_drawings_inside_tables():
    drawings = [(50, 50, 120, 120), (60, 60, 130, 130)]
    assert vector_figure_boxes(drawings, [(0, 0, 200, 200)], (600, 800)) == []


def test_flatten_outline_levels_saturate_at_six():
    def dest(title, page):
        return SimpleNamespace(title=title, page=page)

    nested = [dest("A", 0)]
    inner = nested
    for n in range(1, 8):
        child = [dest(f"L{n}", n)]
        inner.append(child)
        inner = child
    flat = flatten_outline(nested, lambda d: d.page)
    assert [lvl for _, lvl, _ in flat] == [1, 2, 3, 4, 5, 6, 6, 6]


def _pdf(page_streams: list[bytes]) -> bytes:
    """Build a minimal PDF with one Helvetica text stream per page."""
    objs: list[bytes] = []
    n = len(page_streams)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    font_id = 3 + 2 * n
    for i, stream in enumerate(page_streams):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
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


def _text(size: int, y: int, s: str) -> bytes:
    return f"BT /F1 {size} Tf 72 {y} Td ({s}) Tj ET\n".encode()


def test_page_markers_total_pages_and_heading_quantization(tmp_path):
    p1 = _text(24, 760, "Title") + _text(10, 700, "body one") + _text(10, 680, "body two")
    p2 = _text(10, 700, "page two body") + _text(10, 680, "more body")
    path = tmp_path / "a.pdf"
    path.write_bytes(_pdf([p1, p2]))
    model = PdfParser().parse(path)
    assert model.metadata.total_pages == 2
    assert [s.blocks[0] for s in model.sections] == [PageBreakMarker(1), PageBreakMarker(2)]
    headings = [b for s in model.sections for b in s.blocks if isinstance(b, Heading)]
    assert [(h.level, h.text) for h in headings] == [(1, "Title")]


def test_scanned_page_uses_hook_and_all_scanned_flag(tmp_path):
    path = tmp_path / "s.pdf"
    path.write_bytes(_pdf([b"", b""]))
    seen = []

    def hook(ctx):
        seen.append(ctx.page_number)
        return None

    parser = PdfParser(scanned_page_hook=hook)
    model = parser.parse(path)
    assert seen == [1, 2]
    assert parser.last_details.all_pages_scanned
    assert all(isinstance(s.blocks[1], Placeholder) for s in model.sections)


def test_header_footer_excluded_only_when_enabled(tmp_path):
    pages = [_text(10, 800, "HEADER") + _text(10, 400, f"body {n}") for n in range(4)]
    path = tmp_path / "h.pdf"
    path.write_bytes(_pdf(pages))

    def texts(model):
        return [r.text for s in model.sections for b in s.blocks if hasattr(b, "runs") for r in b.runs]

    assert texts(PdfParser().parse(path)).count("HEADER") == 4
    parser = PdfParser(exclude_headers_footers=True)
    assert "HEADER" not in texts(parser.parse(path))
    assert [r.excerpt for r in parser.last_details.exclusions] == ["HEADER"] * 4
    assert PdfParser().last_details.exclusions == []


def test_encrypted_pdf_raises_password_protected(tmp_path):
    from pypdf import PdfReader, PdfWriter

    src = tmp_path / "plain.pdf"
    src.write_bytes(_pdf([_text(10, 700, "x")]))
    writer = PdfWriter()
    writer.append(PdfReader(str(src)))
    writer.encrypt("secret")
    enc = tmp_path / "enc.pdf"
    with open(enc, "wb") as fh:
        writer.write(fh)
    with pytest.raises(DocumentParseError, match="password_protected"):
        PdfParser().parse(enc)


def test_corrupt_file_raises_parse_error(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(DocumentParseError):
        PdfParser().parse(bad)


# ---- raster image extraction (task 3.3) ----

def _pdf_with_image(x: int, y: int, w: int, h: int) -> bytes:
    """One page (595x842) with text and a 2x2 RGB image drawn at (x, y) sized w x h."""
    content = _text(10, 780, "caption text") + f"q {w} 0 0 {h} {x} {y} cm /Im1 Do Q\n".encode()
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> "
        b"/XObject << /Im1 6 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB "
        b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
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


def test_raster_image_bytes_are_rendered_to_png(tmp_path):
    from PIL import Image

    path = tmp_path / "img.pdf"
    path.write_bytes(_pdf_with_image(100, 400, 200, 100))
    model = PdfParser().parse(path)
    assert len(model.figures) == 1
    fig = model.figures[0]
    assert fig.source_ext == "png" and fig.image_bytes
    img = Image.open(io.BytesIO(fig.image_bytes))
    assert img.format == "PNG" and img.width > 0 and img.height > 0


def test_raster_image_beyond_page_is_clipped(tmp_path):
    from PIL import Image

    path = tmp_path / "wide.pdf"
    path.write_bytes(_pdf_with_image(445, 600, 200, 200))  # spills 50pt over the right edge (25% off-page)
    fig = PdfParser().parse(path).figures[0]
    assert fig.image_bytes
    img = Image.open(io.BytesIO(fig.image_bytes))
    # visible part is 150 x 200 pt at 200 dpi
    assert img.width <= 150 * 200 / 72 + 4 and img.height <= 200 * 200 / 72 + 4


def test_raster_render_failure_leaves_none_without_raising(monkeypatch, tmp_path):
    monkeypatch.setattr(PdfParser, "_render_region", staticmethod(lambda page, box: None))
    path = tmp_path / "img.pdf"
    path.write_bytes(_pdf_with_image(100, 400, 200, 100))
    model = PdfParser().parse(path)
    assert model.figures[0].image_bytes is None


def test_render_region_swallows_exceptions_and_rejects_empty_box():
    class BadPage:
        bbox = (0.0, 0.0, 100.0, 100.0)

        def crop(self, box):
            raise RuntimeError("boom")

    assert PdfParser._render_region(BadPage(), (10.0, 10.0, 50.0, 50.0)) is None
    assert PdfParser._render_region(BadPage(), (200.0, 200.0, 300.0, 300.0)) is None
