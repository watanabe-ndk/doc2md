import tempfile
import zipfile
from pathlib import Path

import docx
import pytest
from hypothesis import given, settings, strategies as st
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from doc2md.errors import DocumentParseError
from doc2md.model import (
    Footnote,
    Heading,
    ImageRef,
    ListItem,
    Paragraph,
    Table,
)
from doc2md.parsers.docx_parser import parse_docx
from doc2md.render.markdown_renderer import _render_table

def _make_png() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (255, 0, 0)).save(buf, format="PNG")
    return buf.getvalue()


PNG_1PX = _make_png()


def _blocks(model):
    assert len(model.sections) == 1
    return model.sections[0].blocks


def test_headings_1_to_9_saturate_at_6(tmp_path: Path):
    d = docx.Document()
    for n in range(1, 10):
        d.add_heading(f"見出し{n}", level=n)
    p = tmp_path / "h.docx"
    d.save(p)
    heads = [b for b in _blocks(parse_docx(p)) if isinstance(b, Heading)]
    assert [h.level for h in heads] == [1, 2, 3, 4, 5, 6, 6, 6, 6]
    assert [h.original_level for h in heads] == [None] * 6 + [7, 8, 9]
    assert [h.text for h in heads] == [f"見出し{n}" for n in range(1, 10)]


def test_nested_lists_and_order(tmp_path: Path):
    d = docx.Document()
    d.add_paragraph("intro")
    d.add_paragraph("a", style="List Bullet")
    d.add_paragraph("b", style="List Bullet 2")
    d.add_paragraph("c", style="List Number")
    p = tmp_path / "l.docx"
    d.save(p)
    blocks = _blocks(parse_docx(p))
    assert isinstance(blocks[0], Paragraph)
    items = [b for b in blocks if isinstance(b, ListItem)]
    assert [(i.level, i.ordered) for i in items] == [(0, False), (1, False), (0, True)]


def test_merged_cells_horizontal_regular_and_2d_irregular(tmp_path: Path):
    d = docx.Document()
    t1 = d.add_table(rows=2, cols=3)
    for r in range(2):
        for c in range(3):
            t1.cell(r, c).text = f"{r}{c}"
    t1.cell(0, 0).merge(t1.cell(0, 1))  # horizontal only
    t2 = d.add_table(rows=2, cols=2)
    t2.cell(0, 0).merge(t2.cell(1, 1))  # 2-D block
    p = tmp_path / "t.docx"
    d.save(p)
    tables = [b for b in _blocks(parse_docx(p)) if isinstance(b, Table)]
    a, b = tables
    assert a.is_html_required is True
    assert a.rows[0][0].colspan == 2 and a.rows[0][0].is_merge_origin
    assert not a.rows[0][1].is_merge_origin and a.rows[0][1].text == ""
    assert all(len(r) == 3 for r in a.rows)
    assert b.is_html_required is True
    assert b.rows[0][0].colspan == 2 and b.rows[0][0].rowspan == 2


def test_vertical_merge_sets_rowspan(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text = "top"
    t.cell(0, 0).merge(t.cell(2, 0))
    p = tmp_path / "v.docx"
    d.save(p)
    tbl = [b for b in _blocks(parse_docx(p)) if isinstance(b, Table)][0]
    assert tbl.rows[0][0].rowspan == 3 and tbl.rows[0][0].text == "top"
    assert not tbl.rows[1][0].is_merge_origin
    assert tbl.is_html_required is True


def test_hyperlink_and_bold_italic(tmp_path: Path):
    d = docx.Document()
    para = d.add_paragraph()
    para.add_run("B").bold = True
    para.add_run("I").italic = True
    rid = d.part.relate_to(
        "https://example.com/", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True
    )
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), rid)
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "link"
    r.append(t)
    h.append(r)
    para._p.append(h)
    p = tmp_path / "k.docx"
    d.save(p)
    runs = _blocks(parse_docx(p))[0].runs
    assert [(r.text, r.bold, r.italic, r.link_url) for r in runs] == [
        ("B", True, False, None),
        ("I", False, True, None),
        ("link", False, False, "https://example.com/"),
    ]


