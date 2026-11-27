"""Bug condition exploration tests for shape-text-and-connector-extraction (task 1).

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6**

These tests assert the EXPECTED (fixed) behavior. They are expected to FAIL on the
unfixed code; the failures are the counterexamples that prove the bug exists.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

import pytest

openpyxl = pytest.importorskip("openpyxl")

from doc2md.config import Config  # noqa: E402
from doc2md.fidelity.checker import check_segments  # noqa: E402
from doc2md.fidelity.independent_extractor import (  # noqa: E402
    extract_docx_segments,
    extract_independent_segments,
)
from doc2md.orchestrator import build_restored_segments, convert_document  # noqa: E402
from doc2md.parsers.xlsx_parser import parse_xlsx  # noqa: E402
from doc2md.render.markdown_renderer import render  # noqa: E402

SHEET = "売上"

_XDR = (
    'xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
)


# ------------------------------------------------------------------ xlsx builders
def _pos(c, co, r, ro) -> str:
    return f"<xdr:col>{c}</xdr:col><xdr:colOff>{co}</xdr:colOff><xdr:row>{r}</xdr:row><xdr:rowOff>{ro}</xdr:rowOff>"


def _anchor(frm, to, body: str) -> str:
    return (
        f"<xdr:twoCellAnchor><xdr:from>{_pos(*frm)}</xdr:from><xdr:to>{_pos(*to)}</xdr:to>"
        f"{body}<xdr:clientData/></xdr:twoCellAnchor>"
    )


def _paras(paras: list[str]) -> str:
    ps = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras)
    return f"<xdr:txBody><a:bodyPr/><a:lstStyle/>{ps}</xdr:txBody>"


def _sp(sid: int, name: str, prst: str = "rect", paras: list[str] | None = None) -> str:
    tx = _paras(paras) if paras else ""
    return (
        f'<xdr:sp macro="" textlink=""><xdr:nvSpPr><xdr:cNvPr id="{sid}" name="{name}"/><xdr:cNvSpPr/></xdr:nvSpPr>'
        f'<xdr:spPr><a:prstGeom prst="{prst}"><a:avLst/></a:prstGeom></xdr:spPr>{tx}</xdr:sp>'
    )


def _cxn(sid: int, name: str, st: int | None, end: int | None) -> str:
    st_x = f'<a:stCxn id="{st}" idx="3"/>' if st is not None else ""
    end_x = f'<a:endCxn id="{end}" idx="1"/>' if end is not None else ""
    return (
        f'<xdr:cxnSp macro=""><xdr:nvCxnSpPr><xdr:cNvPr id="{sid}" name="{name}"/>'
        f"<xdr:cNvCxnSpPr>{st_x}{end_x}</xdr:cNvCxnSpPr></xdr:nvCxnSpPr>"
        f'<xdr:spPr><a:prstGeom prst="straightConnector1"><a:avLst/></a:prstGeom></xdr:spPr></xdr:cxnSp>'
    )


def _grp(children: str) -> str:
    return (
        '<xdr:grpSp><xdr:nvGrpSpPr><xdr:cNvPr id="10" name="グループ 1"/><xdr:cNvGrpSpPr/></xdr:nvGrpSpPr>'
        f"<xdr:grpSpPr/>{children}</xdr:grpSp>"
    )


def _sample_anchors() -> str:
    """Same structure as tests.xlsx sheet 売上: AA, rightArrow, BB."""
    return (
        _anchor((0, 561975, 11, 0), (1, 409575, 20, 19050), _sp(2, "正方形/長方形 1", paras=["AA"]))
        + _anchor((2, 180975, 13, 142875), (3, 447675, 17, 114300), _sp(3, "矢印: 右 2", "rightArrow"))
        + _anchor((4, 28575, 10, 123825), (4, 561975, 19, 142875), _sp(4, "正方形/長方形 3", paras=["BB"]))
    )


def _make_xlsx(path: Path, anchors: str) -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws["A1"] = "見出し"
    buf = io.BytesIO()
    wb.save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    drawing = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><xdr:wsDr {_XDR}>{anchors}</xdr:wsDr>'
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                text = data.decode("utf-8")
                if "xmlns:r=" not in text.split(">", 2)[1] and "xmlns:r=" not in text[:600]:
                    text = text.replace(
                        "<worksheet ",
                        '<worksheet xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" ',
                        1,
                    )
                text = text.replace("</worksheet>", '<drawing r:id="rIdD1"/></worksheet>')
                data = text.encode("utf-8")
            elif item.filename == "[Content_Types].xml":
                text = data.decode("utf-8").replace(
                    "</Types>",
                    '<Override PartName="/xl/drawings/drawing1.xml" '
                    'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>',
                )
                data = text.encode("utf-8")
            out.writestr(item, data)
        out.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rIdD1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
            'Target="/xl/drawings/drawing1.xml"/></Relationships>',
        )
        out.writestr("xl/drawings/drawing1.xml", drawing)
    return path


def _convert(path: Path, out: Path):
    result = convert_document(path, path.parent, Config(output_dir=out, overwrite=True))
    mds = list(out.rglob("*.md"))
    md = mds[0].read_text(encoding="utf-8") if mds else ""
    return result, md


def _xlsx_md(tmp_path: Path, anchors: str) -> str:
    p = _make_xlsx(tmp_path / "shapes.xlsx", anchors)
    result, md = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    return md


# ------------------------------------------------------------------ xlsx tests
def test_xlsx_shape_text_emitted_with_position(tmp_path):
    md = _xlsx_md(tmp_path, _sample_anchors())
    lines = md.splitlines()
    assert "AA" in lines and "BB" in lines, md
    assert re.search(r"<!-- shape: .*A12:B21.* -->\nAA\n", md), md
    assert re.search(r"<!-- shape: .*E11:E20.* -->\nBB\n", md), md


def test_xlsx_block_arrow_relation(tmp_path):
    md = _xlsx_md(tmp_path, _sample_anchors())
    assert "> [図形の関係: AA → BB]" in md.splitlines(), md


def test_xlsx_connector_relation_and_unknown_side(tmp_path):
    anchors = (
        _anchor((0, 0, 0, 0), (1, 0, 3, 0), _sp(2, "開始図形", paras=["開始"]))
        + _anchor((4, 0, 0, 0), (5, 0, 3, 0), _sp(3, "終了図形", paras=["終了"]))
        + _anchor((1, 0, 1, 0), (4, 0, 2, 0), _cxn(5, "コネクタ 4", 2, 3))
        + _anchor((1, 0, 5, 0), (4, 0, 6, 0), _cxn(6, "コネクタ 5", None, 3))
    )
    md = _xlsx_md(tmp_path, anchors)
    lines = md.splitlines()
    assert "> [図形の関係: 開始 → 終了]" in lines, md
    # addendum: a connector with an unresolved end is ambiguous (no "不明" line)
    assert not any("不明" in ln for ln in lines), md


def test_xlsx_group_children_and_multi_paragraph(tmp_path):
    group = _grp(
        _sp(11, "子1", paras=["子テキスト1"]) + _grp(_sp(12, "孫", paras=["孫テキスト"])).replace('id="10"', 'id="13"')
    )
    anchors = _anchor((0, 0, 0, 0), (2, 0, 3, 0), group) + _anchor(
        (0, 0, 5, 0), (2, 0, 8, 0), _sp(20, "複数", paras=["段落1", "段落2"])
    )
    md = _xlsx_md(tmp_path, anchors)
    lines = md.splitlines()
    assert "子テキスト1" in lines and "孫テキスト" in lines, md
    assert lines.index("子テキスト1") < lines.index("孫テキスト")
    i = lines.index("段落1")
    assert lines[i + 1] == "段落2", md


def test_xlsx_fidelity_expected_includes_shape_text_and_detects_loss(tmp_path):
    p = _make_xlsx(tmp_path / "shapes.xlsx", _sample_anchors())
    expected = dict(extract_independent_segments(p, "xlsx"))[SHEET]
    assert "AA" in expected and "BB" in expected, expected
    assert "→" not in expected and "↔" not in expected

    model = parse_xlsx(p)
    md = render(model)
    # Drop the shape text lines from the output: Fidelity must report them as missing.
    stripped = "\n".join(ln for ln in md.splitlines() if ln not in ("AA", "BB"))
    segs = [(loc, t) for loc, t in extract_independent_segments(p, "xlsx")]
    result = check_segments(segs, build_restored_segments(model, stripped))
    assert any(d.kind == "missing" for d in result.diffs), result.diffs
    # With the shape text present, there is no difference.
    ok = check_segments(segs, build_restored_segments(model, md))
    assert ok.diffs == [], ok.diffs


def test_xlsx_figure_failure_warning_kept_alongside_shape_text(tmp_path):
    p = _make_xlsx(tmp_path / "shapes.xlsx", _sample_anchors())
    result, md = _convert(p, tmp_path / "out")
    assert "Figure抽出失敗" not in md, md
    failures = [w.message for w in result.warnings if w.message.startswith("Figure抽出失敗")]
    assert len(failures) == 3, failures
    assert all(re.match(r"Figure抽出失敗 \(.*xlsx-s01-00\d", m) for m in failures), failures
    # shape text is emitted in addition to (not instead of) the warnings
    assert "AA" in md.splitlines() and "BB" in md.splitlines(), md


# ------------------------------------------------------------------ docx builders
_DOCX_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
    'xmlns:v="urn:schemas-microsoft-com:vml"'
)


def _txbx(paras: list[str]) -> str:
    return "<w:txbxContent>" + "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in paras) + "</w:txbxContent>"


def _wps_drawing(paras: list[str], pid: int, name: str) -> str:
    return (
        f'<w:drawing><wp:anchor><wp:docPr id="{pid}" name="{name}"/><a:graphic>'
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        f"<wps:wsp><wps:txbx>{_txbx(paras)}</wps:txbx></wps:wsp></a:graphicData></a:graphic></wp:anchor></w:drawing>"
    )


def _vml_pict(paras: list[str], sid: str) -> str:
    return f'<w:pict><v:shape id="{sid}"><v:textbox>{_txbx(paras)}</v:textbox></v:shape></w:pict>'


def _anchor_para(text: str, run_inner: str) -> str:
    return f"<w:p><w:r><w:t>{text}</w:t></w:r><w:r>{run_inner}</w:r></w:p>"


def _make_docx(path: Path, body: str) -> Path:
    doc = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_DOCX_NS}><w:body>{body}</w:body></w:document>'
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc)
    return path


def _nonblank(md: str) -> list[str]:
    return [ln for ln in md.splitlines() if ln.strip()]


# ------------------------------------------------------------------ docx tests
def test_docx_textboxes_emitted_right_after_anchor_paragraph(tmp_path):
    wps_choice = (
        "<mc:AlternateContent><mc:Choice Requires=\"wps\">"
        + _wps_drawing(["WPS本文1", "WPS本文2"], 1, "TB1")
        + "</mc:Choice><mc:Fallback>"
        + _vml_pict(["WPS本文1", "WPS本文2"], "fb1")
        + "</mc:Fallback></mc:AlternateContent>"
    )
    body = (
        _anchor_para("ANCHOR_WPS", wps_choice)
        + _anchor_para("ANCHOR_DML", _wps_drawing(["DML本文"], 2, "TB2"))
        + _anchor_para("ANCHOR_VML", _vml_pict(["VML本文"], "vml3"))
        + "<w:p><w:r><w:t>END</w:t></w:r></w:p>"
    )
    p = _make_docx(tmp_path / "tb.docx", body)
    result, md = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    lines = _nonblank(md)
    for anchor, texts in [
        ("ANCHOR_WPS", ["WPS本文1", "WPS本文2"]),
        ("ANCHOR_DML", ["DML本文"]),
        ("ANCHOR_VML", ["VML本文"]),
    ]:
        assert anchor in lines, md
        i = lines.index(anchor)
        # an optional shape comment may sit between the anchor and the text
        rest = [ln for ln in lines[i + 1 :] if not ln.startswith("<!--")]
        assert rest[: len(texts)] == texts, (anchor, md)
    assert md.count("WPS本文1") == 1, md  # mc:Fallback copy must not duplicate


def test_docx_independent_extraction_counts_textbox_once(tmp_path):
    wps_choice = (
        "<mc:AlternateContent><mc:Choice Requires=\"wps\">"
        + _wps_drawing(["UNIQTEXT"], 1, "TB1")
        + "</mc:Choice><mc:Fallback>"
        + _vml_pict(["UNIQTEXT"], "fb1")
        + "</mc:Fallback></mc:AlternateContent>"
    )
    p = _make_docx(tmp_path / "tb.docx", _anchor_para("ANCHOR", wps_choice))
    text = "\n".join(t for _, t in extract_docx_segments(p))
    assert text.count("UNIQTEXT") == 1, text


def test_docx_unanchored_textbox_warns_once_and_fidelity_reports_loss(tmp_path):
    # The paragraph sits under an element the body walk never visits.
    lost = "<w:customXml w:element=\"x\">" + _anchor_para("LOSTANCHOR", _wps_drawing(["LOSTBOX"], 9, "TB9")) + "</w:customXml>"
    body = "<w:p><w:r><w:t>OK</w:t></w:r></w:p>" + lost
    p = _make_docx(tmp_path / "lost.docx", body)
    result, md = _convert(p, tmp_path / "out")
    assert result.status == "success", result.errors
    assert "LOSTBOX" not in md
    tb_warnings = [w for w in result.warnings if "テキストボックス" in w.message]
    assert len(tb_warnings) == 1, [w.message for w in result.warnings]
    assert result.fidelity is not None
    assert any(d.kind == "missing" and "LOSTBOX" in d.expected_excerpt for d in result.fidelity.diffs), (
        result.fidelity.diffs
    )
