"""保存(Preservation)のプロパティテスト(shape-text-and-connector-extraction タスク2)。

図形テキスト・コネクタ・ブロック矢印のいずれも持たない入力(isBugCondition が偽)の出力が、
修正前後で変わらないことを表明する。修正前のコードで成功し、修正後も成功し続ける。
"""

from __future__ import annotations

import json
import re
import tempfile
import zipfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from doc2md.config import Config
from doc2md.fidelity.checker import check
from doc2md.fidelity.independent_extractor import extract_independent_text
from doc2md.orchestrator import convert_document
from doc2md.report import file_result_to_dict

_SETTINGS = settings(max_examples=20, deadline=None)

_WORD = st.text(alphabet=st.sampled_from(list("abcdefghxyz")), min_size=1, max_size=6)

_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"

_FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)


# --- helpers ---------------------------------------------------------------------


def _anchor(col: int, row: int, inner: str) -> str:
    return (
        "<xdr:twoCellAnchor>"
        f"<xdr:from><xdr:col>{col}</xdr:col><xdr:colOff>0</xdr:colOff>"
        f"<xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>"
        f"<xdr:to><xdr:col>{col + 1}</xdr:col><xdr:colOff>100</xdr:colOff>"
        f"<xdr:row>{row + 2}</xdr:row><xdr:rowOff>100</xdr:rowOff></xdr:to>"
        f"{inner}<xdr:clientData/></xdr:twoCellAnchor>"
    )


def _cnv(i: int, name: str) -> str:
    return f'<xdr:cNvPr id="{i}" name="{name}"/>'


def _rect(i: int, with_empty_body: bool) -> str:
    body = (
        '<xdr:txBody><a:bodyPr/><a:p><a:endParaRPr lang="ja-JP"/></a:p></xdr:txBody>'
        if with_empty_body
        else ""
    )
    return (
        f"<xdr:sp macro=\"\" textlink=\"\"><xdr:nvSpPr>{_cnv(i, f'Rect {i}')}<xdr:cNvSpPr/></xdr:nvSpPr>"
        '<xdr:spPr><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr>'
        f"{body}</xdr:sp>"
    )


def _plain_connector(i: int) -> str:
    # stCxn / endCxn がなく、矢印でもないコネクタ
    return (
        f"<xdr:cxnSp macro=\"\"><xdr:nvCxnSpPr>{_cnv(i, f'Conn {i}')}<xdr:cNvCxnSpPr/></xdr:nvCxnSpPr>"
        '<xdr:spPr><a:prstGeom prst="line"><a:avLst/></a:prstGeom></xdr:spPr></xdr:cxnSp>'
    )


def _pic(i: int) -> str:
    return (
        f"<xdr:pic><xdr:nvPicPr>{_cnv(i, f'Pic {i}')}<xdr:cNvPicPr/></xdr:nvPicPr>"
        '<xdr:blipFill><a:blip/></xdr:blipFill><xdr:spPr/></xdr:pic>'
    )


def _frame(i: int) -> str:
    return (
        f"<xdr:graphicFrame macro=\"\"><xdr:nvGraphicFramePr>{_cnv(i, f'Chart {i}')}"
        "<xdr:cNvGraphicFramePr/></xdr:nvGraphicFramePr><xdr:xfrm/>"
        f'<a:graphic><a:graphicData uri="{_C}"/></a:graphic></xdr:graphicFrame>'
    )


_PLAIN_KINDS = ["rect_empty_body", "rect_no_body", "connector"]


def _plain_shape(kind: str, i: int) -> str:
    if kind == "rect_empty_body":
        return _rect(i, True)
    if kind == "rect_no_body":
        return _rect(i, False)
    return _plain_connector(i)


def _build_xlsx(path: Path, drawing_inners: list[str] | None, cell: str = "v1") -> Path:
    """最小の xlsx を zip から組み立てる。``drawing_inners`` が None なら描画なし。"""
    ct_extra = ""
    sheet_rels = ""
    drawing_tag = ""
    if drawing_inners is not None:
        ct_extra = (
            '<Override PartName="/xl/drawings/drawing1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
        )
        drawing_tag = '<drawing r:id="rId1"/>'
        sheet_rels = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_R}/drawing" Target="../drawings/drawing1.xml"/>'
            "</Relationships>"
        )
    parts = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            f"{ct_extra}</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_R}/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="{_R}">'
            '<sheets><sheet name="売上" sheetId="1" r:id="rId1"/></sheets></workbook>'
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_R}/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="{_R}">'
            f'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>{cell}</t></is></c></row></sheetData>'
            f"{drawing_tag}</worksheet>"
        ),
    }
    if drawing_inners is not None:
        anchors = "".join(_anchor(i % 6 * 2, i * 3, inner) for i, inner in enumerate(drawing_inners))
        parts["xl/worksheets/_rels/sheet1.xml.rels"] = sheet_rels
        parts["xl/drawings/drawing1.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<xdr:wsDr xmlns:xdr="{_XDR}" xmlns:a="{_A}" xmlns:r="{_R}">{anchors}</xdr:wsDr>'
        )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return path


