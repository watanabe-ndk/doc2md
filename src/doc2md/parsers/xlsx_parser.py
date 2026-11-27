"""Excel (.xlsx) parser producing a DocumentModel.

Cell text is never modified (no strip/normalize/case changes). Only the display
format is applied to numbers and dates, as Excel shows them. Table escaping
(``|`` / newline) is done by the renderer through ``escape_for_table_cell``;
the parser keeps the original cell text in the model.
"""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from doc2md import __version__
from doc2md.errors import DocumentParseError
from doc2md.model import (
    Block,
    Cell,
    DocumentMetadata,
    DocumentModel,
    ExclusionRecord,
    FigurePosition,
    GridSheetRecord,
    Heading,
    ImageRef,
    ListItem,
    Paragraph,
    Section,
    ShapeRelation,
    ShapeText,
    Table,
    TextRun,
    Warning,
)
from doc2md.parsers.bullet_markers import is_marker_only
from doc2md.parsers.grid_sheet import GridMode, analyze_grid_sheet
from doc2md.parsers.region_detector import Region, detect_regions
from doc2md.parsers.xlsx_format import UnsupportedFormatError, format_general, format_value

_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_HIDDEN_STATES = ("hidden", "veryHidden")
SHEET_HEADING_LEVEL = 2

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def parse_xlsx(
    path: Path | str,
    include_hidden_sheets: bool = False,
    grid_sheet_mode: GridMode = "auto",
) -> DocumentModel:
    """Parse an .xlsx file. Raises DocumentParseError for corrupt/encrypted files."""
    return XlsxParser(include_hidden_sheets, grid_sheet_mode).parse(Path(path))