def _add_footnotes(src: Path, dst: Path) -> None:
    fn_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:id="1"><w:p><w:r><w:t>脚注本文</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    )
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"</Types>",
                    b'<Override PartName="/word/footnotes.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/></Types>',
                )
            elif item.filename == "word/_rels/document.xml.rels":
                data = data.replace(
                    b"</Relationships>",
                    b'<Relationship Id="rIdFn1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes" Target="footnotes.xml"/></Relationships>',
                )
            zout.writestr(item, data)
        zout.writestr("word/footnotes.xml", fn_xml)


def test_footnote_is_collected(tmp_path: Path):
    d = docx.Document()
    para = d.add_paragraph("本文")
    run = para.add_run()
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), "1")
    run._r.append(ref)
    base = tmp_path / "base.docx"
    d.save(base)
    out = tmp_path / "fn.docx"
    _add_footnotes(base, out)
    blocks = _blocks(parse_docx(out))
    assert blocks[0].runs[0].text == "本文[^1]"
    assert blocks[-1] == Footnote(ref_id="1", text="脚注本文")


def test_image_collected_in_order_with_bytes(tmp_path: Path):
    img = tmp_path / "a.png"
    img.write_bytes(PNG_1PX)
    d = docx.Document()
    d.add_paragraph("before")
    d.add_picture(str(img))
    d.add_paragraph("after")
    p = tmp_path / "i.docx"
    d.save(p)
    model = parse_docx(p)
    kinds = [type(b).__name__ for b in _blocks(model)]
    assert kinds == ["Paragraph", "ImageRef", "Paragraph"]
    assert len(model.figures) == 1
    fig = model.figures[0]
    assert isinstance(fig, ImageRef) and fig.image_bytes == PNG_1PX
    assert fig.source_ext == "png"


def test_metadata_only_when_values_present(tmp_path: Path):
    d = docx.Document()
    d.core_properties.title = ""
    d.core_properties.author = "著者"
    p = tmp_path / "m.docx"
    d.save(p)
    meta = parse_docx(p).metadata
    assert meta.title is None
    assert meta.author == "著者"
    assert meta.source_format == "docx"


def test_corrupt_file_raises_parse_error(tmp_path: Path):
    p = tmp_path / "bad.docx"
    p.write_bytes(b"this is not a zip file")
    with pytest.raises(DocumentParseError):
        parse_docx(p)


def test_encrypted_ole_file_raises_parse_error(tmp_path: Path):
    p = tmp_path / "enc.docx"
    p.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 512)
    with pytest.raises(DocumentParseError, match="password_protected"):
        parse_docx(p)


# ---- merged-cell tables become HTML (quality fix 3.1) ---------------------


def _parse_tables(d, tmp_path: Path):
    p = tmp_path / "m.docx"
    d.save(p)
    return [b for b in _blocks(parse_docx(p)) if isinstance(b, Table)]


def test_horizontal_merge_renders_colspan_html(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=2, cols=3)
    for r in range(2):
        for c in range(3):
            t.cell(r, c).text = f"{r}{c}"
    t.cell(0, 0).merge(t.cell(0, 1))
    (tbl,) = _parse_tables(d, tmp_path)
    assert tbl.is_html_required is True
    out = "\n".join(_render_table(tbl))
    assert out.startswith("<table>") and 'colspan="2"' in out


