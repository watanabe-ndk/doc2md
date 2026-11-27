import io
from datetime import date, datetime, time

import pytest

openpyxl = pytest.importorskip("openpyxl")

from openpyxl.comments import Comment  # noqa: E402

from doc2md.model import Heading, ImageRef, ListItem, Paragraph, Table  # noqa: E402
from doc2md.parsers.xlsx_format import format_value  # noqa: E402
from doc2md.parsers.xlsx_parser import parse_xlsx  # noqa: E402
from doc2md.render.markdown_renderer import render  # noqa: E402


def _save(wb, tmp_path):
    p = tmp_path / "book.xlsx"
    wb.save(p)
    return p


def _tables(section):
    return [b for b in section.blocks if isinstance(b, Table)]


def _texts(table):
    return [[c.text for c in row] for row in table.rows]


# --- display formatting (4.6) ---------------------------------------------------
@pytest.mark.parametrize(
    "value,fmt,expected",
    [
        (1234.5, "#,##0.00", "1,234.50"),
        (0.256, "0.0%", "25.6%"),
        (2.5, "0", "3"),
        (-5, "0", "-5"),
        (7, "000", "007"),
        (1234567, "#,##0", "1,234,567"),
        (3, "General", "3"),
        (3.0, "General", "3"),
        (0.1, "General", "0.1"),
        (datetime(2024, 3, 5), "yyyy/mm/dd", "2024/03/05"),
        (datetime(2024, 3, 5, 9, 5), "h:mm", "9:05"),
        (datetime(2024, 3, 5), 'yyyy"年"m"月"d"日"', "2024年3月5日"),
        (time(13, 30), "h:mm AM/PM", "1:30 PM"),
        (date(2024, 3, 5), "ggge年m月d日", "令和6年3月5日"),
        ("abc", "@", "abc"),
        ("  keep  ", "General", "  keep  "),
        (12345, '#,##0"円"', "12,345円"),
        (1500, "0.00E+00", "1.50E+03"),
        (True, "General", "TRUE"),
    ],
)
def test_format_value(value, fmt, expected):
    assert format_value(value, fmt) == expected


