"""パーサ出力に依存しない独立テキスト抽出(要件16.8, 16.11)。

DocumentModel や python-docx / openpyxl / pdfplumber を経由せず、
Source_Document から直接テキストを取り出す。抽出文字列には strip / 正規化 /
大文字小文字変換などを一切行わない。

出力形式は ``strip_converter_notation`` の復元形式と揃える:
段落・セル・ページ内の行は "\\n" 区切りで、表セルは1セル1行。
"""

from __future__ import annotations

import posixpath
import zipfile
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree as ET

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_XDR = "{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

DOCX_LOCATION = "document"


def _si_text(si: ET.Element) -> str:
    """<si> / <is> 内の <t> を連結する(ルビ <rPh> 内の <t> は除外)。"""
    parts: list[str] = []
    for child in si:
        if child.tag == f"{_S}t":
            parts.append(child.text or "")
        elif child.tag == f"{_S}r":
            for t in child.findall(f"{_S}t"):
                parts.append(t.text or "")
    return "".join(parts)


def _own_text(el: ET.Element) -> str:
    """段落自身の ``<w:t>`` を連結する。テキストボックス内と mc:Fallback 配下は含めない。"""
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        for child in node:
            if child.tag in (_MC_FALLBACK, f"{_W}txbxContent"):
                continue
            if child.tag == f"{_W}t":
                parts.append(child.text or "")
            else:
                walk(child)

    walk(el)
    return "".join(parts)


def _iter_paragraphs(node: ET.Element):
    """文書順に ``w:p`` を返す。mc:Fallback 配下は読み飛ばす。"""
    for child in node:
        if child.tag == _MC_FALLBACK:
            continue
        if child.tag == f"{_W}p":
            yield child
        yield from _iter_paragraphs(child)


def extract_docx_segments(path: Path) -> list[tuple[str, str]]:
    """.docx の ``<w:t>`` を段落ごとに連結し、段落を "\\n" で結合する。

    テキストボックス内の段落は独立した段落として1回だけ数える(外側の段落には含めない)。
    """
    with zipfile.ZipFile(path) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    lines = [_own_text(p) for p in _iter_paragraphs(root)]
    return [(DOCX_LOCATION, "\n".join(lines))]

def _read_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    return [_si_text(si) for si in root.findall(f"{_S}si")]


def _sheet_entries(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """(シート名, zip内パス) をワークブック順に返す。"""
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    targets: dict[str, str] = {}
    for rel in rels.findall(f"{_PKG_REL}Relationship"):
        target = rel.get("Target", "")
        if target.startswith("/"):
            full = target[1:]
        else:
            full = posixpath.normpath(posixpath.join("xl", target))
        targets[rel.get("Id", "")] = full
    entries: list[tuple[str, str]] = []
    sheets = wb.find(f"{_S}sheets")
    if sheets is None:
        return entries
    for sheet in sheets.findall(f"{_S}sheet"):
        rid = sheet.get(f"{_R}id", "")
        if rid in targets:
            entries.append((sheet.get("name", ""), targets[rid]))
    return entries


def _cell_number_formats(zf: zipfile.ZipFile) -> list[str]:
    """styles.xml の cellXfs 順に、各スタイルの表示形式コードを返す。"""
    from openpyxl.styles.numbers import BUILTIN_FORMATS

    if "xl/styles.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/styles.xml"))
    custom: dict[int, str] = {}
    num_fmts = root.find(f"{_S}numFmts")
    if num_fmts is not None:
        for nf in num_fmts.findall(f"{_S}numFmt"):
            custom[int(nf.get("numFmtId", "0"))] = nf.get("formatCode", "General")
    formats: list[str] = []
    xfs = root.find(f"{_S}cellXfs")
    if xfs is not None:
        for xf in xfs.findall(f"{_S}xf"):
            fid = int(xf.get("numFmtId", "0"))
            formats.append(custom.get(fid) or BUILTIN_FORMATS.get(fid, "General"))
    return formats


def _is_1904(zf: zipfile.ZipFile) -> bool:
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    pr = wb.find(f"{_S}workbookPr")
    return pr is not None and pr.get("date1904") in ("1", "true")


def _numeric_display(raw: str, number_format: str, epoch: object) -> str:
    """数値セルの生の値を、表示形式を適用した表示文字列にする(Excel の見た目に揃える)。

    パーサと同じ表示形式適用ロジックを使うが、値は XML から直接読む。
    適用できない形式は General 相当にフォールバックする(パーサと同じ挙動)。
    """
    from openpyxl.styles.numbers import is_date_format, is_timedelta_format
    from openpyxl.utils.datetime import from_excel

    from doc2md.parsers.xlsx_format import (
        UnsupportedFormatError,
        format_general,
        format_value,
    )

    try:
        value: object = int(raw)
    except ValueError:
        try:
            value = float(raw)
        except ValueError:
            return raw
    if is_date_format(number_format):
        try:
            value = from_excel(value, epoch, timedelta=is_timedelta_format(number_format))
        except (ValueError, OverflowError, TypeError):
            return raw
    try:
        return format_value(value, number_format)
    except UnsupportedFormatError:
        return format_general(value)