def test_vertical_merge_renders_rowspan_html(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text = "top"
    t.cell(0, 0).merge(t.cell(2, 0))
    (tbl,) = _parse_tables(d, tmp_path)
    assert tbl.is_html_required is True
    out = "\n".join(_render_table(tbl))
    assert 'rowspan="3"' in out and out.count("top") == 1


def test_2d_merge_renders_both_spans_html(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "big"
    t.cell(0, 0).merge(t.cell(1, 1))
    (tbl,) = _parse_tables(d, tmp_path)
    out = "\n".join(_render_table(tbl))
    assert 'colspan="2"' in out and 'rowspan="2"' in out and out.count("big") == 1


def test_unmerged_table_stays_pipe_table(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=2, cols=2)
    for r in range(2):
        for c in range(2):
            t.cell(r, c).text = f"{r}{c}"
    (tbl,) = _parse_tables(d, tmp_path)
    assert tbl.is_html_required is False
    out = "\n".join(_render_table(tbl))
    assert "<table>" not in out and out.startswith("| 00 | 01 |")


@settings(max_examples=25, deadline=None)
@given(
    rows=st.integers(3, 4),
    cols=st.integers(2, 4),
    hmerge=st.booleans(),
    vmerge=st.booleans(),
)
def test_property_span_iff_html_table(rows, cols, hmerge, vmerge):
    """**Validates: Requirements 2.1, 3.2**"""
    d = docx.Document()
    t = d.add_table(rows=rows, cols=cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = f"X{r}Y{c}Z"
    if hmerge:
        t.cell(0, 0).merge(t.cell(0, 1))
    if vmerge:
        t.cell(1, cols - 1).merge(t.cell(rows - 1, cols - 1))
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "p.docx"
        d.save(p)
        (tbl,) = [b for b in _blocks(parse_docx(p)) if isinstance(b, Table)]
    out = "\n".join(_render_table(tbl))
    if hmerge or vmerge:
        assert out.startswith("<table>")
        assert ("colspan=" in out) == hmerge
        assert ("rowspan=" in out) == vmerge
        assert out.count("X0Y0Z") == 1
        if vmerge:
            assert out.count(f"X1Y{cols - 1}Z") == 1
    else:
        assert tbl.is_html_required is False
        assert "<table>" not in out


# ---- text boxes (task 3.7) ------------------------------------------------
from docx.oxml import parse_xml  # noqa: E402

from doc2md.model import ImageRef as _ImageRef, Paragraph as _Paragraph, ShapeText  # noqa: E402

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)


def _txbx(*paras: str) -> str:
    return "<w:txbxContent>" + "".join(
        f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paras
    ) + "</w:txbxContent>"


def _wps_run(*paras: str, fallback: bool = True) -> str:
    fb = (
        f"<mc:Fallback><w:pict><v:shape id='tb1'><v:textbox>{_txbx(*paras)}"
        "</v:textbox></v:shape></w:pict></mc:Fallback>"
        if fallback
        else ""
    )
    return (
        f"<w:r {_NS}><mc:AlternateContent><mc:Choice Requires='wps'><w:drawing>"
        "<wp:inline><wp:docPr id='1' name='TB'/><a:graphic><a:graphicData>"
        f"<wps:wsp><wps:txbx>{_txbx(*paras)}</wps:txbx></wps:wsp>"
        f"</a:graphicData></a:graphic></wp:inline></w:drawing></mc:Choice>{fb}"
        "</mc:AlternateContent></w:r>"
    )


def _parse_with_run(tmp_path: Path, run_xml: str | None, after: str = "後"):
    d = docx.Document()
    p = d.add_paragraph("前")
    if run_xml:
        p._p.append(parse_xml(run_xml))
    d.add_paragraph(after)
    f = tmp_path / "tb.docx"
    d.save(f)
    return parse_docx(f)


def test_wps_textbox_emitted_after_anchor_paragraph(tmp_path: Path):
    model = _parse_with_run(tmp_path, _wps_run("一行目", "二行目"))
    blocks = _blocks(model)
    assert isinstance(blocks[0], _Paragraph)
    assert blocks[1] == ShapeText(name="TB", paragraphs=["一行目", "二行目"])
    assert isinstance(blocks[2], _Paragraph)
    assert not any(isinstance(b, _ImageRef) for b in blocks)
    assert model.figures == []
    assert model.warnings == []


def test_drawingml_textbox_in_plain_drawing(tmp_path: Path):
    run = (
        f"<w:r {_NS}><w:drawing><wp:anchor><wp:docPr id='2' name='Dml'/>"
        f"<a:graphic><a:graphicData><wps:wsp><wps:txbx>{_txbx('DML')}</wps:txbx>"
        "</wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>"
    )
    blocks = _blocks(_parse_with_run(tmp_path, run))
    assert ShapeText(name="Dml", paragraphs=["DML"]) in blocks


def test_vml_textbox_in_pict(tmp_path: Path):
    run = (
        f"<w:r {_NS}><w:pict><v:shape id='vml1'><v:textbox>{_txbx('VML')}"
        "</v:textbox></v:shape></w:pict></w:r>"
    )
    blocks = _blocks(_parse_with_run(tmp_path, run))
    assert ShapeText(name="vml1", paragraphs=["VML"]) in blocks


def test_nested_textbox_paragraphs_in_document_order(tmp_path: Path):
    inner = (
        "<w:p><w:r><w:t>外</w:t></w:r><w:r><w:pict><v:shape id='in'><v:textbox>"
        f"{_txbx('内')}</v:textbox></v:shape></w:pict></w:r></w:p>"
    )
    run = (
        f"<w:r {_NS}><w:pict><v:shape id='out'><v:textbox><w:txbxContent>{inner}"
        "</w:txbxContent></v:textbox></v:shape></w:pict></w:r>"
    )
    model = _parse_with_run(tmp_path, run)
    shapes = [b for b in _blocks(model) if isinstance(b, ShapeText)]
    assert [s.paragraphs for s in shapes] == [["外", "内"]]
    assert model.warnings == []


def test_textbox_in_table_cell_follows_cell_paragraph(tmp_path: Path):
    d = docx.Document()
    t = d.add_table(rows=1, cols=1)
    para = t.cell(0, 0).paragraphs[0]
    para.add_run("セル")
    para._p.append(parse_xml(_wps_run("箱")))
    f = tmp_path / "cell.docx"
    d.save(f)
    model = parse_docx(f)
    tables = [b for b in _blocks(model) if isinstance(b, Table)]
    assert tables[0].rows[0][0].text == "セル\n箱"
    assert not any(isinstance(b, ShapeText) for b in _blocks(model))
    assert model.warnings == []


def test_unanchored_textbox_warns_and_is_not_emitted(tmp_path: Path):
    d = docx.Document()
    d.add_paragraph("本文")
    # textbox placed as a direct paragraph child (not inside a run) cannot be anchored
    d.paragraphs[0]._p.append(
        parse_xml(
            f"<w:sdt {_NS}><w:sdtContent><w:r><w:pict><v:shape id='x'><v:textbox>"
            f"{_txbx('迷子')}</v:textbox></v:shape></w:pict></w:r></w:sdtContent></w:sdt>"
        )
    )
    # a textbox in a header-less, body-level wrapper that the walker never visits
    d.element.body.insert(
        0,
        parse_xml(
            f"<w:customXml {_NS} w:element='x'><w:p><w:r><w:pict><v:shape id='y'>"
            f"<v:textbox>{_txbx('孤立テキストボックス')}</v:textbox></v:shape></w:pict></w:r></w:p></w:customXml>"
        ),
    )
    f = tmp_path / "orphan.docx"
    d.save(f)
    model = parse_docx(f)
    msgs = [w.message for w in model.warnings]
    assert len(msgs) == 1
    assert "孤立テキストボックス" in msgs[0]
    assert model.warnings[0].location == "document"
    assert not any(
        isinstance(b, ShapeText) and "孤立テキストボックス" in b.paragraphs[0]
        for b in _blocks(model)
    )


def test_no_textbox_means_no_shape_blocks(tmp_path: Path):
    model = _parse_with_run(tmp_path, None)
    assert not any(isinstance(b, ShapeText) for b in _blocks(model))
    assert model.warnings == []