def _convert(src: Path, out_dir: Path) -> tuple[str, dict]:
    """変換して (front matter を除いた Markdown, 変換レポートの辞書) を返す。"""
    cfg = Config(output_dir=out_dir, overwrite=True)
    result = convert_document(src, None, cfg)
    assert result.status == "success", result.errors
    mds = list(out_dir.rglob("*.md"))
    assert len(mds) == 1
    md = mds[0].read_text(encoding="utf-8")
    md = _FRONT_MATTER.sub("", md, count=1)
    return md, file_result_to_dict(result)


def _figure_lines(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.startswith("> [Figure抽出失敗")]


def _figure_warnings(rep: dict) -> list[str]:
    return [w["message"] for w in rep["warnings"] if w["message"].startswith("Figure抽出失敗")]


def _assert_no_shape_output(md: str) -> None:
    assert "<!-- shape:" not in md
    assert "図形の関係" not in md


# --- 3.1: 図形のない xlsx ------------------------------------------------------------


def test_xlsx_without_drawing_baseline(tmp_path):
    """**Validates: Requirements 3.1, 3.2**"""
    src = _build_xlsx(tmp_path / "a.xlsx", None, cell="hello")
    md, rep = _convert(src, tmp_path / "out")
    assert "hello" in md
    assert _figure_lines(md) == []
    _assert_no_shape_output(md)
    assert rep["figures_extracted"] == 0
    assert rep["warnings"] == []
    assert rep["fidelity"]["diffs"] == []


@_SETTINGS
@given(cell=_WORD)
def test_xlsx_without_drawing_property(cell):
    """**Validates: Requirements 3.1, 3.2**"""
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = _build_xlsx(tmp / "a.xlsx", None, cell=cell)
        md, rep = _convert(src, tmp / "out")
        assert cell in md
        assert _figure_lines(md) == []
        _assert_no_shape_output(md)
        assert rep["figures_extracted"] == 0
        assert rep["fidelity"]["diffs"] == []


# --- 3.3, 3.4: テキストなし・接続なし・矢印でない図形 ---------------------------------


@_SETTINGS
@given(kinds=st.lists(st.sampled_from(_PLAIN_KINDS), min_size=1, max_size=5))
def test_textless_unconnected_shapes_emit_nothing_but_figure_failures(kinds):
    """**Validates: Requirements 3.3, 3.4**"""
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        inners = [_plain_shape(k, i + 2) for i, k in enumerate(kinds)]
        src = _build_xlsx(tmp / "s.xlsx", inners)
        md, rep = _convert(src, tmp / "out")
        _assert_no_shape_output(md)
        assert _figure_lines(md) == []
        assert rep["figures_extracted"] == 0
        warns = _figure_warnings(rep)
        assert len(warns) == len(kinds)
        for n, w in enumerate(warns, 1):
            assert f"xlsx-s01-{n:03d}" in w
        assert rep["fidelity"]["diffs"] == []


def test_textless_rect_parse_model_figures(tmp_path):
    """**Validates: Requirements 3.3, 3.4**"""
    from doc2md.model import ImageRef
    from doc2md.parsers.xlsx_parser import parse_xlsx

    src = _build_xlsx(
        tmp_path / "s.xlsx", [_rect(2, True), _rect(3, False), _plain_connector(4)]
    )
    model = parse_xlsx(src)
    refs = [b for s in model.sections for b in s.blocks if isinstance(b, ImageRef)]
    assert [r.figure_id for r in refs] == ["xlsx-s01-001", "xlsx-s01-002", "xlsx-s01-003"]
    assert [r.figure_id for r in model.figures] == [r.figure_id for r in refs]
    assert all(r.image_bytes is None for r in refs)
    assert [r.alt_text for r in refs] == ["Rect 2", "Rect 3", "Conn 4"]


# --- 3.1: 画像・グラフだけの描画 ---------------------------------------------------