class XlsxParser:
    def __init__(
        self, include_hidden_sheets: bool = False, grid_sheet_mode: GridMode = "auto"
    ) -> None:
        self.include_hidden_sheets = include_hidden_sheets
        self.grid_sheet_mode = grid_sheet_mode

    def parse(self, path: Path) -> DocumentModel:
        try:
            return self._parse(Path(path))
        except DocumentParseError:
            raise
        except Exception as exc:  # corrupt package, bad XML, etc.
            raise DocumentParseError(
                f"Excelファイルを解析できません(破損の可能性): {path}: {exc}"
            ) from exc

    # ------------------------------------------------------------------
    def _parse(self, path: Path) -> DocumentModel:
        with open(path, "rb") as fh:
            head = fh.read(8)
        if head == _OLE_MAGIC:
            raise DocumentParseError(
                f"パスワード保護(暗号化)されたExcelファイルは変換できません: {path}"
                " (reason=password_protected)"
            )

        import openpyxl  # lazily imported so import errors surface as parse errors

        wb = openpyxl.load_workbook(str(path), data_only=True)
        try:
            wb_formulas = openpyxl.load_workbook(str(path), data_only=False)
        except Exception:
            wb_formulas = None  # formula detection is best effort
        shapes = _shape_anchors(path)

        model_warnings: list[Warning] = []
        exclusions: list[ExclusionRecord] = []
        grid_records: list[GridSheetRecord] = []
        figures: list[ImageRef] = []
        sections: list[Section] = []
        sheet_names: list[str] = []

        for idx, ws in enumerate(wb.worksheets, start=1):
            if ws.sheet_state in _HIDDEN_STATES and not self.include_hidden_sheets:
                exclusions.append(ExclusionRecord("hidden_sheet", ws.title, ws.title))
                continue
            sheet_names.append(ws.title)
            wf = wb_formulas[ws.title] if wb_formulas is not None else None
            sections.append(
                self._sheet(
                    ws, wf, idx, shapes.get(ws.title) or DrawingContent(),
                    model_warnings, exclusions, grid_records, figures,
                )
            )

        meta = DocumentMetadata(
            source_filename=path.name,
            source_format="xlsx",
            converted_at=datetime.now(timezone.utc),
            tool_version=__version__,
            sheet_names=sheet_names,
        )
        props = wb.properties
        if props is not None:
            if props.title:
                meta.title = props.title
            if props.creator:
                meta.author = props.creator
            if props.modified is not None:
                meta.modified_at = props.modified.isoformat()
        wb.close()
        if wb_formulas is not None:
            wb_formulas.close()

        return DocumentModel(
            source_path=path,
            source_format="xlsx",
            metadata=meta,
            sections=sections,
            figures=figures,
            warnings=model_warnings,
            exclusions=exclusions,
            grid_sheets=grid_records,
        )

    # ------------------------------------------------------------------
    def _sheet(
        self,
        ws: Any,
        wf: Any,
        index: int,
        drawing: DrawingContent,
        warnings: list[Warning],
        exclusions: list[ExclusionRecord],
        grid_records: list[GridSheetRecord],
        figures: list[ImageRef],
    ) -> Section:
        title = ws.title
        blocks: list[Block] = [Heading(level=SHEET_HEADING_LEVEL, text=title)]

        display, max_r, max_c = self._display_cells(ws, wf, warnings)

        if display:
            shim = _DisplaySheet(ws, display, max_r, max_c)
            analysis = analyze_grid_sheet(shim, self.grid_sheet_mode)
            dec = analysis.decision
            if dec.is_grid or dec.override_applied:
                grid_records.append(
                    GridSheetRecord(
                        sheet_name=title,
                        is_grid=dec.is_grid,
                        auto_result=dec.auto_result,
                        mode=dec.mode,
                        override_applied=dec.override_applied,
                        column_count=dec.column_count,
                        narrow_column_count=dec.narrow_column_count,
                        width_threshold=dec.width_threshold,
                        min_columns=dec.min_columns,
                        narrow_ratio=dec.narrow_ratio,
                    )
                )
            warnings.extend(analysis.warnings)
            if dec.is_grid:
                if analysis.fallback_lines is not None:
                    for line in analysis.fallback_lines:
                        blocks.append(Paragraph(runs=[TextRun(line)]))
                else:
                    for pair in analysis.pairs:
                        blocks.append(Paragraph(runs=[TextRun(pair.text)]))
            else:
                blocks.extend(
                    self._tables(ws, title, display, max_r, max_c, exclusions, warnings)
                )

        blocks.extend(self._figures(ws, index, drawing.figures, warnings, figures))
        blocks.extend(self._shape_blocks(drawing, title, warnings))
        blocks.extend(self._comments(ws))
        return Section(position_label=title, blocks=blocks)

    # ---- cell text ---------------------------------------------------------
    def _display_cells(
        self, ws: Any, wf: Any, warnings: list[Warning]
    ) -> tuple[dict[tuple[int, int], str], int, int]:
        """Map (row, col) -> display text for non-empty cells, plus the data extent."""
        display: dict[tuple[int, int], str] = {}
        max_r = max_c = 0
        for (row, col), cell in sorted(ws._cells.items()):
            value = cell.value
            if value is None:
                src = wf._cells.get((row, col)) if wf is not None else None
                if src is not None and getattr(src, "data_type", None) == "f":
                    coord = cell.coordinate
                    warnings.append(
                        Warning(
                            message=(
                                f"シート「{ws.title}」のセル{coord}: 数式の計算結果が保存されていないため"
                                "空文字として出力しました。"
                            ),
                            location=f"{ws.title}!{coord}",
                        )
                    )
                continue
            try:
                text = format_value(value, cell.number_format)
            except UnsupportedFormatError:
                text = format_general(value)
                warnings.append(
                    Warning(
                        message=(
                            f"シート「{ws.title}」のセル{cell.coordinate}: 表示形式"
                            f"「{cell.number_format}」を適用できないため標準形式で出力しました。"
                        ),
                        location=f"{ws.title}!{cell.coordinate}",
                    )
                )
            if text == "":
                continue
            display[(row, col)] = text
            max_r = max(max_r, row)
            max_c = max(max_c, col)
        return display, max_r, max_c

    # ---- tables --------------------------------------------------------------
    def _tables(
        self,
        ws: Any,
        title: str,
        display: dict[tuple[int, int], str],
        max_r: int,
        max_c: int,
        exclusions: list[ExclusionRecord],
        warnings: list[Warning],
    ) -> list[Block]:
        display, bullets = _extract_bullet_rows(ws.title, display, warnings)
        grid: list[list[str | None]] = [
            [display.get((r, c)) for c in range(1, max_c + 1)] for r in range(1, max_r + 1)
        ]
        detected = detect_regions(grid, title)
        exclusions.extend(detected.exclusions)

        origins: dict[tuple[int, int], tuple[int, int]] = {}  # origin -> (max_row, max_col)
        covered: dict[tuple[int, int], tuple[int, int]] = {}  # cell -> origin
        for rng in ws.merged_cells.ranges:
            origin = (rng.min_row, rng.min_col)
            origins[origin] = (rng.max_row, rng.max_col)
            for r in range(rng.min_row, rng.max_row + 1):
                for c in range(rng.min_col, rng.max_col + 1):
                    if (r, c) != origin:
                        covered[(r, c)] = origin
        placed: list[tuple[int, Block]] = [
            (reg.top, _region_table(reg, origins, covered)) for reg in detected.regions
        ]
        if not bullets:
            return [b for _, b in placed]
        placed.extend((row - 1, item) for row, item in bullets)
        placed.sort(key=lambda p: p[0])  # stable: keeps original order on ties
        return [b for _, b in placed]

    # ---- figures -------------------------------------------------------------
    def _figures(
        self,
        ws: Any,
        index: int,
        shape_infos: list[tuple[str, str]],
        warnings: list[Warning],
        figures: list[ImageRef],
    ) -> list[Block]:
        out: list[Block] = []
        n = 0

        def add(alt: str, data: bytes | None, ext: str | None, warn: str | None) -> None:
            nonlocal n
            n += 1
            ref = ImageRef(
                figure_id=f"xlsx-s{index:02d}-{n:03d}",
                alt_text=alt,
                relative_path="",
                caption=None,
                context_before=None,
                context_after=None,
                position=FigurePosition(container=ws.title, order_in_container=n),
                image_bytes=data,
                source_ext=ext,
            )
            figures.append(ref)
            out.append(ref)
            if warn:
                warnings.append(
                    Warning(
                        message=f"シート「{ws.title}」: {warn}({ref.figure_id})",
                        location=ws.title,
                    )
                )

        for img in getattr(ws, "_images", []):
            try:
                data = img._data()
                fmt = getattr(img, "format", None)
                ext = fmt.lower() if isinstance(fmt, str) else None
                add("", data, ext, None)
            except Exception as exc:
                add("", None, None, f"埋め込み画像のデータを取得できません: {exc}")
        for _chart in getattr(ws, "_charts", []):
            # 画像データがない図は図パイプラインが失敗として1件だけ警告する。
            add("", None, None, None)
        for name, descr in shape_infos:
            add(descr or name, None, None, None)
        return out

    @staticmethod
    def _shape_blocks(
        drawing: DrawingContent, sheet: str, warnings: list[Warning]
    ) -> list[Block]:
        out: list[Block] = []
        relations, ambiguous = _resolve_relations(drawing.shapes)
        for s, rel in zip(drawing.shapes, relations):
            if s.paragraphs:
                rng = _anchor_range(s.anchor.frm, s.anchor.to) if s.anchor else None
                out.append(ShapeText(name=s.name, paragraphs=list(s.paragraphs), range=rng))
            if rel is not None:
                out.append(rel)
        for s in ambiguous:
            rng = _anchor_range(s.anchor.frm, s.anchor.to) if s.anchor else None
            where = f" ({rng})" if rng else ""
            warnings.append(
                Warning(
                    message=f"図形の関係を特定できません: {_display_name(s)}{where}",
                    location=sheet,
                )
            )
        return out
    # ---- comments --------------------------------------------------------------
    @staticmethod
    def _comments(ws: Any) -> list[Block]:
        items: list[tuple[int, int, str, str]] = []
        for (row, col), cell in ws._cells.items():
            comment = getattr(cell, "comment", None)
            if comment is not None and comment.text:
                items.append((row, col, cell.coordinate, comment.text))
        items.sort()
        return [
            ListItem(level=0, ordered=False, runs=[TextRun(f"{coord}: {text}")])
            for _, _, coord, text in items
        ]


