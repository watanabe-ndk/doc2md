"""保存(Preservation)のプロパティテスト(doc2md-conversion-quality-fixes タスク2)。

修正前のコードで成功し、修正後も成功し続けるべき「不具合条件に当たらない入力」の挙動を表明する。
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from doc2md.fidelity.checker import check
from doc2md.model import (
    Cell,
    Heading,
    ImageRef,
    FigurePosition,
    Paragraph,
    Section,
    Table,
    TextRun,
)
from doc2md.render.markdown_renderer import RenderOptions, render

_SETTINGS = settings(max_examples=25, deadline=None)
_NO_FM = RenderOptions(include_front_matter=False)

_WORD = st.text(alphabet=st.sampled_from(list("abcdefghxyz")), min_size=1, max_size=6)


# --- 3.2: span のない docx 表はパイプ表のまま --------------------------------------


@_SETTINGS
@given(
    rows=st.integers(1, 4),
    cols=st.integers(1, 4),
    data=st.data(),
)
def test_spanless_docx_table_stays_pipe_table(rows, cols, data):
    """**Validates: Requirements 3.2**"""
    docx = pytest.importorskip("docx")
    from doc2md.parsers.docx_parser import parse_docx

    texts = [[data.draw(_WORD) for _ in range(cols)] for _ in range(rows)]
    d = docx.Document()
    t = d.add_table(rows=rows, cols=cols)
    for r in range(rows):
        for c in range(cols):
            t.cell(r, c).text = texts[r][c]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "t.docx"
        d.save(p)
        model = parse_docx(p)
    tables = [b for s in model.sections for b in s.blocks if isinstance(b, Table)]
    assert len(tables) == 1
    assert tables[0].is_html_required is False
    assert all(c.colspan == 1 and c.rowspan == 1 for r in tables[0].rows for c in r)
    md = render(model, _NO_FM)
    assert "<table>" not in md
    assert "| " + " | ".join(texts[0]) + " |" in md
    assert "| " + " | ".join("---" for _ in range(cols)) + " |" in md


@_SETTINGS
@given(rows=st.integers(1, 4), cols=st.integers(1, 4), data=st.data())
def test_spanless_table_model_renders_as_pipe_table(rows, cols, data):
    """**Validates: Requirements 3.2**"""
    texts = [[data.draw(_WORD) for _ in range(cols)] for _ in range(rows)]
    table = Table(rows=[[Cell(text=x) for x in row] for row in texts])
    from doc2md.model import DocumentMetadata, DocumentModel
    from datetime import datetime

    meta = DocumentMetadata("a.docx", "docx", datetime(2024, 1, 1), "0")
    model = DocumentModel(
        source_path=Path("a.docx"),
        source_format="docx",
        metadata=meta,
        sections=[Section("body", [table])],
    )
    md = render(model, _NO_FM)
    assert "<table>" not in md
    assert md.count("| " + " | ".join("---" for _ in range(cols)) + " |") == 1
    for row in texts:
        assert "| " + " | ".join(row) + " |" in md


# --- 3.3: キャプション接頭辞に一致しない段落は apply_figure_context で変化しない --------


def _para(text: str) -> Paragraph:
    return Paragraph(runs=[TextRun(text=text)])


def _img(n: int) -> ImageRef:
    return ImageRef(
        figure_id=f"f{n}",
        alt_text="",
        relative_path="",
        caption=None,
        context_before=None,
        context_after=None,
        position=FigurePosition("body", n),
    )


_PLAIN = st.text(alphabet=st.sampled_from(list("abcあいう漢字 ")), min_size=1, max_size=8)
# 図の直後以外に置かれる、キャプション接頭辞で始まる段落
_CAPLIKE = _PLAIN.map(lambda s: "図" + s)


@_SETTINGS
@given(st.lists(st.sampled_from(["img", "plain", "caplike", "heading"]), max_size=10), st.data())
def test_non_caption_blocks_unchanged_by_apply_figure_context(kinds, data):
    """**Validates: Requirements 3.3**"""
    from doc2md.figures.context import apply_figure_context

    blocks = []
    prev = None
    n = 0
    for k in kinds:
        if k == "img":
            n += 1
            b = _img(n)
        elif k == "plain":
            b = _para(data.draw(_PLAIN))
        elif k == "heading":
            b = Heading(level=1, text=data.draw(_PLAIN))
        else:
            if prev == "img":  # 図の直後はキャプションとして採用される(不具合条件)
                k = "plain"
                b = _para(data.draw(_PLAIN))
            else:
                b = _para(data.draw(_CAPLIKE))
        blocks.append(b)
        prev = "img" if k == "img" else k
    non_images = [b for b in blocks if not isinstance(b, ImageRef)]
    before = [(type(b), b) for b in non_images]
    section = Section("s", list(blocks))
    apply_figure_context(section)
    assert len(section.blocks) == len(blocks)
    assert [b for b in section.blocks if not isinstance(b, ImageRef)] == [b for _, b in before]
    assert all(b.caption is None for b in section.blocks if isinstance(b, ImageRef))


# --- 3.9, 3.10: 結合範囲のない方眼紙の行は従来の連結結果と一致する ---------------------


def _legacy_row_items(sheet, to_text):
    """修正前の ``_row_items``(結合範囲なしの入力での参照実装)。"""
    rows = []
    for row in sheet.iter_rows():
        items, current, next_col = [], [], None
        for cell in row:
            if cell.value is None:
                continue
            text = to_text(cell.value)
            if text == "":
                continue
            if current and next_col == cell.column:
                current.append(text)
            else:
                if current:
                    items.append("".join(current))
                current = [text]
            next_col = cell.column + 1
        if current:
            items.append("".join(current))
        if items:
            rows.append((row[0].row, items))
    return rows


_CELL_TXT = st.text(alphabet=st.sampled_from(list(" 　abcあいう漢字1")), min_size=1, max_size=4)


@_SETTINGS
@given(
    st.lists(
        st.dictionaries(st.integers(1, 12), _CELL_TXT, max_size=8),
        min_size=1,
        max_size=5,
    )
)
def test_unmerged_grid_rows_match_legacy_concatenation(rows):
    """**Validates: Requirements 3.9, 3.10**"""
    openpyxl = pytest.importorskip("openpyxl")
    from doc2md.parsers.grid_sheet import _default_text, _row_items, merge_label_value_pairs

    ws = openpyxl.Workbook().active
    for r, cells in enumerate(rows, 1):
        for c, text in cells.items():
            ws.cell(row=r, column=c, value=text)
    expected = _legacy_row_items(ws, _default_text)
    assert _row_items(ws, _default_text) == expected
    pairs = merge_label_value_pairs(ws)
    flat = [
        (row_no, items[i], items[i + 1] if i + 1 < len(items) else None)
        for row_no, items in expected
        for i in range(0, len(items), 2)
    ]
    assert [(p.row, p.label, p.value) for p in pairs] == flat


# --- 3.7: Fidelity は実際の文字の欠落・追加を検出する --------------------------------


_FTEXT = st.text(alphabet=st.sampled_from(list("abcdefgxyzあいうえお漢字")), min_size=2, max_size=30)


@_SETTINGS
@given(_FTEXT, st.data())
def test_fidelity_detects_single_char_deletion(text, data):
    """**Validates: Requirements 3.7**"""
    i = data.draw(st.integers(0, len(text) - 1))
    damaged = text[:i] + text[i + 1 :]
    assert check(text, damaged).diffs
    assert check(text, text).diffs == []


@_SETTINGS
@given(_FTEXT, st.sampled_from(list("qwjkあ漢")), st.data())
def test_fidelity_detects_single_char_addition(text, ch, data):
    """**Validates: Requirements 3.7**"""
    i = data.draw(st.integers(0, len(text)))
    damaged = text[:i] + ch + text[i:]
    assert check(text, damaged).diffs


# --- 3.5, 3.6: PDF のリスト・見出し・大きな行間の行は連結されない ------------------------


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
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    )
    return out.getvalue()


def _text(size: int, y: int, s: str) -> bytes:
    return f"BT /F1 {size} Tf 72 {y} Td ({s}) Tj ET\n".encode()


def _parse_pdf(stream: bytes):
    pytest.importorskip("pdfplumber")
    from doc2md.parsers.pdf_parser import PdfParser

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "a.pdf"
        p.write_bytes(_pdf([stream]))
        return PdfParser().parse(p)


_LINE_KIND = st.sampled_from(["bullet", "numbered", "gap"])


@settings(max_examples=8, deadline=None)
@given(st.lists(st.tuples(_LINE_KIND, _WORD), min_size=2, max_size=5))
def test_pdf_list_heading_and_gap_lines_not_joined(entries):
    """**Validates: Requirements 3.5, 3.6**"""
    lines: list[str] = []
    stream = _text(24, 780, "Title")
    y = 700
    for idx, (kind, word) in enumerate(entries):
        if kind == "bullet":
            s = f"- item {word}"
            y -= 14
        elif kind == "numbered":
            s = f"{idx + 1}. step {word}"
            y -= 14
        else:  # 大きな行間で分かれた本文
            s = f"body {word}"
            y -= 70
        lines.append(s)
        stream += _text(10, y, s)
    model = _parse_pdf(stream)
    blocks = [b for sec in model.sections for b in sec.blocks]
    headings = [b.text for b in blocks if isinstance(b, Heading)]
    paras = ["".join(r.text for r in b.runs) for b in blocks if isinstance(b, Paragraph)]
    assert headings == ["Title"]
    assert paras == lines


# --- 3.11: 決定性 ---------------------------------------------------------------


@_SETTINGS
@given(st.lists(_WORD, min_size=1, max_size=4))
def test_docx_conversion_is_deterministic(words):
    """**Validates: Requirements 3.11**"""
    docx = pytest.importorskip("docx")
    from doc2md.parsers.docx_parser import parse_docx

    d = docx.Document()
    d.add_heading(words[0], level=1)
    for w in words[1:]:
        d.add_paragraph(w)
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = words[0]
    t.cell(0, 1).text = words[-1]
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "d.docx"
        d.save(p)
        a = render(parse_docx(p), _NO_FM)
        b = render(parse_docx(p), _NO_FM)
    assert a == b


def test_pdf_conversion_is_deterministic():
    """**Validates: Requirements 3.11**"""
    stream = _text(24, 780, "Title") + _text(10, 700, "body one") + _text(10, 600, "body two")
    a = render(_parse_pdf(stream), _NO_FM)
    b = render(_parse_pdf(stream), _NO_FM)
    assert a == b


# --- 3.9: 通常の xlsx の表 ----------------------------------------------------------


def test_plain_xlsx_table_stays_pipe_table(tmp_path):
    """**Validates: Requirements 3.9**"""
    openpyxl = pytest.importorskip("openpyxl")
    from doc2md.parsers.xlsx_parser import parse_xlsx

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Data"
    ws.append(["name", "qty"])
    ws.append(["apple", 3])
    ws.append(["pear", 5])
    p = tmp_path / "b.xlsx"
    wb.save(p)
    md = render(parse_xlsx(p), _NO_FM)
    assert "<table>" not in md
    assert "| name | qty |" in md
    assert "| apple | 3 |" in md
    assert render(parse_xlsx(p), _NO_FM) == md