@_SETTINGS
@given(kinds=st.lists(st.sampled_from(["pic", "frame"]), min_size=1, max_size=4))
def test_pic_and_chart_only_drawing_emits_no_shape_output(kinds):
    """**Validates: Requirements 3.1**"""
    from doc2md.parsers.xlsx_parser import _shape_anchors

    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        inners = [(_pic(i + 2) if k == "pic" else _frame(i + 2)) for i, k in enumerate(kinds)]
        src = _build_xlsx(tmp / "p.xlsx", inners)
        # 図形(sp / grpSp / cxnSp)ではないので、図形としては収集されない
        assert _shape_anchors(src) == {}
        out_dir = tmp / "out"
        result = convert_document(src, None, Config(output_dir=out_dir, overwrite=True))
        if result.status == "success":
            md = _FRONT_MATTER.sub("", next(out_dir.rglob("*.md")).read_text(encoding="utf-8"), 1)
            _assert_no_shape_output(md)
            assert result.fidelity is not None and result.fidelity.diffs == []
        # 画像・グラフの描画の扱い(成功/失敗)自体は変えない。2回の変換で結果が一致する
        out2 = tmp / "out2"
        result2 = convert_document(src, None, Config(output_dir=out2, overwrite=True))
        assert result2.status == result.status
        assert file_result_to_dict(result2) == file_result_to_dict(result)


def test_openpyxl_chart_only_drawing_unchanged(tmp_path):
    """**Validates: Requirements 3.1**"""
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.chart import BarChart, Reference

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    for r in range(1, 4):
        ws.append([f"k{r}", r])
    ch = BarChart()
    ch.add_data(Reference(ws, min_col=2, min_row=1, max_row=3))
    ws.add_chart(ch, "D2")
    src = tmp_path / "c.xlsx"
    wb.save(src)
    md, rep = _convert(src, tmp_path / "out")
    _assert_no_shape_output(md)
    assert _figure_lines(md) == []
    warns = _figure_warnings(rep)
    assert len(warns) == 1
    assert "xlsx-s01-001" in warns[0]
    assert rep["fidelity"]["diffs"] == []


# --- 3.2: 通常の表・結合セル・コメント・非表示シート・数式 ----------------------------


def test_regular_xlsx_content_unchanged(tmp_path):
    """**Validates: Requirements 3.2**"""
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.comments import Comment

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Main"
    ws.append(["name", "qty", "total"])
    ws.append(["apple", 3, "=B2*2"])
    ws.append(["pear", 5, "=B3*2"])
    ws.merge_cells("E1:F1")
    ws["E1"] = "merged"
    ws["A2"].comment = Comment("note one", "me")
    hidden = wb.create_sheet("Secret")
    hidden["A1"] = "hiddentext"
    hidden.sheet_state = "hidden"
    src = tmp_path / "r.xlsx"
    wb.save(src)
    md, rep = _convert(src, tmp_path / "out")
    assert "| name | qty | total |" in md
    assert "| apple | 3 |" in md
    assert "merged" in md
    assert "A2: note one" in md
    assert "hiddentext" not in md
    _assert_no_shape_output(md)
    assert _figure_lines(md) == []
    assert any(x["category"] == "hidden_sheet" for x in rep["exclusions"])
    # (結合セルの Fidelity 差異は修正前から出ている既存の挙動なので、ここでは表明せず、同一性だけを見る)
    # 同じ入力の2回変換は、変換日時を除いて同一(3.8)
    md2, rep2 = _convert(src, tmp_path / "out2")
    assert md2 == md
    assert rep2 == rep


def test_grid_sheet_label_value_pairs_unchanged(tmp_path):
    """**Validates: Requirements 3.2**"""
    openpyxl = pytest.importorskip("openpyxl")
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Grid"
    for c in range(1, 41):
        ws.column_dimensions[get_column_letter(c)].width = 2
    ws["A1"] = "氏名"
    ws["E1"] = "山田"
    ws["A2"] = "住所"
    ws["E2"] = "東京"
    src = tmp_path / "g.xlsx"
    wb.save(src)
    md, rep = _convert(src, tmp_path / "out")
    assert "氏名: 山田" in md
    assert "住所: 東京" in md
    _assert_no_shape_output(md)
    assert rep["fidelity"]["diffs"] == []
    assert any(g["sheet_name"] == "Grid" and g["is_grid"] for g in rep["grid_sheets"])


# --- 3.5: テキストボックスのない docx ------------------------------------------------