# --- sheets (4.1-4.3) ---------------------------------------------------------------
def test_sheet_order_heading_and_hidden(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "B"
    wb.active["A1"] = "x"
    wb.create_sheet("A")["A1"] = "y"
    h = wb.create_sheet("H")
    h["A1"] = "z"
    h.sheet_state = "hidden"
    v = wb.create_sheet("V")
    v["A1"] = "w"
    v.sheet_state = "veryHidden"
    p = _save(wb, tmp_path)

    model = parse_xlsx(p)
    assert [s.position_label for s in model.sections] == ["B", "A"]
    assert model.sections[0].blocks[0] == Heading(level=2, text="B")
    assert [(e.category, e.excerpt) for e in model.exclusions] == [
        ("hidden_sheet", "H"),
        ("hidden_sheet", "V"),
    ]

    model = parse_xlsx(p, include_hidden_sheets=True)
    assert [s.position_label for s in model.sections] == ["B", "A", "H", "V"]
    assert not model.exclusions


# --- formulas (4.4, 4.5) -----------------------------------------------------------
def test_formula_without_cached_value_warns(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "k"
    ws["B1"] = "=1+1"  # openpyxl stores no cached result
    model = parse_xlsx(_save(wb, tmp_path))
    assert _texts(_tables(model.sections[0])[0]) == [["k"]]
    assert any("S!B1" == w.location for w in model.warnings)


# --- formats, empties, regions (4.6, 4.7, 4.11, 4.12) ---------------------------------
def test_display_format_regions_and_empty_sheet(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "n"
    ws["B1"] = 1234.5
    ws["B1"].number_format = "#,##0.00"
    ws["A2"] = datetime(2024, 3, 5)
    ws["A2"].number_format = "yyyy/mm/dd"
    ws["A5"] = "second"  # separated by empty rows 3-4
    ws["D1"] = "right"  # separated by empty column C
    wb.create_sheet("Empty")
    model = parse_xlsx(_save(wb, tmp_path))

    tables = _tables(model.sections[0])
    assert [_texts(t) for t in tables] == [
        [["n", "1,234.50"], ["2024/03/05", ""]],
        [["right"], [""]],
        [["second"]],
    ]
    cats = {e.category for e in model.exclusions}
    assert cats == {"empty_row", "empty_column"}

    empty = model.sections[1]
    assert empty.blocks == [Heading(level=2, text="Empty")]


# --- escaping via renderer (4.8, 4.9) ---------------------------------------------------
def test_pipe_and_newline_rendering(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "a|b"
    ws["B1"] = "l1\nl2"
    md = render(parse_xlsx(_save(wb, tmp_path)))
    assert "| a\\|b | l1<br>l2 |" in md


# --- comments (4.10) -----------------------------------------------------------------------
def test_comments_listed_at_section_end(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "v"
    ws["A1"].comment = Comment("memo text", "me")
    ws["C3"] = "w"
    ws["C3"].comment = Comment("second", "me")
    blocks = parse_xlsx(_save(wb, tmp_path)).sections[0].blocks
    tail = [b for b in blocks if isinstance(b, ListItem)]
    assert [b.runs[0].text for b in tail] == ["A1: memo text", "C3: second"]
    assert blocks[-2:] == tail


# --- merged cells (5.1, 5.9) ----------------------------------------------------------------
def test_merged_cell_value_once_and_html(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "title"
    ws.merge_cells("A1:B1")
    ws["A2"] = "x"
    ws["B2"] = "y"
    model = parse_xlsx(_save(wb, tmp_path))
    table = _tables(model.sections[0])[0]
    assert table.is_html_required
    assert (table.rows[0][0].text, table.rows[0][0].colspan) == ("title", 2)
    assert table.rows[0][1].is_merge_origin is False
    assert render(model).count("title") == 1


# --- grid sheet delegation (5.2, 5.5) ----------------------------------------------------------
def test_grid_sheet_delegated_and_recorded(tmp_path):
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "G"
    for c in range(1, 11):
        ws.column_dimensions[get_column_letter(c)].width = 2
    ws["A1"] = "Name"
    ws.merge_cells("A1:C1")
    ws["E1"] = "Taro"  # column D stays empty so the two items are not adjacent
    ws.merge_cells("E1:G1")
    model = parse_xlsx(_save(wb, tmp_path))
    paras = [b for b in model.sections[0].blocks if isinstance(b, Paragraph)]
    assert [p.runs[0].text for p in paras] == ["Name: Taro"]
    assert [g.sheet_name for g in model.grid_sheets] == ["G"]
    assert model.grid_sheets[0].is_grid and model.grid_sheets[0].width_threshold == 2.5

    model = parse_xlsx(_save(wb, tmp_path), grid_sheet_mode="off")
    assert _tables(model.sections[0])
    assert model.grid_sheets[0].override_applied


# --- figures (8.4) ---------------------------------------------------------------------------------
def test_embedded_image_collected_as_figure(tmp_path):
    from openpyxl.drawing.image import Image
    from PIL import Image as PILImage

    buf = io.BytesIO()
    PILImage.new("RGB", (4, 3), "red").save(buf, format="PNG")
    buf.seek(0)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = "t"
    ws.add_image(Image(buf), "C3")
    model = parse_xlsx(_save(wb, tmp_path))
    assert len(model.figures) == 1
    fig = model.figures[0]
    assert isinstance(fig, ImageRef) and fig.image_bytes and fig.source_ext == "png"
    assert fig.position.container == "S"
    assert fig in model.sections[0].blocks


# --- shapes: anchor range / text extraction (shape-text-and-connector-extraction 3.2) ------
from xml.etree import ElementTree as _ET  # noqa: E402

from hypothesis import given, settings  # noqa: E402
from hypothesis import strategies as _st  # noqa: E402

from doc2md.model import ShapeText  # noqa: E402
from doc2md.parsers.xlsx_parser import _anchor_range, _parse_drawing  # noqa: E402

_DR_NS = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)


def _drawing(inner: str):
    return _ET.fromstring(f"<xdr:wsDr {_DR_NS}>{inner}</xdr:wsDr>")


def _anchor_xml(body: str, frm=(0, 0, 0, 0), to=(1, 0, 1, 0)) -> str:
    def pos(tag, p):
        return (
            f"<xdr:{tag}><xdr:col>{p[0]}</xdr:col><xdr:colOff>{p[1]}</xdr:colOff>"
            f"<xdr:row>{p[2]}</xdr:row><xdr:rowOff>{p[3]}</xdr:rowOff></xdr:{tag}>"
        )

    return f"<xdr:twoCellAnchor>{pos('from', frm)}{pos('to', to)}{body}</xdr:twoCellAnchor>"


def _sp(sid: int, name: str, paras: list[str] | None = None, prst: str = "rect") -> str:
    tx = ""
    if paras is not None:
        tx = "<xdr:txBody><a:bodyPr/>" + "".join(paras) + "</xdr:txBody>"
    return (
        f'<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="{sid}" name="{name}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        f'<xdr:spPr><a:prstGeom prst="{prst}"/></xdr:spPr>{tx}</xdr:sp>'
    )


def _p(text: str) -> str:
    return f"<a:p><a:r><a:t>{text}</a:t></a:r></a:p>"


def test_anchor_range_sample_shapes():
    assert _anchor_range((0, 561975, 11, 0), (1, 409575, 20, 19050)) == "A12:B21"
    assert _anchor_range((2, 180975, 13, 142875), (3, 447675, 17, 114300)) == "C14:D18"
    assert _anchor_range((4, 28575, 10, 123825), (4, 561975, 19, 142875)) == "E11:E20"


def test_anchor_range_zero_offset_single_cell_reversed_and_non_two_cell():
    assert _anchor_range((1, 0, 2, 0), (3, 0, 5, 0)) == "B3:C5"
    assert _anchor_range((0, 0, 0, 0), (0, 10, 0, 10)) == "A1"
    assert _anchor_range((3, 5, 4, 5), (1, 5, 2, 5)) == "D5"
    assert _anchor_range((2, 0, 3, 0), None) == "C4"
    assert _anchor_range(None, None) is None


@settings(max_examples=100, deadline=None)
@given(
    _st.tuples(_st.integers(0, 300), _st.integers(0, 2_000_000), _st.integers(0, 3000), _st.integers(0, 2_000_000)),
    _st.tuples(_st.integers(0, 300), _st.integers(0, 2_000_000), _st.integers(0, 3000), _st.integers(0, 2_000_000)),
)
def test_anchor_range_is_valid_a1_with_start_before_end(frm, to):
    import re

    from openpyxl.utils.cell import coordinate_from_string, column_index_from_string

    rng = _anchor_range(frm, to)
    assert rng is not None
    assert re.fullmatch(r"[A-Z]+[0-9]+(:[A-Z]+[0-9]+)?", rng)
    parts = rng.split(":")
    cells = [coordinate_from_string(p) for p in parts]
    start = (column_index_from_string(cells[0][0]), cells[0][1])
    end = (column_index_from_string(cells[-1][0]), cells[-1][1])
    assert start[0] <= end[0] and start[1] <= end[1]
    assert start == (frm[0] + 1, frm[2] + 1)


def test_parse_drawing_paragraphs_br_fld_and_empty():
    body = _sp(
        2, "S", [
            "<a:p><a:r><a:t> x </a:t></a:r><a:br/><a:r><a:t>y</a:t></a:r></a:p>",
            "<a:p/>",
            '<a:p><a:fld id="{1}" type="x"><a:t>fld</a:t></a:fld></a:p>',
        ],
    )
    content = _parse_drawing(_drawing(_anchor_xml(body)))
    assert content.shapes[0].paragraphs == [" x \ny", "fld"]
    assert content.figures == [("S", "")]


def test_parse_drawing_group_nesting_order_and_skips_pic():
    grp = (
        '<xdr:grpSp><xdr:nvGrpSpPr><xdr:cNvPr id="9" name="G"/><xdr:cNvGrpSpPr/></xdr:nvGrpSpPr>'
        + _sp(10, "c1", [_p("one")])
        + '<xdr:grpSp><xdr:nvGrpSpPr><xdr:cNvPr id="11" name="G2"/><xdr:cNvGrpSpPr/></xdr:nvGrpSpPr>'
        + _sp(12, "c2", [_p("two")])
        + "</xdr:grpSp>"
        + _sp(13, "c3", [_p("three")])
        + "</xdr:grpSp>"
    )
    pic = '<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="20" name="P"/></xdr:nvPicPr></xdr:pic>'
    content = _parse_drawing(_drawing(_anchor_xml(grp) + _anchor_xml(pic)))
    assert [s.paragraphs[0] for s in content.shapes] == ["one", "two", "three"]
    assert len({s.group for s in content.shapes}) == 1
    assert len(content.figures) == 1  # pic anchor is not a figure


def test_parse_drawing_alternate_content_choice_only_no_figure():
    alt = (
        "<mc:AlternateContent><mc:Choice>" + _sp(2, "ch", [_p("CHOICE")]) + "</mc:Choice>"
        "<mc:Fallback>" + _sp(3, "fb", [_p("FALLBACK")]) + "</mc:Fallback></mc:AlternateContent>"
    )
    content = _parse_drawing(_drawing(_anchor_xml(alt)))
    assert [s.paragraphs for s in content.shapes] == [["CHOICE"]]
    assert content.figures == []


def test_sheet_emits_shape_text_with_range_after_figures(tmp_path):
    import zipfile

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "売上"
    ws["A1"] = "x"
    src = tmp_path / "base.xlsx"
    wb.save(src)

    drawing = (
        f'<xdr:wsDr {_DR_NS}>'
        + _anchor_xml(_sp(2, "R1", [_p("AA")]), (0, 561975, 11, 0), (1, 409575, 20, 19050))
        + _anchor_xml(_sp(3, "Arrow", None, "rightArrow"), (2, 0, 13, 0), (3, 1, 17, 1))
        + "</xdr:wsDr>"
    )
    out = tmp_path / "shapes.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.namelist():
            data = zin.read(item)
            if item == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</worksheet>", b'<drawing r:id="rIdD"/></worksheet>')
                if b"xmlns:r=" not in data:
                    data = data.replace(
                        b"<worksheet ",
                        b'<worksheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ',
                        1,
                    )
            zout.writestr(item, data)
        zout.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
            'Target="../drawings/drawing1.xml"/></Relationships>',
        )
        zout.writestr("xl/drawings/drawing1.xml", drawing)

    model = parse_xlsx(out)
    blocks = model.sections[0].blocks
    shapes = [b for b in blocks if isinstance(b, ShapeText)]
    assert len(shapes) == 1  # arrow has no text
    assert shapes[0].paragraphs == ["AA"] and shapes[0].range == "A12:B21"
    assert shapes[0].name == "R1"
    assert len([b for b in blocks if isinstance(b, ImageRef)]) == 2  # figure count unchanged
    idx_fig = max(i for i, b in enumerate(blocks) if isinstance(b, ImageRef))
    idx_shape = blocks.index(shapes[0])
    assert idx_fig < idx_shape


# --- relations (shape-text-and-connector-extraction 3.3) -------------------------------
from doc2md.model import ShapeRelation  # noqa: E402
from doc2md.parsers.xlsx_parser import _resolve_relations  # noqa: E402


def _cxn(cid: int, st: int | None, end: int | None) -> str:
    cp = ""
    if st is not None:
        cp += f'<a:stCxn id="{st}" idx="0"/>'
    if end is not None:
        cp += f'<a:endCxn id="{end}" idx="0"/>'
    return (
        f'<xdr:cxnSp><xdr:nvCxnSpPr><xdr:cNvPr id="{cid}" name="Conn"/>'
        f"<xdr:cNvCxnSpPr>{cp}</xdr:cNvCxnSpPr></xdr:nvCxnSpPr>"
        '<xdr:spPr><a:prstGeom prst="straightConnector1"/></xdr:spPr></xdr:cxnSp>'
    )


def _rels(inner: str):
    return _resolve_relations(_parse_drawing(_drawing(inner)).shapes)[0]


def _amb(inner: str):
    return _resolve_relations(_parse_drawing(_drawing(inner)).shapes)[1]


def _rel(src, dst, d="→"):
    return ShapeRelation(source=src, target=dst, direction=d)


def test_connector_both_ends_one_end_and_missing_id():
    base = _anchor_xml(_sp(2, "S", [_p("開始")])) + _anchor_xml(_sp(4, "E", [_p("終了")]))
    assert _rels(base + _anchor_xml(_cxn(5, 2, 4)))[2] == _rel("開始", "終了")
    assert _amb(base + _anchor_xml(_cxn(5, 2, 4))) == []
    for st, end in [(None, 4), (2, 99), (98, 99)]:
        inner = base + _anchor_xml(_cxn(5, st, end))
        assert _rels(inner)[2] is None
        assert [s.name for s in _amb(inner)] == ["Conn"]
    # no stCxn / endCxn at all: a decorative line, neither relation nor ambiguity
    plain = base + _anchor_xml(_cxn(5, None, None))
    assert _rels(plain)[2] is None and _amb(plain) == []


def test_connector_uses_shape_name_when_no_text():
    inner = _anchor_xml(_sp(2, "Box", None)) + _anchor_xml(_sp(4, "E", [_p("x"), _p("y")])) + _anchor_xml(_cxn(5, 2, 4))
    assert _rels(inner)[2] == _rel("Box", "x y")


def _layout(prst: str, left=True, right=True):
    # A at left/top, arrow in the middle, B at right/bottom
    if prst in ("rightArrow", "leftArrow", "leftRightArrow"):
        a = ((0, 0, 10, 0), (1, 0, 14, 0))
        arrow = ((2, 0, 11, 0), (3, 0, 13, 0))
        b = ((4, 0, 10, 0), (5, 0, 14, 0))
    else:
        a = ((10, 0, 0, 0), (14, 0, 1, 0))
        arrow = ((11, 0, 2, 0), (13, 0, 3, 0))
        b = ((10, 0, 4, 0), (14, 0, 5, 0))
    inner = ""
    if left:
        inner += _anchor_xml(_sp(2, "A", [_p("AA")]), *a)
    inner += _anchor_xml(_sp(3, "Arr", None, prst), *arrow)
    if right:
        inner += _anchor_xml(_sp(4, "B", [_p("BB")]), *b)
    return inner


@pytest.mark.parametrize(
    "prst,expected",
    [
        ("rightArrow", _rel("AA", "BB")),
        ("leftArrow", _rel("BB", "AA")),
        ("downArrow", _rel("AA", "BB")),
        ("upArrow", _rel("BB", "AA")),
        ("leftRightArrow", _rel("AA", "BB", "↔")),
    ],
)
def test_block_arrow_directions(prst, expected):
    rels = _rels(_layout(prst))
    assert rels[1] == expected
    assert rels[0] is None and rels[2] is None
    assert _amb(_layout(prst)) == []


def test_block_arrow_missing_side_is_ambiguous_not_unknown():
    for inner in (
        _layout("rightArrow", left=False),
        _layout("rightArrow", right=False),
        _layout("rightArrow", left=False, right=False),
    ):
        rels = _rels(inner)
        assert all(r is None for r in rels)
        assert [s.name for s in _amb(inner)] == ["Arr"]


def _sp_x(sid, name, paras, prst, xfrm_attrs: str) -> str:
    tx = "<xdr:txBody><a:bodyPr/>" + "".join(paras) + "</xdr:txBody>" if paras else ""
    return (
        f'<xdr:sp><xdr:nvSpPr><xdr:cNvPr id="{sid}" name="{name}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        f'<xdr:spPr><a:xfrm {xfrm_attrs}/><a:prstGeom prst="{prst}"/></xdr:spPr>{tx}</xdr:sp>'
    )


def _h_layout(prst="rightArrow", attrs="", a_rows=(10, 14), arrow_rows=(11, 13), b_rows=(10, 14), extra=""):
    return (
        _anchor_xml(_sp(2, "A", [_p("AA")]), (0, 0, a_rows[0], 0), (1, 0, a_rows[1], 0))
        + _anchor_xml(_sp_x(3, "Arr", None, prst, attrs), (2, 0, arrow_rows[0], 0), (3, 0, arrow_rows[1], 0))
        + _anchor_xml(_sp(4, "B", [_p("BB")]), (4, 0, b_rows[0], 0), (5, 0, b_rows[1], 0))
        + extra
    )


def test_overlap_exactly_half_accepted_below_half_rejected():
    # arrow rows 10..14 (len 4): candidates must overlap >= 2 rows
    ok = _h_layout(arrow_rows=(10, 14), a_rows=(12, 20), b_rows=(12, 20))
    assert _rels(ok)[1] == _rel("AA", "BB")
    short = _h_layout(arrow_rows=(10, 14), a_rows=(13, 20), b_rows=(12, 20))
    assert _rels(short)[1] is None and len(_amb(short)) == 1


def test_two_candidates_on_one_side_is_ambiguous_and_none_is_ambiguous():
    extra = _anchor_xml(_sp(9, "A2", [_p("A2")]), (0, 0, 11, 0), (1, 0, 13, 0))
    inner = _h_layout(extra=extra)
    assert _rels(inner)[1] is None and len(_amb(inner)) == 1
    assert len(_amb(_anchor_xml(_sp(3, "Arr", None, "rightArrow"), (2, 0, 1, 0), (3, 0, 3, 0)))) == 1


@pytest.mark.parametrize(
    "attrs,expected",
    [
        ("", _rel("AA", "BB")),
        ('rot="10800000"', _rel("BB", "AA")),
        ('flipH="1"', _rel("BB", "AA")),
        ('flipH="1" rot="10800000"', _rel("AA", "BB")),
        ('rot="2700000"', None),
        ('rot="1"', None),
    ],
)
def test_rotation_and_flip_horizontal(attrs, expected):
    rels = _rels(_h_layout(attrs=attrs))
    assert rels[1] == expected
    assert len(_amb(_h_layout(attrs=attrs))) == (0 if expected else 1)


def test_rotation_90_and_270_turn_right_arrow_vertical():
    # arrow box 2 cols x 4 rows becomes 4 cols x 2 rows around its centre (vertical use)
    def layout(attrs):
        return (
            _anchor_xml(_sp(2, "T", [_p("TOP")]), (8, 0, 0, 0), (12, 0, 2, 0))
            + _anchor_xml(_sp_x(3, "Arr", None, "rightArrow", attrs), (9, 0, 4, 0), (11, 0, 8, 0))
            + _anchor_xml(_sp(4, "U", [_p("BOTTOM")]), (8, 0, 10, 0), (12, 0, 12, 0))
        )

    assert _rels(layout('rot="5400000"'))[1] == _rel("TOP", "BOTTOM")
    assert _rels(layout('rot="16200000"'))[1] == _rel("BOTTOM", "TOP")


def test_left_right_arrow_flip_keeps_order_and_direction():
    rels = _rels(_h_layout("leftRightArrow", attrs='flipH="1"'))
    assert rels[1] == _rel("AA", "BB", "↔")


def test_duplicate_relations_output_once_but_warnings_are_not_deduped():
    arrow2 = _anchor_xml(_sp(7, "Arr2", None, "rightArrow"), (2, 0, 11, 0), (3, 0, 13, 0))
    rels = _rels(_h_layout(extra=arrow2))
    assert [r for r in rels if r is not None] == [_rel("AA", "BB")]
    amb = (
        _anchor_xml(_sp(7, "X1", None, "rightArrow"), (2, 0, 1, 0), (3, 0, 3, 0))
        + _anchor_xml(_sp(8, "X2", None, "rightArrow"), (2, 0, 1, 0), (3, 0, 3, 0))
    )
    assert len(_amb(amb)) == 2


def test_ambiguous_arrow_warning_text_location_and_no_relation_block(tmp_path):
    import zipfile

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "売上"
    ws["A1"] = "x"
    src = tmp_path / "base.xlsx"
    wb.save(src)
    drawing = (
        f"<xdr:wsDr {_DR_NS}>"
        + _anchor_xml(_sp(2, "R1", [_p("AA")]), (0, 0, 11, 0), (2, 0, 20, 0))
        + _anchor_xml(_sp(3, "矢印: 右 4", None, "rightArrow"), (2, 0, 19, 0), (4, 0, 24, 0))
        + "</xdr:wsDr>"
    )
    out = tmp_path / "amb.xlsx"
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(out, "w") as zout:
        for item in zin.namelist():
            data = zin.read(item)
            if item == "xl/worksheets/sheet1.xml":
                data = data.replace(b"</worksheet>", b'<drawing r:id="rIdD"/></worksheet>')
                if b"xmlns:r=" not in data:
                    data = data.replace(
                        b"<worksheet ",
                        b'<worksheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ',
                        1,
                    )
            zout.writestr(item, data)
        zout.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
            'Target="../drawings/drawing1.xml"/></Relationships>',
        )
        zout.writestr("xl/drawings/drawing1.xml", drawing)
    model = parse_xlsx(out)
    assert not any(isinstance(b, ShapeRelation) for b in model.sections[0].blocks)
    msgs = [(w.message, w.location) for w in model.warnings if "図形の関係" in w.message]
    assert msgs == [("図形の関係を特定できません: 矢印: 右 4 (C20:D24)", "売上")]


@settings(max_examples=60, deadline=None)
@given(
    _st.lists(
        _st.tuples(_st.integers(0, 12), _st.integers(1, 4), _st.integers(0, 12), _st.integers(1, 6)),
        min_size=0,
        max_size=5,
    ),
    _st.tuples(_st.integers(0, 12), _st.integers(1, 4), _st.integers(0, 12), _st.integers(1, 6)),
    _st.sampled_from(["rightArrow", "leftArrow", "downArrow", "upArrow", "leftRightArrow"]),
)
def test_relations_are_unique_strong_and_counted(boxes, arrow, prst):
    inner = ""
    for i, (c, w, r, h) in enumerate(boxes):
        inner += _anchor_xml(_sp(10 + i, f"B{i}", [_p(f"T{i}")]), (c, 0, r, 0), (c + w, 0, r + h, 0))
    c, w, r, h = arrow
    inner += _anchor_xml(_sp(99, "Arr", None, prst), (c, 0, r, 0), (c + w, 0, r + h, 0))
    rels, amb = _resolve_relations(_parse_drawing(_drawing(inner)).shapes)
    emitted = [x for x in rels if x is not None]
    assert len(emitted) + len(amb) == 1
    assert all(x.source and x.target and "不明" not in (x.source + x.target) for x in emitted)
    if emitted:
        horizontal = prst in ("rightArrow", "leftArrow", "leftRightArrow")
        names = {x.source for x in emitted} | {x.target for x in emitted}
        for nm in names:
            c0, w0, r0, h0 = boxes[int(nm[1:])]
            if horizontal:
                ov = min(r0 + h0, r + h) - max(r0, r)
                assert ov * 2 >= h
            else:
                ov = min(c0 + w0, c + w) - max(c0, c)
                assert ov * 2 >= w