# ----------------------------------------------------------------------
class _ShimCell:
    __slots__ = ("row", "column", "value")

    def __init__(self, row: int, column: int, value: str | None) -> None:
        self.row = row
        self.column = column
        self.value = value


class _DisplaySheet:
    """Sheet view whose cell values are already display strings.

    Lets grid_sheet.py (which reads ``cell.value``) work on formatted text.
    Column count for the Grid_Sheet decision comes from the real sheet; cell
    iteration is limited to the data extent.
    """

    def __init__(
        self, ws: Any, display: dict[tuple[int, int], str], max_r: int, max_c: int
    ) -> None:
        self.title = ws.title
        self.max_column = ws.max_column
        self.sheet_format = ws.sheet_format
        self.column_dimensions = ws.column_dimensions
        self.merged_cells = ws.merged_cells
        self._display = display
        self._max_r = max_r
        self._max_c = max_c

    def iter_rows(self):
        for r in range(1, self._max_r + 1):
            yield tuple(
                _ShimCell(r, c, self._display.get((r, c))) for c in range(1, self._max_c + 1)
            )


_TABLE_BULLET_MARKERS = frozenset("•・●○■◆▪◦‣")


def _extract_bullet_rows(
    title: str,
    display: dict[tuple[int, int], str],
    warnings: list[Warning],
) -> tuple[dict[tuple[int, int], str], list[tuple[int, ListItem]]]:
    """Pull rows made only of a bullet marker (+ one text cell) out of the table path.

    Row = [marker, text] becomes a ``- text`` ListItem; a row holding only a marker
    is kept as is and reported once. Dash-like markers are left alone because they
    are common table values. Other rows are returned untouched.
    """
    from openpyxl.utils import get_column_letter

    by_row: dict[int, list[int]] = {}
    for r, c in display:
        by_row.setdefault(r, []).append(c)
    remaining = dict(display)
    items: list[tuple[int, ListItem]] = []
    for r in sorted(by_row):
        cols = sorted(by_row[r])
        first = display[(r, cols[0])]
        if first.strip() not in _TABLE_BULLET_MARKERS or not is_marker_only(first):
            continue
        if len(cols) == 2:
            body = display[(r, cols[1])]
            items.append((r, ListItem(level=0, ordered=False, runs=[TextRun(body)])))
            del remaining[(r, cols[0])]
            del remaining[(r, cols[1])]
        elif len(cols) == 1:
            coord = f"{get_column_letter(cols[0])}{r}"
            warnings.append(
                Warning(
                    message=(
                        f"シート「{title}」のセル{coord}: 箇条書き記号に対応する本文がないため"
                        "そのまま出力しました。"
                    ),
                    location=f"{title}!{coord}",
                )
            )
    return remaining, items


