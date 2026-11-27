import zipfile

from doc2md.fidelity.independent_extractor import (
    extract_independent_segments,
    extract_independent_text,
)

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def test_docx_paragraphs_and_runs_preserved(tmp_path):
    p = tmp_path / "a.docx"
    xml = (
        f'<w:document xmlns:w="{W}"><w:body>'
        '<w:p><w:r><w:t xml:space="preserve"> 前 </w:t></w:r><w:r><w:t>後</w:t></w:r></w:p>'
        "<w:p><w:r><w:t>ＡＢ|\\</w:t></w:r></w:p>"
        "</w:body></w:document>"
    )
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("word/document.xml", xml)
    assert extract_independent_segments(p, "docx") == [("document", " 前 後\nＡＢ|\\")]


def test_xlsx_shared_inline_and_numbers(tmp_path):
    p = tmp_path / "a.xlsx"
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
            '<sheet name="シート1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{S}"><si><t> a </t></si><si><r><t>b</t></r><r><t>c</t></r></si></sst>',
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{S}"><sheetData><row>'
            '<c t="s"><v>0</v></c><c t="s"><v>1</v></c><c><v>12.5</v></c>'
            '<c t="inlineStr"><is><t>inl</t></is></c><c/>'
            "</row></sheetData></worksheet>",
        )
    assert extract_independent_segments(p, "xlsx") == [("シート1", " a \nbc\n12.5\ninl")]
    assert extract_independent_text(p, "xlsx") == " a \nbc\n12.5\ninl"


def test_xlsx_numeric_and_date_cells_use_display_format(tmp_path):
    import datetime

    import openpyxl

    p = tmp_path / "n.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = 1234.5
    ws["A1"].number_format = "#,##0.00"
    ws["A2"] = datetime.date(2024, 1, 5)
    ws["A2"].number_format = "yyyy/mm/dd"
    ws["A3"] = 0.256
    ws["A3"].number_format = "0.0%"
    ws["A4"] = 7
    ws["A5"] = True
    wb.save(p)
    assert extract_independent_segments(p, "xlsx") == [
        ("S", "1,234.50\n2024/01/05\n25.6%\n7\nTRUE")
    ]


def test_xlsx_strict_conversion_with_numeric_cells_has_no_fidelity_diffs(tmp_path):
    import datetime
    import json

    import openpyxl

    from doc2md.cli.main import main

    src = tmp_path / "t.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"], ws["B1"] = "name", "v"
    ws["A2"], ws["B2"] = "a", 1234.5
    ws["B2"].number_format = "#,##0.00"
    ws["A3"], ws["B3"] = "b", datetime.date(2024, 1, 5)
    ws["B3"].number_format = "yyyy/mm/dd"
    wb.save(src)
    out = tmp_path / "out"
    code = main(["convert", str(src), "--strict", "--output-dir", str(out)])
    assert code == 0
    report = json.loads((out / "conversion_report.json").read_text(encoding="utf-8"))
    assert report["files"][0]["status"] != "failed"


# ---- shape text / textbox extraction ----
XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _xlsx_with_drawing(path, drawing_body: str):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(
            "xl/workbook.xml",
            f'<workbook xmlns="{S}" xmlns:r="{R}"><sheets>'
            '<sheet name="S1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{S}"><sheetData><row><c t="inlineStr"><is><t>cell</t></is></c></row></sheetData></worksheet>',
        )
        zf.writestr(
            "xl/worksheets/_rels/sheet1.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing" '
            'Target="../drawings/drawing1.xml"/></Relationships>',
        )
        zf.writestr(
            "xl/drawings/drawing1.xml",
            f'<xdr:wsDr xmlns:xdr="{XDR}" xmlns:a="{A}" xmlns:mc="{MC}">{drawing_body}</xdr:wsDr>',
        )


def _sp(paras):
    ps = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paras)
    return f"<xdr:sp><xdr:txBody>{ps}</xdr:txBody></xdr:sp>"


def test_xlsx_shape_texts_multi_paragraph_group_br_and_fallback(tmp_path):
    p = tmp_path / "s.xlsx"
    body = (
        "<xdr:twoCellAnchor>"
        + _sp(["AA", "", "A2"])
        + "<xdr:grpSp>" + _sp(["G1"]) + "</xdr:grpSp>"
        + f"<mc:AlternateContent><mc:Choice>{_sp(['C'])}</mc:Choice><mc:Fallback>{_sp(['FB'])}</mc:Fallback></mc:AlternateContent>"
        + "<xdr:sp><xdr:txBody><a:p><a:r><a:t>x</a:t></a:r><a:br/><a:fld><a:t>y</a:t></a:fld></a:p></xdr:txBody></xdr:sp>"
        + "</xdr:twoCellAnchor>"
    )
    _xlsx_with_drawing(p, body)
    assert extract_independent_segments(p, "xlsx") == [("S1", "cell\nAA\nA2\nG1\nC\nx\ny")]


def test_docx_textbox_counted_once_and_fallback_skipped(tmp_path):
    p = tmp_path / "t.docx"
    ns = (
        f'xmlns:w="{W}" xmlns:mc="{MC}" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
        'xmlns:v="urn:schemas-microsoft-com:vml"'
    )
    tb = "<w:txbxContent><w:p><w:r><w:t>BOX</w:t></w:r></w:p></w:txbxContent>"
    xml = (
        f"<w:document {ns}><w:body><w:p><w:r><w:t>head</w:t></w:r><w:r>"
        f"<mc:AlternateContent><mc:Choice><w:drawing><wps:txbx>{tb}</wps:txbx></w:drawing></mc:Choice>"
        f"<mc:Fallback><w:pict><v:textbox>{tb}</v:textbox></w:pict></mc:Fallback></mc:AlternateContent>"
        "</w:r><w:r><w:t>tail</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(p, "w") as zf:
        zf.writestr("word/document.xml", xml)
    assert extract_independent_segments(p, "docx") == [("document", "headtail\nBOX")]
