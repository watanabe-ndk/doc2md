"""保存(Preservation)のプロパティテスト(pdf-bullet-alignment-fix タスク2、PDF)。

マーカーだけの行を含まないページ(isBugCondition が偽)の出力が、修正前後で変わらないことを表明する。
修正前のコードで成功し、修正後も成功し続ける。入力にはマーカーだけの行を含めない。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8**
"""

from __future__ import annotations

import io
import re
import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from doc2md.config import Config
from doc2md.model import Heading, ImageRef, Paragraph, Placeholder, Table
from doc2md.orchestrator import convert_document
from doc2md.parsers.pdf_parser import PdfParser
from doc2md.render.markdown_renderer import RenderOptions, render

_SETTINGS = settings(max_examples=20, deadline=None)

_WORD = st.text(alphabet=st.sampled_from(list("abcdefghmnoprstuvwxyz")), min_size=2, max_size=7)
_LINE = st.lists(_WORD, min_size=1, max_size=3).map(" ".join)

# 同じ幅の行(同じ文字の同じ繰り返し)。右端条件で連結が決まるため、行の長さをそろえる。
_PARA_LINES = st.builds(
    lambda c, n, k: [c * n] * k,
    st.just("m"),
    st.just(8),
    st.integers(min_value=1, max_value=3),
)

_FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)


# --- PDF fixture helpers (same construction as tests/test_pdf_parser.py) -------------


def _pdf(page_streams: list[bytes]) -> bytes:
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
    return _assemble(objs)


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


def _pdf_with_image() -> bytes:
    content = (
        b"BT /F1 10 Tf 72 780 Td (caption text) Tj ET\n"
        b"q 200 0 0 100 100 400 cm /Im1 Do Q\n"
    )
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    return _assemble(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> "
            b"/XObject << /Im1 6 0 R >> >> /Contents 4 0 R >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB "
            b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
        ]
    )


def _t(size: int, y: int, s: str, x: int = 72) -> bytes:
    return f"BT /F1 {size} Tf {x} {y} Td ({s}) Tj ET\n".encode()


def _parse(data: bytes, **kw):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "doc.pdf"
        path.write_bytes(data)
        parser = PdfParser(**kw)
        model = parser.parse(path)
        return model, parser


def _plain(block) -> tuple:
    if isinstance(block, Heading):
        return ("h", block.level, block.text)
    if isinstance(block, Paragraph):
        return ("p", "".join(r.text for r in block.runs))
    raise AssertionError(type(block))


# --- 3.1 / 3.3: headings and multi-line paragraphs -------------------------------------


def _body_outweighs_headings(blocks) -> bool:
    """本文サイズは文字数の最頻サイズで決まるため、段落の文字数が見出しより多い入力に限る。"""
    h = sum(len(d) for k, d in blocks if k == "h")
    p = sum(len(x) for k, d in blocks if k == "p" for x in d)
    return p > h and any(k == "p" for k, _ in blocks)


@given(
    st.lists(
        st.one_of(
            st.tuples(st.just("h"), _LINE),
            st.tuples(st.just("p"), _PARA_LINES),
        ),
        min_size=1,
        max_size=7,
    ).filter(_body_outweighs_headings)
)
@_SETTINGS
def test_headings_and_paragraphs_are_preserved(blocks):
    """見出し(大きいフォント)と段落(連続行は連結、間隔が空けば別段落)の出力が変わらない。"""
    stream = b""
    expected: list[tuple] = []
    y = 790
    for kind, data in blocks:
        if kind == "h":
            stream += _t(24, y, data)
            expected.append(("h", 1, data))
            y -= 50
        else:
            for ln in data:
                stream += _t(10, y, ln)
                y -= 12
            expected.append(("p", " ".join(data)))
            y -= 38
    model, _ = _parse(_pdf([stream]))
    blocks_out = model.sections[0].blocks[1:]
    assert [_plain(b) for b in blocks_out] == expected
    assert model.warnings == []


# --- 3.2: marker + body on the same line stays a standalone line -----------------------


@given(
    st.lists(
        st.tuples(st.sampled_from(["- ", "1. ", "2. "]), _LINE),
        min_size=1,
        max_size=6,
    )
)
@_SETTINGS
def test_inline_marker_and_numbered_lines_are_not_joined(items):
    """「- 本文」「1. 本文」の行は、段落連結されず、1行ごとの段落のまま出る。"""
    stream = b""
    y = 790
    for prefix, text in items:
        stream += _t(10, y, prefix + text)
        y -= 12
    model, _ = _parse(_pdf([stream]))
    out = [_plain(b) for b in model.sections[0].blocks[1:]]
    assert out == [("p", prefix + text) for prefix, text in items]


# --- 3.4: tables and figures -------------------------------------------------------------


def _table_stream(cells: list[list[str]]) -> bytes:
    rows, cols = len(cells), len(cells[0])
    x0, y0, w, h = 100, 600, 100, 20
    parts = ["0.5 w"]
    for r in range(rows + 1):
        parts.append(f"{x0} {y0 - r * h} m {x0 + cols * w} {y0 - r * h} l S")
    for c in range(cols + 1):
        parts.append(f"{x0 + c * w} {y0} m {x0 + c * w} {y0 - rows * h} l S")
    stream = ("\n".join(parts) + "\n").encode()
    for r in range(rows):
        for c in range(cols):
            stream += _t(10, y0 - r * h - 15, cells[r][c], x=x0 + c * w + 10)
    return stream