def _region_table(
    region: Region,
    origins: dict[tuple[int, int], tuple[int, int]],
    covered: dict[tuple[int, int], tuple[int, int]],
) -> Table:
    """Build a Table for one region. Merge ranges are clipped to the region and
    their top-left value is output once (Req 5.1, 5.9)."""
    # 1-based absolute bounds of the region
    r0, c0 = region.top + 1, region.left + 1
    r1, c1 = region.bottom, region.right
    rows: list[list[Cell]] = []
    has_span = False
    for ri, values in enumerate(region.rows):
        r = r0 + ri
        row: list[Cell] = []
        for ci, value in enumerate(values):
            c = c0 + ci
            text = value if value is not None else ""
            if (r, c) in origins:
                end_r, end_c = origins[(r, c)]
                rowspan = min(end_r, r1) - r + 1
                colspan = min(end_c, c1) - c + 1
                has_span = has_span or rowspan > 1 or colspan > 1
                row.append(Cell(text=text, colspan=colspan, rowspan=rowspan))
            elif (r, c) in covered:
                o_r, o_c = covered[(r, c)]
                if r0 <= o_r <= r1 and c0 <= o_c <= c1:
                    row.append(Cell(text="", is_merge_origin=False))
                else:  # origin lies outside this region: plain empty cell
                    row.append(Cell(text=""))
            else:
                row.append(Cell(text=text))
        rows.append(row)
    return Table(rows=rows, is_html_required=has_span)


