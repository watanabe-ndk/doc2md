"""Bug condition exploration tests for pdf-bullet-alignment-fix (task 1, PDF).

**Validates: Requirements 1.1, 1.2, 1.3, 1.4**

These assert the EXPECTED (fixed) behavior and are expected to FAIL on unfixed code.
"""
from __future__ import annotations

import io

import pytest

from doc2md.model import Heading
from doc2md.parsers.pdf_parser import PdfParser
from doc2md.render.markdown_renderer import render

# Marker characters are placed with a custom /Differences encoding so that the
# extracted text is the real Unicode character (WinAnsi alone lacks ・ ● ■).
_GLYPHS = {"•": "bullet", "・": "uni30FB", "●": "uni25CF", "■": "uni25A0", "–": "endash"}
_CODES = {ch: 128 + i for i, ch in enumerate(_GLYPHS)}


def _pdf(stream: bytes) -> bytes:
    diff = " ".join(f"{_CODES[c]} /{g}" for c, g in _GLYPHS.items())
    last = 128 + len(_GLYPHS) - 1
    widths = " ".join(["500"] * len(_GLYPHS))
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        (
            f"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /FirstChar 128 /LastChar {last} "
            f"/Widths [{widths}] /Encoding << /Type /Encoding /BaseEncoding /WinAnsiEncoding "
            f"/Differences [{diff}] >> >>"
        ).encode(),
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


def _marker(size: int, x: int, y: int, ch: str) -> bytes:
    return b"BT /F2 %d Tf %d %d Td (\\%03o) Tj ET\n" % (size, x, y, _CODES[ch])


def _text(size: int, x: int, y: int, s: str) -> bytes:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET\n".encode()


BODIES = [f"item body number {n}" for n in range(1, 7)]


def _list_page(marker_size: int, ch: str = "•", bodies=BODIES, heading: bool = True, y_off: int = 0) -> bytes:
    s = b""
    if heading:
        s += _text(10, 72, 780, "intro line")
    for i, body in enumerate(bodies):
        y = 700 - 40 * i
        s += _marker(marker_size, 72, y + y_off, ch)
        s += _text(10, 120, y, body)
    return s


def _convert(tmp_path, stream: bytes):
    path = tmp_path / "b.pdf"
    path.write_bytes(_pdf(stream))
    model = PdfParser().parse(path)
    return model, render(model)


def _bullet_lines(md: str) -> list[str]:
    body = md.split("\n---\n", 1)[-1]
    return [ln for ln in body.splitlines() if ln.startswith("- ")]


def test_large_markers_not_headings_and_paired_in_order(tmp_path):
    model, md = _convert(tmp_path, _list_page(24))
    heads = [b.text for s in model.sections for b in s.blocks if isinstance(b, Heading)]
    assert not any(h.strip() == "•" for h in heads), md
    assert _bullet_lines(md) == [f"- {b}" for b in BODIES], md


def test_same_size_markers_become_list_items(tmp_path):
    # Marker is body-sized (never a heading) but sits slightly higher than the body
    # baseline, so it is extracted as its own line (a same-line "• text" is a preserved case).
    model, md = _convert(tmp_path, _list_page(10, y_off=6))
    assert _bullet_lines(md) == [f"- {b}" for b in BODIES], md
    assert "•" not in md, md


@pytest.mark.parametrize("ch", ["•", "・", "●", "■", "–"])
def test_each_marker_char_becomes_list_item(tmp_path, ch):
    model, md = _convert(tmp_path, _list_page(24, ch, BODIES[:3]))
    assert _bullet_lines(md) == [f"- {b}" for b in BODIES[:3]], md


def test_unpaired_markers_not_headings_and_warn_once_each(tmp_path):
    s = _text(10, 72, 780, "intro line")
    for i in range(2):
        s += _marker(24, 72, 700 - 40 * i, "•")  # no body text on these lines
    model, md = _convert(tmp_path, s)
    heads = [b.text for sec in model.sections for b in sec.blocks if isinstance(b, Heading)]
    assert not any(h.strip() == "•" for h in heads), md
    assert "•" in md  # content not dropped
    marker_warnings = [w for w in model.warnings if "箇条書き" in w.message]
    assert len(marker_warnings) == 2, model.warnings
