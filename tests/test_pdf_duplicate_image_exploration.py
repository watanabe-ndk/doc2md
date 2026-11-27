"""Bug condition exploration: background / underlay raster images become figures.

These tests assert the EXPECTED (fixed) behaviour, so they fail on unfixed code.
"""
import io
from pathlib import Path

import pytest

from doc2md.parsers.pdf_parser import PdfParser

PAGE_W, PAGE_H = 600, 400


def _pdf_images(images: list[tuple[int, int, int, int]], text: str = "caption text",
                page_w: int = PAGE_W, page_h: int = PAGE_H) -> bytes:
    """One page with text and 2x2 RGB images drawn in the given order (x, y, w, h; PDF coords)."""
    content = b"BT /F1 10 Tf 72 %d Td (%s) Tj ET\n" % (page_h - 20, text.encode())
    for x, y, w, h in images:
        content += f"q {w} 0 0 {h} {x} {y} cm /Im1 Do Q\n".encode()
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {page_w} {page_h}] "
        f"/Resources << /Font << /F1 5 0 R >> /XObject << /Im1 6 0 R >> >> /Contents 4 0 R >>".encode(),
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


def _parse(tmp_path, data: bytes):
    path = tmp_path / "x.pdf"
    path.write_bytes(data)
    return PdfParser().parse(path)


def _ids(model):
    return [f.figure_id for f in model.figures]


def _exclusion_warnings(model):
    return [w for w in model.warnings if "p001-" in w.message or "p002-" in w.message]


# figure order is by (top, left): huge background (top < 0) is 001, small image is 002
HUGE_BG = (-1500, -1000, 3000, 2000)
SMALL = (100, 200, 100, 80)


@pytest.mark.parametrize("text", ["caption", "caption " * 200])
def test_huge_background_image_is_excluded(tmp_path, text):
    model = _parse(tmp_path, _pdf_images([HUGE_BG, SMALL], text=text))
    assert _ids(model) == ["p001-002"]
    warns = _exclusion_warnings(model)
    assert len(warns) == 1
    msg = warns[0].message
    assert "p001-001" in msg and "background_on_page" in msg
    assert warns[0].location == "page 1"


def test_full_page_background_image_is_excluded(tmp_path):
    full = (10, 5, 580, 390)  # ~94% of the page
    model = _parse(tmp_path, _pdf_images([full, SMALL]))
    assert _ids(model) == ["p001-002"]
    warns = _exclusion_warnings(model)
    assert len(warns) == 1
    assert "p001-001" in warns[0].message and "background_coverage" in warns[0].message


def test_underlay_image_is_excluded_and_inner_image_kept(tmp_path):
    x_img = (50, 50, 400, 300)    # drawn first (underneath)
    y_img = (60, 60, 336, 250)    # 70% of X's area, fully inside X
    model = _parse(tmp_path, _pdf_images([x_img, y_img]))
    assert _ids(model) == ["p001-002"]
    warns = _exclusion_warnings(model)
    assert len(warns) == 1
    assert "p001-001" in warns[0].message and "underlay" in warns[0].message


SAMPLE = Path(r"C:\Users\watanabe.itsuki\Desktop\poc\pdftool-compare\samples\セクション1\01_01_コースへようこそ.pdf")


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample PDF not available")
def test_sample_page2_keeps_only_photo(tmp_path):
    model = PdfParser().parse(SAMPLE)
    assert [f.figure_id for f in model.figures if f.figure_id.startswith("p002-")] == ["p002-002"]
    assert len([w for w in model.warnings if "p002-" in w.message]) == 2


def test_huge_background_is_not_rendered_as_figure(tmp_path):
    # Pre-fix observation (the huge background was output as a whole-page render,
    # about page size x 200/72 px) is recorded in the spec / task 1 report.
    model = _parse(tmp_path, _pdf_images([HUGE_BG, SMALL]))
    assert "p001-001" not in _ids(model)
    warns = [w for w in _exclusion_warnings(model) if "p001-001" in w.message]
    assert len(warns) == 1
    assert "background_on_page" in warns[0].message
    assert warns[0].location == "page 1"