# ---- shapes (not exposed by openpyxl) --------------------------------------
def _q(ns: str, name: str) -> str:
    return f"{{{ns}}}{name}"


def _resolve(base_dir: str, target: str) -> str:
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join(base_dir, target))


def _read_rels(zf: zipfile.ZipFile, rels_path: str) -> list[tuple[str, str, str]]:
    if rels_path not in zf.namelist():
        return []
    root = ET.fromstring(zf.read(rels_path))
    return [
        (r.get("Id", ""), r.get("Type", ""), r.get("Target", ""))
        for r in root.findall(_q(_NS_PKG_REL, "Relationship"))
    ]


@dataclass
class Anchor:
    """Cell anchor: ``frm`` / ``to`` are (col, colOff, row, rowOff), 0-based cells."""

    frm: tuple[int, int, int, int]
    to: tuple[int, int, int, int] | None = None


@dataclass
class LeafShape:
    id: str
    name: str
    kind: str  # "shape" | "connector"
    prst: str
    paragraphs: list[str]
    anchor: Anchor | None
    st_id: str | None = None
    end_id: str | None = None
    drawing: int = 0  # index of the drawing part (ids are resolved per drawing)
    group: int | None = None  # id of the enclosing top-level group (siblings)
    rot: int = 0  # a:xfrm rot (1/60000 degree)
    flip_h: bool = False
    flip_v: bool = False


@dataclass
class DrawingContent:
    figures: list[tuple[str, str]] = field(default_factory=list)
    shapes: list[LeafShape] = field(default_factory=list)


_NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_LEAF_TAGS = {_q(_NS_XDR, "sp"), _q(_NS_XDR, "cxnSp")}
_SHAPE_TAGS = _LEAF_TAGS | {_q(_NS_XDR, "grpSp")}


def _a1(col: int, row: int) -> str:
    from openpyxl.utils import get_column_letter

    return f"{get_column_letter(col + 1)}{row + 1}"


def _anchor_range(
    frm: tuple[int, int, int, int] | None,
    to: tuple[int, int, int, int] | None,
) -> str | None:
    """A1-style range of an anchor (see design decision (1))."""
    if frm is None:
        return None
    c0, _co0, r0, _ro0 = frm
    if to is None:
        return _a1(c0, r0)
    c1, co1, r1, ro1 = to
    if co1 == 0 and c1 > c0:
        c1 -= 1
    if ro1 == 0 and r1 > r0:
        r1 -= 1
    c1 = max(c1, c0)
    r1 = max(r1, r0)
    if c0 == c1 and r0 == r1:
        return _a1(c0, r0)
    return f"{_a1(c0, r0)}:{_a1(c1, r1)}"


def _int(el: ET.Element | None, name: str) -> int:
    if el is None:
        return 0
    child = el.find(_q(_NS_XDR, name))
    try:
        return int((child.text or "0").strip()) if child is not None else 0
    except ValueError:
        return 0


def _pos(el: ET.Element | None) -> tuple[int, int, int, int] | None:
    if el is None:
        return None
    return (_int(el, "col"), _int(el, "colOff"), _int(el, "row"), _int(el, "rowOff"))


def _paragraphs(tx_body: ET.Element | None) -> list[str]:
    """Paragraph texts of a txBody; text is kept as-is, empty paragraphs dropped."""
    if tx_body is None:
        return []
    out: list[str] = []
    for p in tx_body.findall(_q(_NS_A, "p")):
        parts: list[str] = []
        for child in p:
            if child.tag in (_q(_NS_A, "r"), _q(_NS_A, "fld")):
                t = child.find(_q(_NS_A, "t"))
                if t is not None and t.text:
                    parts.append(t.text)
            elif child.tag == _q(_NS_A, "br"):
                parts.append("\n")
        text = "".join(parts)
        if text != "":
            out.append(text)
    return out


