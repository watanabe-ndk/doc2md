"""追補の保存(Preservation)テスト(shape-text-and-connector-extraction タスク6.2)。

曖昧でない関係(両端が解決できるコネクタ、両側にちょうど1つの図形があり交差方向が完全に
重なるブロック矢印)と、矢印・コネクタを持たない入力の出力が、追補の前後で変わらないことを表明する。
追補前のコードで成功し、追補後も成功し続ける。

「Figure抽出失敗」は追補2で Markdown から消えるため、Markdown の失敗行ではなく
``conversion_report.json`` の警告の件数だけを確認する。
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
from doc2md.orchestrator import convert_document
from doc2md.report import file_result_to_dict

_SETTINGS = settings(max_examples=15, deadline=None)

_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
_WORD = st.text(alphabet=st.sampled_from(list("ABCDEFGHXYZ")), min_size=1, max_size=5)


# --- helpers ---------------------------------------------------------------------


def _anchor(frm: tuple[int, int, int, int], to: tuple[int, int, int, int], inner: str) -> str:
    """frm / to = (col, colOff, row, rowOff)。"""
    return (
        "<xdr:twoCellAnchor>"
        f"<xdr:from><xdr:col>{frm[0]}</xdr:col><xdr:colOff>{frm[1]}</xdr:colOff>"
        f"<xdr:row>{frm[2]}</xdr:row><xdr:rowOff>{frm[3]}</xdr:rowOff></xdr:from>"
        f"<xdr:to><xdr:col>{to[0]}</xdr:col><xdr:colOff>{to[1]}</xdr:colOff>"
        f"<xdr:row>{to[2]}</xdr:row><xdr:rowOff>{to[3]}</xdr:rowOff></xdr:to>"
        f"{inner}<xdr:clientData/></xdr:twoCellAnchor>"
    )


def _text_body(text: str) -> str:
    return f'<xdr:txBody><a:bodyPr/><a:p><a:r><a:t>{text}</a:t></a:r></a:p></xdr:txBody>'


def _sp(i: int, name: str, prst: str, text: str | None = None) -> str:
    body = _text_body(text) if text is not None else ""
    return (
        f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{i}" name="{name}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        f'<xdr:spPr><a:prstGeom prst="{prst}"><a:avLst/></a:prstGeom></xdr:spPr>{body}</xdr:sp>'
    )


def _cxn(i: int, name: str, st_id: int | None, end_id: int | None) -> str:
    refs = ""
    if st_id is not None:
        refs += f'<a:stCxn id="{st_id}" idx="3"/>'
    if end_id is not None:
        refs += f'<a:endCxn id="{end_id}" idx="1"/>'
    return (
        f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{i}" name="{name}"/>'
        f"<xdr:cNvCxnSpPr>{refs}</xdr:cNvCxnSpPr></xdr:nvCxnSpPr>"
        '<xdr:spPr><a:prstGeom prst="straightConnector1"><a:avLst/></a:prstGeom></xdr:spPr></xdr:cxnSp>'
    )


def _build_xlsx(path: Path, anchors: list[str] | None, cell: str = "v1") -> Path:
    ct_extra = ""
    drawing_tag = ""
    if anchors is not None:
        ct_extra = (
            '<Override PartName="/xl/drawings/drawing1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/>'
        )
        drawing_tag = '<drawing r:id="rId1"/>'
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
    if anchors is not None:
        parts["xl/worksheets/_rels/sheet1.xml.rels"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{_R}/drawing" Target="../drawings/drawing1.xml"/>'
            "</Relationships>"
        )
        parts["xl/drawings/drawing1.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<xdr:wsDr xmlns:xdr="{_XDR}" xmlns:a="{_A}" xmlns:r="{_R}">{"".join(anchors)}</xdr:wsDr>'
        )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in parts.items():
            zf.writestr(name, data)
    return path


def _convert(src: Path, out_dir: Path) -> tuple[str, dict]:
    cfg = Config(output_dir=out_dir, overwrite=True)
    result = convert_document(src, None, cfg)
    assert result.status == "success", result.errors
    mds = list(out_dir.rglob("*.md"))
    assert len(mds) == 1
    md = _FRONT_MATTER.sub("", mds[0].read_text(encoding="utf-8"), count=1)
    return md, file_result_to_dict(result)


def _relation_lines(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.startswith("> [図形の関係")]


def _figure_warnings(rep: dict) -> list[str]:
    return [w["message"] for w in rep["warnings"] if w["message"].startswith("Figure抽出失敗")]


def _convert_xlsx(anchors: list[str] | None, tmp: Path) -> tuple[str, dict]:
    return _convert(_build_xlsx(tmp / "a.xlsx", anchors), tmp / "out")


# tests.xlsx と同じ位置関係(設計書の範囲の表より)
def _tests_xlsx_anchors() -> list[str]:
    return [
        _anchor((0, 561975, 11, 0), (1, 409575, 20, 19050), _sp(2, "正方形/長方形 1", "rect", "AA")),
        _anchor((2, 180975, 13, 142875), (3, 447675, 17, 114300), _sp(3, "矢印: 右 2", "rightArrow")),
        _anchor((4, 28575, 10, 123825), (4, 561975, 19, 142875), _sp(4, "正方形/長方形 3", "rect", "BB")),
    ]


# --- 3.10: tests.xlsx 相当 ----------------------------------------------------------


def test_tests_xlsx_like_relation_once_with_shape_text(tmp_path):
    """**Validates: Requirements 3.10**"""
    md, rep = _convert_xlsx(_tests_xlsx_anchors(), tmp_path)
    assert _relation_lines(md) == ["> [図形の関係: AA → BB]"]
    assert '<!-- shape: {"range": "A12:B21", "name": "正方形/長方形 1"} -->\nAA' in md
    assert '<!-- shape: {"range": "E11:E20", "name": "正方形/長方形 3"} -->\nBB' in md
    assert "不明" not in md
    # 図形3つ分の Figure 抽出失敗の警告(件数と文言)
    assert len(_figure_warnings(rep)) == 3
    assert rep["fidelity"]["diffs"] == []


# --- 3.10: 両端が解決できるコネクタ -------------------------------------------------


@_SETTINGS
@given(a=_WORD, b=_WORD)
def test_resolved_connector_relation_unchanged(a, b):
    """**Validates: Requirements 3.10**"""
    anchors = [
        _anchor((0, 0, 1, 0), (2, 0, 4, 0), _sp(2, "S", "rect", a)),
        _anchor((5, 0, 1, 0), (7, 0, 4, 0), _sp(4, "E", "rect", b)),
        _anchor((2, 0, 2, 0), (5, 0, 3, 0), _cxn(5, "コネクタ", 2, 4)),
    ]
    with tempfile.TemporaryDirectory() as t:
        md, rep = _convert_xlsx(anchors, Path(t))
    assert _relation_lines(md) == [f"> [図形の関係: {a} → {b}]"]
    assert rep["fidelity"]["diffs"] == []


def test_connector_without_endpoints_emits_nothing(tmp_path):
    """**Validates: Requirements 3.10, 3.11**"""
    anchors = [
        _anchor((0, 0, 1, 0), (2, 0, 4, 0), _sp(2, "S", "rect", "P")),
        _anchor((2, 0, 2, 0), (5, 0, 3, 0), _cxn(5, "装飾線", None, None)),
    ]
    md, rep = _convert_xlsx(anchors, tmp_path)
    assert _relation_lines(md) == []
    assert not any("図形の関係を特定できません" in w["message"] for w in rep["warnings"])


# --- 3.10: 交差方向が完全に重なるブロック矢印 ----------------------------------------

# 水平配置: 左図形(列0-2)、矢印(列3-4)、右図形(列5-7)。行は矢印を完全に覆う。
_H_LEFT = ((0, 0, 8, 0), (2, 0, 20, 0))
_H_ARROW = ((3, 0, 10, 0), (4, 0, 14, 0))
_H_RIGHT = ((5, 0, 8, 0), (7, 0, 20, 0))
# 垂直配置: 上図形(行0-4)、矢印(行6-9)、下図形(行11-15)。列は矢印を完全に覆う。
_V_TOP = ((2, 0, 0, 0), (8, 0, 4, 0))
_V_ARROW = ((4, 0, 6, 0), (6, 0, 9, 0))
_V_BOTTOM = ((2, 0, 11, 0), (8, 0, 15, 0))


def _arrow_xlsx(prst: str, horizontal: bool, tmp: Path) -> tuple[str, dict]:
    first, arrow, last = (
        (_H_LEFT, _H_ARROW, _H_RIGHT) if horizontal else (_V_TOP, _V_ARROW, _V_BOTTOM)
    )
    anchors = [
        _anchor(*first, _sp(2, "F", "rect", "FIRST")),
        _anchor(*arrow, _sp(3, "矢印", prst)),
        _anchor(*last, _sp(4, "L", "rect", "LAST")),
    ]
    return _convert_xlsx(anchors, tmp)


@pytest.mark.parametrize(
    "prst, horizontal, expected",
    [
        ("rightArrow", True, "> [図形の関係: FIRST → LAST]"),
        ("leftArrow", True, "> [図形の関係: LAST → FIRST]"),
        ("leftRightArrow", True, "> [図形の関係: FIRST ↔ LAST]"),
        ("downArrow", False, "> [図形の関係: FIRST → LAST]"),
        ("upArrow", False, "> [図形の関係: LAST → FIRST]"),
    ],
)
def test_fully_overlapping_block_arrow_relation_unchanged(tmp_path, prst, horizontal, expected):
    """**Validates: Requirements 3.10**"""
    md, rep = _arrow_xlsx(prst, horizontal, tmp_path)
    assert _relation_lines(md) == [expected]
    assert "FIRST\n" in md and "LAST\n" in md
    assert "不明" not in md
    assert len(_figure_warnings(rep)) == 3
    assert rep["fidelity"]["diffs"] == []


@_SETTINGS
@given(first=_WORD, last=_WORD)
def test_right_arrow_names_follow_shape_text(first, last):
    """**Validates: Requirements 3.10**"""
    anchors = [
        _anchor(*_H_LEFT, _sp(2, "F", "rect", first)),
        _anchor(*_H_ARROW, _sp(3, "矢印", "rightArrow")),
        _anchor(*_H_RIGHT, _sp(4, "L", "rect", last)),
    ]
    with tempfile.TemporaryDirectory() as t:
        md, _ = _convert_xlsx(anchors, Path(t))
    assert _relation_lines(md) == [f"> [図形の関係: {first} → {last}]"]


# --- 3.11: 矢印・コネクタを持たない描画、図形のない xlsx ----------------------------


def test_shapes_without_arrows_or_connectors_emit_no_relation(tmp_path):
    """**Validates: Requirements 3.11**"""
    anchors = [
        _anchor(*_H_LEFT, _sp(2, "F", "rect", "FIRST")),
        _anchor(*_H_RIGHT, _sp(4, "L", "rect", "LAST")),
        _anchor(*_V_TOP, _sp(5, "E", "rect")),
    ]
    md, rep = _convert_xlsx(anchors, tmp_path)
    assert _relation_lines(md) == []
    assert "FIRST\n" in md and "LAST\n" in md
    assert len(_figure_warnings(rep)) == 3
    assert not any("図形の関係を特定できません" in w["message"] for w in rep["warnings"])


def test_xlsx_without_drawing_unchanged(tmp_path):
    """**Validates: Requirements 3.11**"""
    md, rep = _convert_xlsx(None, tmp_path)
    assert [ln for ln in md.splitlines() if ln.strip()] == [
        '<!-- sheet: "売上" -->',
        "## 売上",
        "| v1 |",
        "| --- |",
    ]
    assert rep["warnings"] == []
    assert "図形の関係" not in md and "<!-- shape:" not in md


# --- 3.11: docx / PDF ---------------------------------------------------------------


def test_docx_without_textbox_unchanged(tmp_path):
    """**Validates: Requirements 3.11**"""
    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_heading("見出しH", level=1)
    d.add_paragraph("本文その1")
    d.add_paragraph("項目A", style="List Bullet")
    src = tmp_path / "a.docx"
    d.save(src)
    md, rep = _convert(src, tmp_path / "out")
    assert "# 見出しH" in md
    assert "本文その1" in md
    assert "項目A" in md
    assert "図形の関係" not in md and "<!-- shape:" not in md
    assert rep["warnings"] == []
    assert rep["fidelity"]["diffs"] == []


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


def test_pdf_conversion_unchanged(tmp_path):
    """**Validates: Requirements 3.11, 3.12**"""
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdf")
    content = b"BT /F1 24 Tf 72 780 Td (Title) Tj ET\nBT /F1 10 Tf 72 700 Td (body) Tj ET\n"
    src = tmp_path / "a.pdf"
    src.write_bytes(_pdf_bytes(content))
    md, rep = _convert(src, tmp_path / "o1")
    md2, rep2 = _convert(src, tmp_path / "o2")
    assert "Title" in md and "body" in md
    assert "図形の関係" not in md and "<!-- shape:" not in md
    assert md2 == md
    assert rep2 == rep


# --- 3.12: 決定性 ---------------------------------------------------------------------


def test_relation_conversion_is_byte_identical(tmp_path):
    """**Validates: Requirements 3.12**"""
    src = _build_xlsx(tmp_path / "d.xlsx", _tests_xlsx_anchors())
    md1, rep1 = _convert(src, tmp_path / "o1")
    md2, rep2 = _convert(src, tmp_path / "o2")
    assert md1 == md2
    assert json.dumps(rep1, sort_keys=True) == json.dumps(rep2, sort_keys=True)
    assert [w["message"] for w in rep1["warnings"]] == [w["message"] for w in rep2["warnings"]]


@_SETTINGS
@given(
    prst=st.sampled_from(["rightArrow", "leftArrow", "leftRightArrow"]),
    first=_WORD,
    last=_WORD,
)
def test_arrow_conversion_is_deterministic(prst, first, last):
    """**Validates: Requirements 3.12**"""
    anchors = [
        _anchor(*_H_LEFT, _sp(2, "F", "rect", first)),
        _anchor(*_H_ARROW, _sp(3, "矢印", prst)),
        _anchor(*_H_RIGHT, _sp(4, "L", "rect", last)),
    ]
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        src = _build_xlsx(tmp / "d.xlsx", anchors)
        md1, rep1 = _convert(src, tmp / "o1")
        md2, rep2 = _convert(src, tmp / "o2")
    assert md1 == md2
    assert [w["message"] for w in rep1["warnings"]] == [w["message"] for w in rep2["warnings"]]
