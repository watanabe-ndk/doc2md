"""Word (.docx) parser producing a DocumentModel.

Body text is never modified (no strip/normalize/case changes); only structure is
extracted. Any failure raises DocumentParseError and no partial model is returned.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from doc2md import __version__
from doc2md.errors import DocumentParseError
from doc2md.parsers.bullet_markers import is_marker_only, split_leading_marker
from doc2md.model import (
    Block,
    Cell,
    DocumentMetadata,
    DocumentModel,
    FigurePosition,
    Footnote,
    Heading,
    ImageRef,
    ListItem,
    Paragraph,
    Section,
    ShapeText,
    Table,
    TextRun,
    Warning,
)

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_V = "urn:schemas-microsoft-com:vml"
_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _w(name: str) -> str:
    return f"{{{_W}}}{name}"


_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_HEADING_RE = re.compile(r"^(?:heading|見出し)\s*(\d+)$", re.IGNORECASE)
_LIST_STYLE_RE = re.compile(r"^list\s+(bullet|number)(?:\s+(\d+))?$", re.IGNORECASE)
_MAX_HEADING = 6
_MAX_LIST_LEVEL = 8
_SECTION_LABEL = "document"


def parse_docx(path: Path | str) -> DocumentModel:
    """Parse a .docx file. Raises DocumentParseError for corrupt/encrypted files."""
    return DocxParser().parse(Path(path))


class DocxParser:
    def parse(self, path: Path) -> DocumentModel:
        try:
            return self._parse(Path(path))
        except DocumentParseError:
            raise
        except Exception as exc:  # corrupt package, bad XML, etc.
            raise DocumentParseError(
                f"Wordファイルを解析できません(破損の可能性): {path}: {exc}"
            ) from exc

    # ------------------------------------------------------------------
    def _parse(self, path: Path) -> DocumentModel:
        with open(path, "rb") as fh:
            head = fh.read(8)
        if head == _OLE_MAGIC:
            raise DocumentParseError(
                f"パスワード保護(暗号化)されたWordファイルは変換できません: {path}"
                " (reason=password_protected)"
            )

        import docx  # imported lazily so import errors surface as parse errors

        document = docx.Document(str(path))
        ctx = _Context(document)

        blocks: list[Block] = []
        self._walk_body(document.element.body, ctx, blocks)
        ctx.abandon_marker()
        ctx.warn_unplaced_textboxes(document.element.body)
        blocks.extend(ctx.footnote_blocks())

        meta = DocumentMetadata(
            source_filename=path.name,
            source_format="docx",
            converted_at=datetime.now(timezone.utc),
            tool_version=__version__,
        )
        props = document.core_properties
        if props.title:
            meta.title = props.title
        if props.author:
            meta.author = props.author
        if props.modified is not None:
            meta.modified_at = props.modified.isoformat()

        return DocumentModel(
            source_path=path,
            source_format="docx",
            metadata=meta,
            sections=[Section(position_label=_SECTION_LABEL, blocks=blocks)],
            figures=ctx.figures,
            warnings=ctx.warnings,
        )

    # ------------------------------------------------------------------
    def _walk_body(self, container, ctx: "_Context", out: list[Block]) -> None:
        for child in container:
            tag = child.tag
            if tag == _w("p"):
                self._paragraph(child, ctx, out)
            elif tag == _w("tbl"):
                ctx.abandon_marker()
                self._table(child, ctx, out)
            elif tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self._walk_body(content, ctx, out)

    # ---- paragraphs ----------------------------------------------------
    def _paragraph(self, p, ctx: "_Context", out: list[Block]) -> None:
        items = ctx.inline_items(p)
        shapes = [i for i in items if isinstance(i, ShapeText)]
        items = [i for i in items if not isinstance(i, ShapeText)]
        start = len(out)
        pending = ctx.pending_marker
        ctx.pending_marker = None
        self._paragraph_blocks(p, items, ctx, out)
        if pending is not None:
            head = out[start] if len(out) > start else None
            if isinstance(head, Paragraph) and not is_marker_only(_runs_text(head.runs)):
                out[start] = ListItem(level=0, ordered=False, runs=head.runs)
                for k, b in enumerate(out):
                    if b is pending:
                        del out[k]
                        start -= 1
                        break
            else:
                ctx.warn_marker(pending)
        if (
            len(out) - start == 1
            and isinstance(out[start], Paragraph)
            and is_marker_only(_runs_text(out[start].runs))
        ):
            ctx.pending_marker = out[start]
        # Text boxes follow their anchor paragraph's text directly (before any
        # trailing figure placeholder emitted by the same paragraph).
        pos = len(out)
        while pos > start and isinstance(out[pos - 1], ImageRef):
            pos -= 1
        out[pos:pos] = shapes

    def _paragraph_blocks(self, p, items: list, ctx: "_Context", out: list[Block]) -> None:
        style_name = ctx.style_name(p)

        level = self._heading_level(p, style_name)
        if level is not None:
            text = "".join(i.text for i in items if isinstance(i, TextRun))
            if text != "":
                out.append(
                    Heading(
                        level=min(level, _MAX_HEADING),
                        text=text,
                        original_level=level if level > _MAX_HEADING else None,
                    )
                )
            out.extend(i for i in items if isinstance(i, ImageRef))
            return

        lst = ctx.list_info(p, style_name)
        if lst is not None:
            ordered, lvl = lst
            runs = _merge_runs([i for i in items if isinstance(i, TextRun)])
            if any(r.text != "" for r in runs):
                out.append(ListItem(level=lvl, ordered=ordered, runs=runs))
            out.extend(i for i in items if isinstance(i, ImageRef))
            return

        # plain paragraph (captions included); split at images to keep order
        if all(isinstance(i, TextRun) for i in items):
            merged_runs = _merge_runs(list(items))
            if split_leading_marker(_runs_text(merged_runs)) is not None:
                out.append(ListItem(level=0, ordered=False, runs=_strip_marker(merged_runs)))
                return

        pending: list[TextRun] = []
        for item in items:
            if isinstance(item, ImageRef):
                if any(r.text != "" for r in pending):
                    out.append(Paragraph(runs=_merge_runs(pending)))
                pending = []
                out.append(item)
            else:
                pending.append(item)
        if any(r.text != "" for r in pending):
            out.append(Paragraph(runs=_merge_runs(pending)))

    @staticmethod
    def _heading_level(p, style_name: str | None) -> int | None:
        if style_name:
            m = _HEADING_RE.match(style_name)
            if m:
                return max(1, int(m.group(1)))
        ppr = p.find(_w("pPr"))
        if ppr is not None:
            ol = ppr.find(_w("outlineLvl"))
            if ol is not None:
                try:
                    v = int(ol.get(_w("val")))
                except (TypeError, ValueError):
                    return None
                if 0 <= v <= 8:
                    return v + 1
        return None

    # ---- tables --------------------------------------------------------
    def _table(self, tbl, ctx: "_Context", out: list[Block]) -> None:
        rows: list[list[Cell]] = []
        irregular = False
        origin_at: dict[int, tuple[int, int]] = {}  # grid col -> (row, index in row)
        origin_span: dict[int, int] = {}
        trailing_images: list[ImageRef] = []

        for r_idx, tr in enumerate(tbl.findall(_w("tr"))):
            trpr = tr.find(_w("trPr"))
            if trpr is not None and (
                trpr.find(_w("gridBefore")) is not None
                or trpr.find(_w("gridAfter")) is not None
            ):
                irregular = True
            row: list[Cell] = []
            col = 0
            for tc in tr.findall(_w("tc")):
                tcpr = tc.find(_w("tcPr"))
                span = 1
                vmerge = None
                if tcpr is not None:
                    gs = tcpr.find(_w("gridSpan"))
                    if gs is not None:
                        try:
                            span = max(1, int(gs.get(_w("val"))))
                        except (TypeError, ValueError):
                            span = 1
                    vmerge = tcpr.find(_w("vMerge"))
                if tc.find(_w("tbl")) is not None:
                    irregular = True  # nested table cannot be a plain grid cell

                paras = [q for q in tc.iter(_w("p")) if not _in_textbox(q)]
                texts = []
                for para in paras:
                    items = ctx.inline_items(para)
                    texts.append("".join(i.text for i in items if isinstance(i, TextRun)))
                    trailing_images.extend(i for i in items if isinstance(i, ImageRef))
                    for i in items:
                        if isinstance(i, ShapeText):
                            texts.extend(i.paragraphs)
                text = "\n".join(texts)

                is_continue = vmerge is not None and vmerge.get(_w("val")) != "restart"
                if is_continue:
                    origin = origin_at.get(col)
                    if origin is None or origin_span.get(col) != span:
                        irregular = True
                        origin = None
                    if origin is not None:
                        o_r, o_i = origin
                        rows[o_r][o_i].rowspan += 1
                        row.append(Cell(text=text, is_merge_origin=False))
                        if text != "":
                            irregular = True  # value would otherwise be dropped
                        for _ in range(span - 1):
                            row.append(Cell(text="", is_merge_origin=False))
                        col += span
                        continue

                idx = len(row)
                row.append(Cell(text=text, colspan=span))
                for _ in range(span - 1):
                    row.append(Cell(text="", is_merge_origin=False))
                for k in range(span):
                    origin_at[col + k] = (r_idx, idx)
                    origin_span[col + k] = span
                col += span
            rows.append(row)

        widths = {len(r) for r in rows}
        if len(widths) > 1:
            irregular = True
        if any(c.colspan > 1 or c.rowspan > 1 for r in rows for c in r):
            irregular = True  # merged cells cannot be shown in a Markdown grid

        out.append(Table(rows=rows, is_html_required=irregular))
        out.extend(trailing_images)


# ----------------------------------------------------------------------
def _runs_text(runs: list[TextRun]) -> str:
    return "".join(r.text for r in runs)


def _strip_marker(runs: list[TextRun]) -> list[TextRun]:
    """Remove the leading marker and separators, keeping run formatting."""
    out: list[TextRun] = []
    state = 0  # 0: before marker, 1: skipping separators, 2: done
    for r in runs:
        text = r.text
        if state == 0:
            text = text.lstrip()
            if text == "":
                continue
            text = text[1:]
            state = 1
        if state == 1:
            text = text.lstrip(" \t")
            if text == "":
                continue
            state = 2
        out.append(TextRun(text, r.bold, r.italic, r.link_url))
    return out


def _merge_marker_texts(paras: list[str]) -> tuple[list[str], int]:
    """Turn typed bullet markers in text box paragraphs into "- " items.

    Returns the new paragraphs and the number of markers without body text.
    """
    result: list[str] = []
    pending_text: str | None = None
    unpaired = 0
    for text in paras:
        if is_marker_only(text):
            if pending_text is not None:
                result.append(pending_text)
                unpaired += 1
            pending_text = text
            continue
        sm = split_leading_marker(text)
        if sm is not None:
            if pending_text is not None:
                result.append(pending_text)
                unpaired += 1
                pending_text = None
            result.append(f"- {sm[1]}")
        elif pending_text is not None:
            result.append(f"- {text}")
            pending_text = None
        else:
            result.append(text)
    if pending_text is not None:
        result.append(pending_text)
        unpaired += 1
    return result, unpaired


def _merge_runs(runs: list[TextRun]) -> list[TextRun]:
    merged: list[TextRun] = []
    for r in runs:
        if r.text == "":
            continue
        if (
            merged
            and merged[-1].bold == r.bold
            and merged[-1].italic == r.italic
            and merged[-1].link_url == r.link_url
        ):
            merged[-1] = TextRun(
                merged[-1].text + r.text, r.bold, r.italic, r.link_url
            )
        else:
            merged.append(TextRun(r.text, r.bold, r.italic, r.link_url))
    return merged


def _on(el, name: str) -> bool:
    if el is None:
        return False
    node = el.find(_w(name))
    if node is None:
        return False
    return node.get(_w("val")) not in ("0", "false", "off")


class _Context:
    """Per-document lookup tables and collectors."""

    def __init__(self, document) -> None:
        self.document = document
        self.part = document.part
        self.figures: list[ImageRef] = []
        self.warnings: list[Warning] = []
        self._styles = {s.style_id: s for s in document.styles}
        self._numbering = self._load_numbering()
        self._footnotes = self._load_footnotes()
        self._referenced_footnotes: list[str] = []
        # Elements are kept (not just id()) so lxml proxies stay alive and identity is stable.
        self._emitted_textboxes: set = set()
        self.pending_marker: Paragraph | None = None

    # ---- typed bullet markers ---------------------------------------------
    def warn_marker(self, block: Paragraph) -> None:
        self.warnings.append(
            Warning(
                message=(
                    "箇条書きの記号に対応する本文が見つかりません: "
                    f"「{_runs_text(block.runs).strip()}」"
                ),
                location=_SECTION_LABEL,
            )
        )

    def abandon_marker(self) -> None:
        if self.pending_marker is not None:
            self.warn_marker(self.pending_marker)
            self.pending_marker = None

    # ---- styles / numbering ---------------------------------------------
    def style_name(self, p) -> str | None:
        ppr = p.find(_w("pPr"))
        if ppr is None:
            return None
        ps = ppr.find(_w("pStyle"))
        if ps is None:
            return None
        style = self._styles.get(ps.get(_w("val")))
        return style.name if style is not None else None

    def _style_numpr(self, p):
        ppr = p.find(_w("pPr"))
        if ppr is None:
            return None, None
        ps = ppr.find(_w("pStyle"))
        if ps is None:
            return None, None
        style = self._styles.get(ps.get(_w("val")))
        seen = 0
        while style is not None and seen < 20:
            spr = style.element.find(_w("pPr"))
            if spr is not None:
                np_ = spr.find(_w("numPr"))
                if np_ is not None:
                    return np_, style
            style = style.base_style
            seen += 1
        return None, None

    def list_info(self, p, style_name: str | None) -> tuple[bool, int] | None:
        ppr = p.find(_w("pPr"))
        numpr = ppr.find(_w("numPr")) if ppr is not None else None
        if numpr is None:
            numpr, _ = self._style_numpr(p)
        if numpr is not None:
            num_id_el = numpr.find(_w("numId"))
            ilvl_el = numpr.find(_w("ilvl"))
            num_id = num_id_el.get(_w("val")) if num_id_el is not None else None
            if num_id == "0":
                return None
            try:
                ilvl = int(ilvl_el.get(_w("val"))) if ilvl_el is not None else 0
            except (TypeError, ValueError):
                ilvl = 0
            if ilvl_el is None and style_name:
                # "List Bullet 2" etc.: depth is encoded in the style name
                sm = _LIST_STYLE_RE.match(style_name)
                if sm and sm.group(2):
                    ilvl = int(sm.group(2)) - 1
            ilvl = max(0, min(ilvl, _MAX_LIST_LEVEL))
            if num_id is not None:
                return self._is_ordered(num_id, ilvl), ilvl
        if style_name:
            m = _LIST_STYLE_RE.match(style_name)
            if m:
                depth = int(m.group(2)) - 1 if m.group(2) else 0
                return m.group(1).lower() == "number", max(0, min(depth, _MAX_LIST_LEVEL))
        return None

    def _load_numbering(self):
        try:
            for rel in self.part.rels.values():
                if rel.reltype.endswith("/numbering") and not rel.is_external:
                    return rel.target_part.element
        except Exception:
            pass
        return None

    def _is_ordered(self, num_id: str, ilvl: int) -> bool:
        root = self._numbering
        if root is None:
            return False
        abstract_id = None
        for num in root.findall(_w("num")):
            if num.get(_w("numId")) == num_id:
                a = num.find(_w("abstractNumId"))
                abstract_id = a.get(_w("val")) if a is not None else None
                break
        if abstract_id is None:
            return False
        for absn in root.findall(_w("abstractNum")):
            if absn.get(_w("abstractNumId")) != abstract_id:
                continue
            for lvl in absn.findall(_w("lvl")):
                if lvl.get(_w("ilvl")) == str(ilvl):
                    fmt = lvl.find(_w("numFmt"))
                    val = fmt.get(_w("val")) if fmt is not None else "bullet"
                    return val not in ("bullet", "none")
        return False

    # ---- footnotes -----------------------------------------------------
    def _load_footnotes(self) -> dict[str, str]:
        result: dict[str, str] = {}
        try:
            root = None
            for rel in self.part.rels.values():
                if rel.reltype.endswith("/footnotes") and not rel.is_external:
                    part = rel.target_part
                    root = getattr(part, "element", None)
                    if root is None:
                        from docx.oxml import parse_xml

                        root = parse_xml(part.blob)
                    break
            if root is None:
                return result
            for fn in root.findall(_w("footnote")):
                if fn.get(_w("type")) in ("separator", "continuationSeparator", "continuationNotice"):
                    continue
                fid = fn.get(_w("id"))
                if fid is None:
                    continue
                paras = []
                for para in fn.iter(_w("p")):
                    paras.append(_plain_text(para))
                result[fid] = "\n".join(paras)
        except Exception as exc:
            raise DocumentParseError(f"脚注を解析できません: {exc}") from exc
        return result

    def footnote_blocks(self) -> list[Block]:
        blocks: list[Block] = []
        for fid in self._referenced_footnotes:
            if fid in self._footnotes:
                blocks.append(Footnote(ref_id=fid, text=self._footnotes[fid]))
        return blocks

    # ---- inline content --------------------------------------------------
    def inline_items(self, p) -> list[TextRun | ImageRef | ShapeText]:
        items: list[TextRun | ImageRef | ShapeText] = []
        self._inline(p, None, items)
        return items

    def _inline(self, el, link: str | None, items: list) -> None:
        for child in el:
            tag = child.tag
            if tag == _w("r"):
                self._run(child, link, items)
            elif tag == _w("hyperlink"):
                url = link
                rid = child.get(f"{{{_R}}}id")
                anchor = child.get(_w("anchor"))
                if rid:
                    try:
                        url = self.part.rels[rid].target_ref
                    except KeyError:
                        url = link
                elif anchor:
                    url = "#" + anchor
                self._inline(child, url, items)
            elif tag in (_w("ins"), _w("smartTag"), _w("fldSimple"), _w("dir"), _w("bdo")):
                self._inline(child, link, items)
            elif tag == _w("sdt"):
                content = child.find(_w("sdtContent"))
                if content is not None:
                    self._inline(content, link, items)

    def _run(self, r, link: str | None, items: list) -> None:
        rpr = r.find(_w("rPr"))
        bold = _on(rpr, "b")
        italic = _on(rpr, "i")
        buf: list[str] = []

        def flush() -> None:
            if buf:
                items.append(TextRun("".join(buf), bold, italic, link))
                buf.clear()

        for node in r:
            tag = node.tag
            if tag == _w("t"):
                buf.append(node.text or "")
            elif tag == _w("tab"):
                buf.append("\t")
            elif tag in (_w("br"), _w("cr")):
                if node.get(_w("type")) in (None, "textWrapping"):
                    buf.append("\n")
            elif tag == _w("noBreakHyphen"):
                buf.append("-")
            elif tag == _w("footnoteReference"):
                fid = node.get(_w("id"))
                if fid is not None and fid in self._footnotes:
                    buf.append(f"[^{fid}]")
                    if fid not in self._referenced_footnotes:
                        self._referenced_footnotes.append(fid)
            elif tag == _w("drawing"):
                flush()
                self._drawing(node, items)
                self._textboxes(node, items)
            elif tag == f"{{{_MC}}}AlternateContent":
                for choice in node.findall(f"{{{_MC}}}Choice"):
                    for drawing in choice.findall(_w("drawing")):
                        self._textboxes(drawing, items)
            elif tag == _w("pict"):
                if not self._in_fallback(node):
                    flush()
                    self._pict(node, items)
                    self._textboxes(node, items)
        flush()

    @staticmethod
    def _in_fallback(node) -> bool:
        parent = node.getparent()
        while parent is not None:
            if parent.tag == f"{{{_MC}}}Fallback":
                return True
            parent = parent.getparent()
        return False

    # ---- text boxes ------------------------------------------------------
    def _textboxes(self, node, items: list) -> None:
        name = ""
        docpr = node.find(f".//{{{_WP}}}docPr")
        if docpr is not None:
            name = docpr.get("name") or ""
        else:
            shape = node.find(f".//{{{_V}}}shape")
            if shape is not None:
                name = shape.get("id") or ""
        for tbx in _outer_textboxes(node):
            self._emitted_textboxes.add(tbx)
            paras = _textbox_paragraphs(tbx)
            paras, unpaired = _merge_marker_texts(paras)
            for _ in range(unpaired):
                self.warnings.append(
                    Warning(
                        message="箇条書きの記号に対応する本文が見つかりません(テキストボックス)",
                        location=_SECTION_LABEL,
                    )
                )
            if paras:
                items.append(ShapeText(name=name, paragraphs=paras))

    def warn_unplaced_textboxes(self, body) -> None:
        for tbx in _outer_textboxes(body):
            if tbx in self._emitted_textboxes:
                continue
            paras = _textbox_paragraphs(tbx)
            if not paras:
                continue
            head = "".join(paras)[:30]
            self.warnings.append(
                Warning(
                    message=(
                        "テキストボックス内のテキストを出力できません: "
                        f"本文中のアンカー位置を特定できませんでした(先頭: {head})"
                    ),
                    location=_SECTION_LABEL,
                )
            )

    # ---- figures ---------------------------------------------------------
    def _new_figure(self, alt: str, data: bytes | None, ext: str | None) -> ImageRef:
        n = len(self.figures) + 1
        ref = ImageRef(
            figure_id=f"docx-{n:03d}",
            alt_text=alt,
            relative_path="",
            caption=None,
            context_before=None,
            context_after=None,
            position=FigurePosition(container=_SECTION_LABEL_FOR_FIGURES, order_in_container=n),
            image_bytes=data,
            source_ext=ext,
        )
        self.figures.append(ref)
        return ref

    def _image_part(self, rid: str | None):
        if not rid:
            return None
        try:
            part = self.part.related_parts[rid]
        except KeyError:
            return None
        ext = str(part.partname).rsplit(".", 1)[-1].lower() if "." in str(part.partname) else None
        return part.blob, ext

    def _drawing(self, drawing, items: list) -> None:
        docpr = drawing.find(f".//{{{_WP}}}docPr")
        alt = ""
        if docpr is not None:
            alt = docpr.get("descr") or docpr.get("name") or ""
        blips = drawing.findall(f".//{{{_A}}}blip")
        found = False
        for blip in blips:
            got = self._image_part(blip.get(f"{{{_R}}}embed"))
            if got is not None:
                items.append(self._new_figure(alt, got[0], got[1]))
                found = True
        if not found:
            # 画像データがない図は図パイプラインが失敗として1件だけ警告する。
            items.append(self._new_figure(alt, None, None))

    def _pict(self, pict, items: list) -> None:
        found = False
        for node in pict.iter(f"{{{_V}}}imagedata"):
            got = self._image_part(node.get(f"{{{_R}}}id"))
            if got is not None:
                alt = node.get(f"{{{_V}}}title") or ""
                items.append(self._new_figure(alt, got[0], got[1]))
                found = True
        if not found:
            # 画像データがない図は図パイプラインが失敗として1件だけ警告する。
            items.append(self._new_figure("", None, None))


_SECTION_LABEL_FOR_FIGURES = _SECTION_LABEL


def _has_ancestor(node, tag: str, stop=None) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not stop:
        if parent.tag == tag:
            return True
        parent = parent.getparent()
    return False


def _in_textbox(p) -> bool:
    return _has_ancestor(p, _w("txbxContent"))


def _outer_textboxes(root) -> list:
    """Outermost w:txbxContent under root, document order, excluding mc:Fallback."""
    fallback = f"{{{_MC}}}Fallback"
    tbx_tag = _w("txbxContent")
    result = []
    for el in root.iter(tbx_tag):
        if _has_ancestor(el, tbx_tag, stop=root) or _has_ancestor(el, fallback, stop=root):
            continue
        if root.tag == tbx_tag and el is root:
            continue
        result.append(el)
    return result


def _own_text(p) -> str:
    parts: list[str] = []
    fallback = f"{{{_MC}}}Fallback"

    def walk(el) -> None:
        for child in el:
            tag = child.tag
            if tag == _w("p") or tag == fallback:
                continue
            if tag == _w("t"):
                parts.append(child.text or "")
            elif tag == _w("tab"):
                parts.append("\t")
            elif tag in (_w("br"), _w("cr")):
                if child.get(_w("type")) in (None, "textWrapping"):
                    parts.append("\n")
            else:
                walk(child)

    walk(p)
    return "".join(parts)


def _textbox_paragraphs(tbx) -> list[str]:
    fallback = f"{{{_MC}}}Fallback"
    out: list[str] = []
    for p in tbx.iter(_w("p")):
        if _has_ancestor(p, fallback, stop=tbx):
            continue
        text = _own_text(p)
        if text != "":
            out.append(text)
    return out


def _plain_text(p) -> str:
    parts: list[str] = []
    for node in p.iter():
        if node.tag == _w("t"):
            parts.append(node.text or "")
        elif node.tag == _w("tab"):
            parts.append("\t")
        elif node.tag in (_w("br"), _w("cr")) and node.get(_w("type")) in (None, "textWrapping"):
            parts.append("\n")
    return "".join(parts)