def _leaf(
    el: ET.Element, anchor: Anchor | None, drawing: int, group: int | None
) -> LeafShape:
    is_cxn = el.tag == _q(_NS_XDR, "cxnSp")
    nv = el.find(_q(_NS_XDR, "nvCxnSpPr" if is_cxn else "nvSpPr"))
    c_nv = nv.find(_q(_NS_XDR, "cNvPr")) if nv is not None else None
    st_id = end_id = None
    if is_cxn and nv is not None:
        cp = nv.find(_q(_NS_XDR, "cNvCxnSpPr"))
        if cp is not None:
            st = cp.find(_q(_NS_A, "stCxn"))
            en = cp.find(_q(_NS_A, "endCxn"))
            st_id = st.get("id") if st is not None else None
            end_id = en.get("id") if en is not None else None
    prst = ""
    rot = 0
    flip_h = flip_v = False
    sp_pr = el.find(_q(_NS_XDR, "spPr"))
    if sp_pr is not None:
        xfrm = sp_pr.find(_q(_NS_A, "xfrm"))
        if xfrm is not None:
            try:
                rot = int(xfrm.get("rot") or 0)
            except ValueError:
                rot = 1  # unparsable: treated as a non-orthogonal rotation
            flip_h = (xfrm.get("flipH") or "").lower() in ("1", "true")
            flip_v = (xfrm.get("flipV") or "").lower() in ("1", "true")
        geom = sp_pr.find(_q(_NS_A, "prstGeom"))
        if geom is not None:
            prst = geom.get("prst") or ""
    return LeafShape(
        id=(c_nv.get("id") or "") if c_nv is not None else "",
        name=(c_nv.get("name") or "") if c_nv is not None else "",
        kind="connector" if is_cxn else "shape",
        prst=prst,
        paragraphs=[] if is_cxn else _paragraphs(el.find(_q(_NS_XDR, "txBody"))),
        anchor=anchor,
        st_id=st_id,
        end_id=end_id,
        drawing=drawing,
        group=group,
        rot=rot,
        flip_h=flip_h,
        flip_v=flip_v,
    )


def _expand(
    el: ET.Element,
    anchor: Anchor | None,
    drawing: int,
    group: list[int | None],
    counter: list[int],
    out: list[LeafShape],
) -> None:
    if el.tag in _LEAF_TAGS:
        out.append(_leaf(el, anchor, drawing, group[0]))
    elif el.tag == _q(_NS_XDR, "grpSp"):
        if group[0] is None:
            counter[0] += 1
            gid: int | None = counter[0]
        else:
            gid = group[0]
        for child in el:
            if child.tag in _SHAPE_TAGS:
                _expand(child, anchor, drawing, [gid], counter, out)


def _parse_drawing(root: ET.Element, drawing: int = 0) -> DrawingContent:
    content = DrawingContent()
    counter = [0]
    for anchor_el in root:
        frm = _pos(anchor_el.find(_q(_NS_XDR, "from")))
        to = _pos(anchor_el.find(_q(_NS_XDR, "to")))
        anchor = Anchor(frm, to) if frm is not None else None

        direct = [c for c in anchor_el if c.tag in _SHAPE_TAGS]
        if direct:
            name = descr = ""
            for el in anchor_el.iter(_q(_NS_XDR, "cNvPr")):
                name = el.get("name") or ""
                descr = el.get("descr") or ""
                break
            content.figures.append((name, descr))
        for el in direct:
            _expand(el, anchor, drawing, [None], counter, content.shapes)
        # mc:AlternateContent: read mc:Choice only, shapes only (no figures)
        for alt in anchor_el.findall(_q(_NS_MC, "AlternateContent")):
            for choice in alt.findall(_q(_NS_MC, "Choice")):
                for el in choice:
                    if el.tag in _SHAPE_TAGS:
                        _expand(el, anchor, drawing, [None], counter, content.shapes)
    return content


