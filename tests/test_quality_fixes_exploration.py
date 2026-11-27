"""Bug condition exploration tests for spec doc2md-conversion-quality-fixes (task 1).

These tests assert the EXPECTED behavior of the six quality bugs. They are
meant to FAIL on unfixed code; each failure is a counterexample that confirms
the bug. After the fixes (task 3) they must pass unchanged.
"""
from __future__ import annotations

import io
import zlib
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from doc2md.config import Config
from doc2md.fidelity.checker import check_segments
from doc2md.model import Paragraph
from doc2md.orchestrator import convert_document
from doc2md.parsers.docx_parser import parse_docx
from doc2md.render.markdown_renderer import render

docx = pytest.importorskip("docx")
openpyxl = pytest.importorskip("openpyxl")
from PIL import Image  # noqa: E402

CAPTION = "図1 四半期別売上推移"


# --------------------------------------------------------------- fixtures
def _png_bytes(size=(120, 60)) -> bytes:
    img = Image.new("RGB", size, "white")
    for x in range(0, size[0], 10):
        for y in range(size[1]):
            img.putpixel((x, y), (60, 120, 200))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _merged_table_docx(path: Path) -> None:
    d = docx.Document()
    t = d.add_table(rows=5, cols=4)
    t.style = "Table Grid"
    t.cell(0, 0).merge(t.cell(1, 0)).text = "地域"
    t.cell(0, 1).merge(t.cell(0, 3)).text = "売上(百万円)"
    for i, s in enumerate(["上期", "下期", "合計"], start=1):
        t.cell(1, i).text = s
    for r, (name, a, b) in enumerate([("東日本", 120, 140), ("西日本", 90, 110), ("海外", 40, 70)], start=2):
        t.cell(r, 0).text = name
        t.cell(r, 1).text = str(a)
        t.cell(r, 2).text = str(b)
        t.cell(r, 3).text = str(a + b)
    d.save(path)


def _caption_docx(path: Path) -> None:
    d = docx.Document()
    d.add_paragraph("四半期ごとの売上推移を示します。")
    png = path.parent / "chart.png"
    png.write_bytes(_png_bytes())
    d.add_picture(str(png))
    d.add_paragraph(CAPTION, style="Caption")
    d.add_paragraph("第4四半期に最も高い売上を記録しました。")
    d.save(path)


def _heading_docx(path: Path) -> None:
    d = docx.Document()
    d.add_heading("1. 概要", level=2)
    d.add_paragraph("売上高は前年比で増加しました。")
    d.save(path)


def _pdf(content: bytes, *, image: bytes | None = None, cjk: bool = False) -> bytes:
    """Minimal one-page PDF. Optional PNG-as-raw-RGB image XObject and CJK font."""
    objs: list[bytes] = []
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    xobj = " /XObject << /Im1 6 0 R >>" if image is not None else ""
    fonts = "/F1 5 0 R" + (" /F2 7 0 R" if cjk else "")
    objs.append(
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        f"/Resources << /Font << {fonts} >>{xobj} >> /Contents 4 0 R >>".encode()
    )
    objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    if image is not None:
        im = Image.open(io.BytesIO(image)).convert("RGB")
        raw = zlib.compress(im.tobytes())
        objs.append(
            f"<< /Type /XObject /Subtype /Image /Width {im.width} /Height {im.height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(raw)} >>\nstream\n".encode() + raw + b"\nendstream"
        )
    else:
        objs.append(b"<< >>")
    objs.append(
        b"<< /Type /Font /Subtype /Type0 /BaseFont /HeiseiKakuGo-W5 /Encoding /UniJIS-UCS2-H "
        b"/DescendantFonts [<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HeiseiKakuGo-W5 "
        b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Japan1) /Supplement 2 >> /DW 1000 >>] >>"
    )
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


def _latin_lines(lines: list[str], x=50, y=780, size=12, leading=14) -> bytes:
    parts = [b"BT /F1 %d Tf %d TL %d %d Td" % (size, leading, x, y)]
    for line in lines:
        parts.append(b"(" + line.encode("latin-1") + b") Tj T*")
    parts.append(b"ET")
    return b" ".join(parts)


def _convert(path: Path, out: Path, **kw):
    cfg = Config(output_dir=out, overwrite=True, **kw)
    result = convert_document(path, path.parent, cfg)
    mds = list(out.rglob("*.md"))
    md = mds[0].read_text(encoding="utf-8") if mds else ""
    return result, md, out


# ------------------------------------------------------------------ bug 1
def test_docx_merged_cells_render_as_html_table(tmp_path):
    p = tmp_path / "t.docx"
    _merged_table_docx(p)
    md = render(parse_docx(p))
    assert "<table>" in md
    assert 'rowspan="2"' in md
    assert 'colspan="3"' in md
    for s in ["地域", "売上(百万円)", "上期", "下期", "合計", "東日本", "西日本", "海外"]:
        assert s in md