@given(
    st.lists(st.lists(_WORD, min_size=2, max_size=2), min_size=2, max_size=4),
    _WORD,
    _WORD,
)
@_SETTINGS
def test_tables_and_surrounding_text_are_preserved(cells, before, after):
    """表の内容は Table になり、表内の文字は本文に出ない。前後の段落は変わらない。"""
    stream = _t(10, 780, before) + _table_stream(cells) + _t(10, 400, after)
    model, _ = _parse(_pdf([stream]))
    out = model.sections[0].blocks[1:]
    assert len(out) == 3
    assert _plain(out[0]) == ("p", before)
    assert isinstance(out[1], Table)
    assert [[c.text for c in row] for row in out[1].rows] == cells
    assert _plain(out[2]) == ("p", after)
    assert model.figures == []


def test_raster_figure_ids_are_preserved():
    """ラスター画像の図 ID と、変換後の assets/<stem>/ の配置が変わらない。"""
    model, _ = _parse(_pdf_with_image())
    assert [f.figure_id for f in model.figures] == ["p001-001"]
    fig = model.figures[0]
    assert fig.kind == "image" and fig.bbox == (100.0, 342.0, 300.0, 442.0)
    out_blocks = model.sections[0].blocks
    assert [type(b) for b in out_blocks] == [type(out_blocks[0]), Paragraph, ImageRef]


def test_figure_asset_layout_end_to_end(tmp_path):
    src = tmp_path / "fig doc.pdf"
    src.write_bytes(_pdf_with_image())
    out = tmp_path / "out"
    result = convert_document(src, tmp_path, Config(output_dir=out, overwrite=True))
    assert result.status == "success", result.errors
    md = _FRONT_MATTER.sub("", (out / "fig doc.md").read_text(encoding="utf-8"), 1)
    refs = re.findall(r"!\[[^\]]*\]\(([^)]*)\)", md)
    assert refs == ["assets/fig%20doc/p001-001.png"]
    assert (out / "assets" / "fig doc" / "p001-001.png").is_file()
    assert "caption text" in md


# --- 3.5: no text layer -> OCR hook / placeholder -----------------------------------------


@given(st.integers(min_value=1, max_value=3))
@_SETTINGS
def test_scanned_pages_use_hook_and_placeholder(n):
    seen = []

    def hook(ctx):
        seen.append(ctx.page_number)
        return None

    model, parser = _parse(_pdf([b""] * n), scanned_page_hook=hook)
    assert seen == list(range(1, n + 1))
    assert parser.last_details.all_pages_scanned
    assert parser.last_details.scanned_pages == list(range(1, n + 1))
    assert all(isinstance(s.blocks[1], Placeholder) for s in model.sections)


# --- 3.6: header / footer exclusion ---------------------------------------------------------


@given(st.lists(_WORD, min_size=4, max_size=4, unique=True), _WORD)
@_SETTINGS
def test_header_footer_exclusion_is_preserved(bodies, header):
    pages = [_t(10, 800, "HEAD " + header) + _t(10, 400, b) for b in bodies]
    data = _pdf(pages)

    def texts(model):
        return [_plain(b)[1] for s in model.sections for b in s.blocks[1:]]

    kept, _ = _parse(data)
    assert texts(kept) == [t for b in bodies for t in ("HEAD " + header, b)]

    model, parser = _parse(data, exclude_headers_footers=True)
    assert texts(model) == bodies
    assert [r.excerpt for r in parser.last_details.exclusions] == ["HEAD " + header] * 4


# --- 3.7: bookmarks ----------------------------------------------------------------------------


def test_bookmark_headings_and_unmatched_warning(tmp_path):
    from pypdf import PdfReader, PdfWriter

    src = tmp_path / "plain.pdf"
    src.write_bytes(
        _pdf([_t(10, 700, "Chapter one") + _t(10, 680, "body text"), _t(10, 700, "other")])
    )
    writer = PdfWriter()
    writer.append(PdfReader(str(src)))
    writer.add_outline_item("Chapter one", 0)
    writer.add_outline_item("Missing title", 1)
    bm = tmp_path / "bm.pdf"
    with open(bm, "wb") as fh:
        writer.write(fh)

    model = PdfParser().parse(bm)
    page1 = [_plain(b) for b in model.sections[0].blocks[1:]]
    assert page1 == [("h", 1, "Chapter one"), ("p", "body text")]
    assert [(w.message, w.location) for w in model.warnings] == [
        ("しおり「Missing title」に対応する本文行が見つかりません", "page 2")
    ]


# --- 3.8: determinism ----------------------------------------------------------------------------


@given(st.lists(_LINE, min_size=1, max_size=5))
@_SETTINGS
def test_same_input_renders_identically_twice(lines):
    stream = b"".join(_t(10, 790 - 12 * i, ln) for i, ln in enumerate(lines))
    data = _pdf([stream])
    a, _ = _parse(data)
    b, _ = _parse(data)
    opts = RenderOptions(include_front_matter=False)
    assert render(a, opts) == render(b, opts)