_COL_EMU = 609600  # default column width (64px)
_ROW_EMU = 190500  # default row height (20px)
# prst -> (axis, direction); axis "x": A is left / B is right, "y": A is top / B is bottom
_BLOCK_ARROWS: dict[str, tuple[str, bool, str]] = {
    "rightArrow": ("x", False, "→"),
    "leftArrow": ("x", True, "→"),
    "downArrow": ("y", False, "→"),
    "upArrow": ("y", True, "→"),
    "leftRightArrow": ("x", False, "↔"),
}


def _display_name(s: LeafShape) -> str:
    if s.paragraphs:
        return " ".join(p.replace("\n", " ") for p in s.paragraphs)
    return s.name


def _extent(s: LeafShape) -> tuple[float, float, float, float] | None:
    """(from_x, to_x, from_y, to_y) in approximate cell units, or None."""
    if s.anchor is None:
        return None
    c0, co0, r0, ro0 = s.anchor.frm
    to = s.anchor.to if s.anchor.to is not None else s.anchor.frm
    c1, co1, r1, ro1 = to
    return (
        c0 + co0 / _COL_EMU,
        c1 + co1 / _COL_EMU,
        r0 + ro0 / _ROW_EMU,
        r1 + ro1 / _ROW_EMU,
    )


def _arrow_direction(arrow: LeafShape) -> tuple[int, int] | None:
    """Unit direction (dx, dy; y grows downward) after flips then rotation, or None
    when the rotation is not a multiple of 90 degrees."""
    if arrow.rot % 5400000 != 0:
        return None
    axis, reverse, direction = _BLOCK_ARROWS[arrow.prst]
    if axis == "x":
        dx, dy = (-1, 0) if reverse else (1, 0)
    else:
        dx, dy = (0, -1) if reverse else (0, 1)
    if arrow.flip_h:
        dx = -dx
    if arrow.flip_v:
        dy = -dy
    for _ in range((arrow.rot % 21600000) // 5400000):  # clockwise quarter turns
        dx, dy = -dy, dx
    return dx, dy


def _arrow_relation(idx: int, shapes: list[LeafShape]) -> ShapeRelation | None:
    """Strict relation of a block arrow; None when ambiguous (see addendum)."""
    arrow = shapes[idx]
    direction = _BLOCK_ARROWS[arrow.prst][2]
    d = _arrow_direction(arrow)
    ext = _extent(arrow)
    if d is None or ext is None:
        return None
    ax0, ax1, ay0, ay1 = ext
    if (d[0] == 0) == (_BLOCK_ARROWS[arrow.prst][0] == "x"):
        # rotated by 90/270 degrees (or flipped to the other axis): swap about the centre
        cx, cy = (ax0 + ax1) / 2, (ay0 + ay1) / 2
        hw, hh = (ax1 - ax0) / 2, (ay1 - ay0) / 2
        ax0, ax1, ay0, ay1 = cx - hh, cx + hh, cy - hw, cy + hw
    horizontal = d[1] == 0
    if horizontal:
        a_lo, a_hi, a_c0, a_c1 = ax0, ax1, ay0, ay1
    else:
        a_lo, a_hi, a_c0, a_c1 = ay0, ay1, ax0, ax1
    cross = a_c1 - a_c0
    if cross <= 0:
        return None

    low: list[int] = []
    high: list[int] = []
    for i, cand in enumerate(shapes):
        if i == idx or cand.kind != "shape" or cand.prst in _BLOCK_ARROWS:
            continue
        if arrow.group is not None and cand.group == arrow.group:
            continue
        ce = _extent(cand)
        if ce is None:
            continue
        cx0, cx1, cy0, cy1 = ce
        if horizontal:
            c_lo, c_hi, c_c0, c_c1 = cx0, cx1, cy0, cy1
        else:
            c_lo, c_hi, c_c0, c_c1 = cy0, cy1, cx0, cx1
        overlap = min(c_c1, a_c1) - max(c_c0, a_c0)
        if overlap * 2 < cross:
            continue
        if c_hi <= a_lo:
            low.append(i)
        elif c_lo >= a_hi:
            high.append(i)
    if len(low) != 1 or len(high) != 1:
        return None
    lo_name = _display_name(shapes[low[0]])
    hi_name = _display_name(shapes[high[0]])
    forward = (d[0] > 0) if horizontal else (d[1] > 0)
    if direction == "↔" or forward:
        return ShapeRelation(source=lo_name, target=hi_name, direction=direction)  # type: ignore[arg-type]
    return ShapeRelation(source=hi_name, target=lo_name, direction="→")


def _resolve_relations(
    shapes: list[LeafShape],
) -> tuple[list[ShapeRelation | None], list[LeafShape]]:
    """Strict relation resolution.

    Returns (relations, ambiguous): one relation-or-None per shape (appearance
    order; a repeated relation is None after its first occurrence) and the
    connectors / block arrows whose relation could not be determined.
    """
    by_id: dict[tuple[int, str], LeafShape] = {}
    for s in shapes:
        if s.id:
            by_id.setdefault((s.drawing, s.id), s)
    result: list[ShapeRelation | None] = []
    ambiguous: list[LeafShape] = []
    seen: set[tuple[str, str, str]] = set()
    for i, s in enumerate(shapes):
        rel: ShapeRelation | None = None
        if s.kind == "connector":
            if s.st_id is not None or s.end_id is not None:
                src = by_id.get((s.drawing, s.st_id)) if s.st_id is not None else None
                dst = by_id.get((s.drawing, s.end_id)) if s.end_id is not None else None
                if src is None or dst is None:
                    ambiguous.append(s)
                else:
                    rel = ShapeRelation(_display_name(src), _display_name(dst), "→")
        elif s.kind == "shape" and s.prst in _BLOCK_ARROWS:
            rel = _arrow_relation(i, shapes)
            if rel is None:
                ambiguous.append(s)
        if rel is not None:
            key = (rel.source or "", rel.target or "", rel.direction)
            if key in seen:
                rel = None
            else:
                seen.add(key)
        result.append(rel)
    return result, ambiguous

def _shape_anchors(path: Path) -> dict[str, DrawingContent]:
    """Map sheet name -> drawing content (shapes only; not pictures or charts).
    Best effort: failures yield no shapes."""
    result: dict[str, DrawingContent] = {}
    try:
        with zipfile.ZipFile(path) as zf:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            wb_rels = {
                rid: target for rid, _t, target in _read_rels(zf, "xl/_rels/workbook.xml.rels")
            }
            sheets = wb_root.find(_q(_NS_MAIN, "sheets"))
            if sheets is None:
                return result
            for sheet in sheets:
                name = sheet.get("name")
                target = wb_rels.get(sheet.get(_q(_NS_REL, "id"), ""))
                if not name or not target:
                    continue
                sheet_path = _resolve("xl", target)
                base = posixpath.dirname(sheet_path)
                rels_path = posixpath.join(base, "_rels", posixpath.basename(sheet_path) + ".rels")
                for _rid, rtype, rtarget in _read_rels(zf, rels_path):
                    if not rtype.endswith("/drawing"):
                        continue
                    drawing_path = _resolve(base, rtarget)
                    if drawing_path not in zf.namelist():
                        continue
                    acc = result.get(name)
                    didx = len({s.drawing for s in acc.shapes}) if acc else 0
                    if acc is not None and acc.shapes:
                        didx = max(s.drawing for s in acc.shapes) + 1
                    content = _parse_drawing(ET.fromstring(zf.read(drawing_path)), didx)
                    if content.figures or content.shapes:
                        acc = result.setdefault(name, DrawingContent())
                        acc.figures.extend(content.figures)
                        acc.shapes.extend(content.shapes)
    except Exception:
        return {}
    return result


def _drawing_shapes(root: ET.Element) -> list[tuple[str, str]]:
    return _parse_drawing(root).figures