def _sheet_drawing_paths(zf: zipfile.ZipFile, sheet_path: str) -> list[str]:
    """シートの .rels から描画 (drawing) パートのパスを返す。"""
    d, base = posixpath.split(sheet_path)
    rels_path = posixpath.join(d, "_rels", base + ".rels")
    if rels_path not in zf.namelist():
        return []
    rels = ET.fromstring(zf.read(rels_path))
    paths: list[str] = []
    for rel in rels.findall(f"{_PKG_REL}Relationship"):
        if not rel.get("Type", "").endswith("/drawing"):
            continue
        target = rel.get("Target", "")
        full = target[1:] if target.startswith("/") else posixpath.normpath(posixpath.join(d, target))
        if full in zf.namelist():
            paths.append(full)
    return paths


def _sheet_shape_texts(zf: zipfile.ZipFile, sheet_path: str) -> list[str]:
    """シートの描画内の図形テキストを、段落ごとに文書順で返す(空段落・mc:Fallback 配下は除く)。"""
    result: list[str] = []

    def walk(node: ET.Element) -> None:
        for child in node:
            if child.tag == _MC_FALLBACK:
                continue
            if child.tag == f"{_XDR}txBody":
                for p in child.findall(f"{_A}p"):
                    parts: list[str] = []
                    for item in p:
                        if item.tag in (f"{_A}r", f"{_A}fld"):
                            t = item.find(f"{_A}t")
                            if t is not None:
                                parts.append(t.text or "")
                        elif item.tag == f"{_A}br":
                            parts.append("\n")
                    text = "".join(parts)
                    if text:
                        result.append(text)
            else:
                walk(child)

    for drawing_path in _sheet_drawing_paths(zf, sheet_path):
        walk(ET.fromstring(zf.read(drawing_path)))
    return result


def extract_xlsx_segments(path: Path) -> list[tuple[str, str]]:
    """.xlsx をシート単位で抽出する。空セルは出力せず、1セル1行。

    数値・日付セルは、パーサ出力と同じく Excel の表示形式を適用した文字列で出す。
    """
    from openpyxl.utils.datetime import CALENDAR_MAC_1904, CALENDAR_WINDOWS_1900

    result: list[tuple[str, str]] = []
    with zipfile.ZipFile(path) as zf:
        shared = _read_shared_strings(zf)
        xf_formats = _cell_number_formats(zf)
        epoch = CALENDAR_MAC_1904 if _is_1904(zf) else CALENDAR_WINDOWS_1900
        for name, sheet_path in _sheet_entries(zf):
            root = ET.fromstring(zf.read(sheet_path))
            values: list[str] = []
            for c in root.iter(f"{_S}c"):
                ctype = c.get("t")
                text: str | None
                if ctype == "inlineStr":
                    is_el = c.find(f"{_S}is")
                    text = _si_text(is_el) if is_el is not None else None
                else:
                    v = c.find(f"{_S}v")
                    if v is None or v.text is None:
                        text = None
                    elif ctype == "s":
                        idx = int(v.text)
                        text = shared[idx] if 0 <= idx < len(shared) else None
                    elif ctype == "b":
                        text = "TRUE" if v.text.strip() == "1" else "FALSE"
                    elif ctype in (None, "n"):
                        sidx = int(c.get("s", "0"))
                        fmt = xf_formats[sidx] if 0 <= sidx < len(xf_formats) else "General"
                        text = _numeric_display(v.text, fmt, epoch)
                    else:
                        text = v.text
                if text:
                    values.append(text)
            values.extend(_sheet_shape_texts(zf, sheet_path))
            result.append((name, "\n".join(values)))
    return result


def extract_pdf_segments(path: Path) -> list[tuple[str, str]]:
    """.pdf を pypdf の ``extract_text()`` でページ単位に抽出する。位置は "page N"。"""
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return [
        (f"page {i}", page.extract_text() or "")
        for i, page in enumerate(reader.pages, start=1)
    ]


def extract_independent_segments(
    source_path: Path, source_format: Literal["docx", "xlsx", "pdf"]
) -> list[tuple[str, str]]:
    """位置(シート名/ページ番号)単位の (location, text) を返す。"""
    if source_format == "docx":
        return extract_docx_segments(source_path)
    if source_format == "xlsx":
        return extract_xlsx_segments(source_path)
    if source_format == "pdf":
        return extract_pdf_segments(source_path)
    raise ValueError(f"unsupported source_format: {source_format!r}")


def extract_independent_text(
    source_path: Path, source_format: Literal["docx", "xlsx", "pdf"]
) -> str:
    """全位置のテキストを "\\n" で連結して返す。"""
    return "\n".join(t for _, t in extract_independent_segments(source_path, source_format))