# ------------------------------------------------------------------ bug 2
def test_docx_caption_appears_exactly_once(tmp_path):
    p = tmp_path / "c.docx"
    _caption_docx(p)
    result, md, _ = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    # The image alt text legitimately carries the caption; count standalone lines only.
    standalone = [ln for ln in md.splitlines() if ln.strip() == CAPTION]
    assert len(standalone) == 1, standalone
    extras = [d for d in (result.fidelity.diffs if result.fidelity else []) if d.kind == "extra"]
    assert extras == []


# ------------------------------------------------------------------ bug 3
def test_pdf_raster_image_extracted_without_duplicate_warnings(tmp_path):
    p = tmp_path / "img.pdf"
    p.write_bytes(
        _pdf(
            b"BT /F1 12 Tf 50 800 Td (Figure test page) Tj ET q 200 0 0 100 50 600 cm /Im1 Do Q",
            image=_png_bytes((200, 100)),
        )
    )
    out = tmp_path / "out"
    result, md, _ = _convert(p, out)
    assert result.status == "success", result.errors
    fig_warnings = [w.message for w in result.warnings if "Figure" in w.message or "図" in w.message]
    pngs = list(out.rglob("*.png"))
    assert pngs, f"raster image was not saved under assets/ (warnings={fig_warnings})"
    assert result.figures_extracted == 1, (result.figures_extracted, fig_warnings)
    assert fig_warnings == []
    assert len(result.warnings) == 0 or all("Fidelity" in w.message for w in result.warnings)


# ------------------------------------------------------------------ bug 4
def test_pdf_wrapped_japanese_paragraph_joined(tmp_path):
    from doc2md.parsers.pdf_parser import PdfParser

    line1 = "本報告書は二〇二四年度の事業実績を要約したものです詳細は社内ポータルを参照して"
    line2 = "ください"
    ops = []
    for i, text in enumerate([line1, line2]):
        hexs = text.encode("utf-16-be").hex().upper()
        ops.append(f"BT /F2 12 Tf 50 {780 - 14 * i} Td <{hexs}> Tj ET")
    p = tmp_path / "jp.pdf"
    p.write_bytes(_pdf(" ".join(ops).encode(), cjk=True))
    model = PdfParser().parse(p)
    paras = [b for s in model.sections for b in s.blocks if isinstance(b, Paragraph)]
    texts = ["".join(r.text for r in para.runs) for para in paras]
    assert len(texts) == 1, texts
    assert texts[0] == line1 + line2  # no whitespace between Japanese chars


# ------------------------------------------------------------------ bug 5
def test_fidelity_no_false_positive_for_docx_heading(tmp_path):
    p = tmp_path / "h.docx"
    _heading_docx(p)
    result, _, _ = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    assert result.fidelity is not None and result.fidelity.diffs == []


def test_fidelity_no_false_positive_for_multiline_pdf(tmp_path):
    p = tmp_path / "m.pdf"
    p.write_bytes(
        _pdf(
            _latin_lines(
                [
                    "The quarterly report summarizes results for the",
                    "fiscal year and describes the main activities of",
                    "each department in detail.",
                ]
            )
        )
    )
    result, _, _ = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    assert result.fidelity is not None and result.fidelity.diffs == []


def test_fidelity_ignores_numbering_marker_and_whitespace():
    diffs = check_segments([("document", "1. 概要\n本文です")], [("document", "概要 本文です")])
    assert diffs.diffs == []


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    words=st.lists(st.text(alphabet="abcdefghあいうえお漢字", min_size=1, max_size=6), min_size=1, max_size=6),
    seps=st.lists(st.sampled_from([" ", "\n", "  ", "\u3000"]), min_size=6, max_size=6),
)
def test_fidelity_property_whitespace_only_differences_are_not_diffs(words, seps):
    expected = "".join(words)
    actual = "".join(w + seps[i % len(seps)] for i, w in enumerate(words))
    assert check_segments([("document", expected)], [("document", actual)]).diffs == []


def test_fidelity_still_detects_real_loss():
    res = check_segments([("document", "売上高は増加")], [("document", "売上高は増")])
    assert res.diffs, "a dropped character must still be reported"


# ------------------------------------------------------------------ bug 6
def _form_sheet(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "申請書"
    for col in range(1, 31):
        ws.column_dimensions[ws.cell(1, col).column_letter].width = 2.5
    ws.merge_cells("B2:AC2")
    ws["B2"] = "経費精算申請書"
    for i, (k, v) in enumerate([("申請者", "山田 太郎"), ("所属", "情報システム部")]):
        r = 4 + i * 2
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=7)
        ws.merge_cells(start_row=r, start_column=8, end_row=r, end_column=29)
        ws.cell(r, 2, k)
        ws.cell(r, 8, v)
    wb.save(path)


def test_grid_sheet_label_value_pairs(tmp_path):
    from doc2md.parsers.xlsx_parser import parse_xlsx

    p = tmp_path / "form.xlsx"
    _form_sheet(p)
    model = parse_xlsx(p)
    md = render(model)
    assert "申請者: 山田 太郎" in md
    assert "所属: 情報システム部" in md
    assert not any("ラベルと値の組を構成できませんでした" in w.message for w in model.warnings)