@_SETTINGS
@given(
    heading=_WORD,
    paras=st.lists(_WORD, min_size=1, max_size=3),
    items=st.lists(_WORD, min_size=1, max_size=3),
    cells=st.lists(_WORD, min_size=2, max_size=2),
)
def test_docx_without_textbox_unchanged(heading, paras, items, cells):
    """**Validates: Requirements 3.5**"""
    docx = pytest.importorskip("docx")
    from doc2md.parsers.docx_parser import parse_docx
    from doc2md.render.markdown_renderer import RenderOptions, render

    d = docx.Document()
    d.add_heading(heading, level=1)
    for p in paras:
        d.add_paragraph(p)
    for it in items:
        d.add_paragraph(it, style="List Bullet")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = cells[0]
    t.cell(0, 1).text = cells[1]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "d.docx"
        d.save(p)
        md = render(parse_docx(p), RenderOptions(include_front_matter=False))
        independent = extract_independent_text(p, "docx")
        out_md, rep = _convert(p, Path(tmp) / "out")
    assert f"# {heading}" in md
    for w in paras:
        assert w in md
    for it in items:
        assert f"- {it}" in md
    assert f"| {cells[0]} | {cells[1]} |" in md
    _assert_no_shape_output(md)
    assert "テキストボックス" not in "".join(w["message"] for w in rep["warnings"])
    # 独立抽出: 見出し、段落、項目、表セルが、文書順に1回ずつ
    expected = "\n".join([heading, *paras, *items, cells[0], cells[1]])
    assert independent == expected
    assert rep["fidelity"]["diffs"] == []


# --- 3.6: PDF ---------------------------------------------------------------------


def _pdf_bytes(content: bytes) -> bytes:
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


@settings(max_examples=5, deadline=None)
@given(words=st.lists(_WORD, min_size=1, max_size=3))
def test_pdf_conversion_unchanged(words):
    """**Validates: Requirements 3.6, 3.8**"""
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdf")
    content = b"BT /F1 24 Tf 72 780 Td (Title) Tj ET\n"
    y = 700
    for w in words:
        content += f"BT /F1 10 Tf 72 {y} Td ({w}) Tj ET\n".encode()
        y -= 70
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = tmp / "a.pdf"
        src.write_bytes(_pdf_bytes(content))
        md, rep = _convert(src, tmp / "out")
        md2, rep2 = _convert(src, tmp / "out2")
    assert "Title" in md
    for w in words:
        assert w in md
    _assert_no_shape_output(md)
    assert md2 == md
    assert rep2 == rep


# --- 3.7: Fidelity は実際の欠落・追加を差異として報告する --------------------------------

_FTEXT = st.text(alphabet=st.sampled_from(list("abcdefgxyzあいうえお漢字 ")), min_size=2, max_size=30)


@_SETTINGS
@given(_FTEXT.filter(lambda s: len(s.replace(" ", "")) >= 2), st.data())
def test_fidelity_reports_nonspace_char_deletion(text, data):
    """**Validates: Requirements 3.7**"""
    idx = [i for i, ch in enumerate(text) if not ch.isspace()]
    i = data.draw(st.sampled_from(idx))
    damaged = text[:i] + text[i + 1 :]
    result = check(text, damaged)
    assert result.diffs
    assert any(d.kind == "missing" for d in result.diffs)


@_SETTINGS
@given(_FTEXT, st.sampled_from(list("qwjkあ漢")), st.data())
def test_fidelity_reports_nonspace_char_addition(text, ch, data):
    """**Validates: Requirements 3.7**"""
    i = data.draw(st.integers(0, len(text)))
    damaged = text[:i] + ch + text[i:]
    result = check(text, damaged)
    assert result.diffs
    assert any(d.kind == "extra" for d in result.diffs)


# --- 3.8: 決定性 ----------------------------------------------------------------------


@_SETTINGS
@given(kinds=st.lists(st.sampled_from(_PLAIN_KINDS), min_size=0, max_size=4), cell=_WORD)
def test_xlsx_conversion_is_deterministic(kinds, cell):
    """**Validates: Requirements 3.8**"""
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        inners = [_plain_shape(k, i + 2) for i, k in enumerate(kinds)] if kinds else None
        src = _build_xlsx(tmp / "d.xlsx", inners, cell=cell)
        md1, rep1 = _convert(src, tmp / "o1")
        md2, rep2 = _convert(src, tmp / "o2")
    assert md1 == md2
    assert json.dumps(rep1, sort_keys=True) == json.dumps(rep2, sort_keys=True)
