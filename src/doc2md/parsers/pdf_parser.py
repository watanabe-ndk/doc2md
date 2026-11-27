"""PDF parser producing a DocumentModel (Req 6.1-6.11, 7.2, 8.5, 11.7, 15.4).

Pages are processed one at a time (at most one page's content is held; the page
cache is flushed after each page). Body text is never modified: no
strip/normalize/case changes are applied to extracted strings. Comparisons that
need whitespace-insensitivity (bookmark title matching) use a throw-away key.
"""

from __future__ import annotations

import io
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

from doc2md import __version__
from doc2md.errors import DocumentParseError
from doc2md.model import (
    Block,
    DocumentMetadata,
    DocumentModel,
    ExclusionRecord,
    FigurePosition,
    Heading,
    ImageRef,
    ListItem,
    PageBreakMarker,
    Paragraph,
    Placeholder,
    Section,
    Table,
    TextRun,
    Warning,
)
from doc2md.parsers.pdf_layout import (
    LineItem,
    ParaLine,
    TextItem,
    detect_headers_footers,
    heading_level_for,
    join_line_texts,
    join_paragraph_lines,
    normalize_table_rows,
    pair_bullet_markers,
    quantize_heading_levels,
    sort_with_columns,
)

MAX_HEADING_LEVEL = 6
MIN_FIGURE_SIZE = 20.0  # pt; smaller vector clusters are not figures
MIN_FIGURE_OBJECTS = 2  # a lone rectangle/line is not a figure
PAGE_COVER_RATIO = 0.9  # clusters covering most of the page are page borders
OCR_RENDER_DPI = 200
# Raster image selection (background / underlay images are not figures).
BACKGROUND_PAGE_COVERAGE = 0.90  # on-page share of the page area => background candidate
MIN_ON_PAGE_RATIO = 0.50  # share of the image lying on the page; below => background
CONTAINMENT_RATIO = 0.90  # X covers this share of Y => X may be Y's underlay
MIN_INNER_AREA_RATIO = 0.50  # Y must be at least this share of X's area

BBox = tuple[float, float, float, float]  # (x0, top, x1, bottom)


# ---------------------------------------------------------------- OCR hook

@dataclass
class ScannedPageContext:
    """Information handed to the OCR integration for one Scanned_Page."""

    page_number: int  # 1-based
    render_image: Callable[[int], Any]  # dpi -> PIL.Image of the whole page
    width: float = 0.0
    height: float = 0.0


# Returns the blocks that replace the page body (e.g. an OcrTextBlock), or None
# when the page could not be handled (a Placeholder + warning is emitted then).
ScannedPageHook = Callable[[ScannedPageContext], "list[Block] | None"]


@dataclass
class PdfParseDetails:
    """Side information produced by a parse, for the report (Req 6.9, 7.x)."""

    exclusions: list[ExclusionRecord] = field(default_factory=list)
    scanned_pages: list[int] = field(default_factory=list)  # 1-based
    all_pages_scanned: bool = False


# ---------------------------------------------------------------- helpers

def _key(text: str) -> str:
    """Whitespace-insensitive comparison key (never used for output)."""
    return "".join(text.split())


def _line_size(chars: Sequence[dict]) -> float:
    counter: Counter[float] = Counter(round(float(c.get("size", 0.0)), 1) for c in chars)
    if not counter:
        return 0.0
    top = max(counter.values())
    return max(s for s, n in counter.items() if n == top)


def merge_bboxes(boxes: Sequence[BBox], counts: Sequence[int] | None = None) -> list[tuple[BBox, int]]:
    """Union overlapping/touching boxes. Returns (merged box, object count)."""
    groups: list[list[Any]] = [
        [list(b), counts[i] if counts else 1] for i, b in enumerate(boxes)
    ]
    changed = True
    while changed:
        changed = False
        out: list[list[Any]] = []
        for g in groups:
            for o in out:
                a, b = g[0], o[0]
                if a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]:
                    o[0] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    o[1] += g[1]
                    changed = True
                    break
            else:
                out.append(g)
        groups = out
    return [((g[0][0], g[0][1], g[0][2], g[0][3]), g[1]) for g in groups]


def vector_figure_boxes(
    drawings: Sequence[BBox],
    exclude: Sequence[BBox],
    page_size: tuple[float, float],
) -> list[BBox]:
    """Bounding boxes of vector drawings that look like figures (Req 8.5).

    Drawings inside tables/images are ignored, nearby drawings are merged, and
    tiny or page-sized clusters are dropped. Result is sorted top-to-bottom.
    """

    def inside(b: BBox, outer: BBox) -> bool:
        return b[0] >= outer[0] - 1 and b[1] >= outer[1] - 1 and b[2] <= outer[2] + 1 and b[3] <= outer[3] + 1

    width, height = page_size

    def page_sized(b: BBox) -> bool:
        return (
            width > 0
            and height > 0
            and b[2] - b[0] >= PAGE_COVER_RATIO * width
            and b[3] - b[1] >= PAGE_COVER_RATIO * height
        )

    # Page borders are dropped before merging so they cannot swallow real figures.
    candidates = [d for d in drawings if not any(inside(d, e) for e in exclude) and not page_sized(d)]
    result: list[BBox] = []
    for box, count in merge_bboxes(candidates):
        w, h = box[2] - box[0], box[3] - box[1]
        if count < MIN_FIGURE_OBJECTS or w < MIN_FIGURE_SIZE or h < MIN_FIGURE_SIZE:
            continue
        if width > 0 and height > 0 and w >= PAGE_COVER_RATIO * width and h >= PAGE_COVER_RATIO * height:
            continue
        result.append(box)
    return sorted(result, key=lambda b: (b[1], b[0]))


def _area(b: BBox) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def _intersection(a: BBox, b: BBox) -> BBox:
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def select_raster_figures(
    boxes: Sequence[BBox],
    page_size: tuple[float, float],
    vector_boxes: Sequence[BBox],
) -> list[tuple[int, str]]:
    """Raster images to leave out of the figures, as (index, rule name).

    ``boxes`` are in drawing order (first = bottom). Rules, in order:
    ``background_on_page``, ``background_coverage`` (only when the page has other
    raster images or vector figures) and ``underlay`` (judged among the images
    not already excluded as background). Zero-area images are never excluded.
    Only geometry is used; the amount of text is not considered.
    """
    width, height = page_size
    page_box: BBox = (0.0, 0.0, float(width), float(height))
    page_area = _area(page_box)
    areas = [_area(b) for b in boxes]
    on_page = [_area(_intersection(b, page_box)) for b in boxes]
    excluded: dict[int, str] = {}

    for i, area in enumerate(areas):
        if area > 0 and on_page[i] / area < MIN_ON_PAGE_RATIO:
            excluded[i] = "background_on_page"

    if page_area > 0:
        coverage = [op / page_area for op in on_page]
        for i, area in enumerate(areas):
            if i in excluded or area <= 0 or coverage[i] < BACKGROUND_PAGE_COVERAGE:
                continue
            others = any(
                j != i and areas[j] > 0 and coverage[j] < BACKGROUND_PAGE_COVERAGE
                for j in range(len(boxes))
            )
            if others or len(vector_boxes) > 0:
                excluded[i] = "background_coverage"

    kept = [i for i in range(len(boxes)) if i not in excluded and areas[i] > 0]
    for x in kept:
        for y in kept:
            if y <= x:  # y must be drawn after (above) x
                continue
            inter = _area(_intersection(boxes[x], boxes[y]))
            if (
                inter / areas[y] >= CONTAINMENT_RATIO
                and areas[y] / areas[x] >= MIN_INNER_AREA_RATIO
            ):
                excluded[x] = "underlay"
                break
    return sorted(excluded.items())


def flatten_outline(
    outline: Sequence[Any], page_of: Callable[[Any], int | None], depth: int = 1
) -> list[tuple[int, int, str]]:
    """Flatten a pypdf outline to (page_index, level 1-6, title)."""
    out: list[tuple[int, int, str]] = []
    for entry in outline:
        if isinstance(entry, list):
            out.extend(flatten_outline(entry, page_of, depth + 1))
            continue
        title = getattr(entry, "title", None)
        if not title:
            continue
        try:
            page = page_of(entry)
        except Exception:
            page = None
        if page is None or page < 0:
            continue
        out.append((page, min(depth, MAX_HEADING_LEVEL), str(title)))
    return out


# ---------------------------------------------------------------- parser

class PdfParser:
    def __init__(
        self,
        exclude_headers_footers: bool = False,
        scanned_page_hook: ScannedPageHook | None = None,
    ) -> None:
        self.exclude_headers_footers = exclude_headers_footers
        self.scanned_page_hook = scanned_page_hook
        self.last_details = PdfParseDetails()

    def parse(self, path: Path | str) -> DocumentModel:
        path = Path(path)
        try:
            return self._parse(path)
        except DocumentParseError:
            raise
        except Exception as exc:
            raise DocumentParseError(
                f"PDFファイルを解析できません(破損の可能性): {path}: {exc}"
            ) from exc

    # ------------------------------------------------------------------
    def _open_reader(self, path: Path):
        """Open with pypdf, trying an empty-password decrypt (Req 6.8)."""
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:
                ok = 0
            if not ok:
                raise DocumentParseError(
                    f"パスワード保護されたPDFは変換できません: {path}"
                    " (reason=password_protected)"
                )
        return reader

    def _bookmarks(self, reader) -> dict[int, list[tuple[int, str]]]:
        try:
            outline = reader.outline
        except Exception:
            return {}
        flat = flatten_outline(outline or [], reader.get_destination_page_number)
        by_page: dict[int, list[tuple[int, str]]] = {}
        for page, level, title in flat:
            by_page.setdefault(page, []).append((level, title))
        return by_page

    # ------------------------------------------------------------------
    def _parse(self, path: Path) -> DocumentModel:
        import pdfplumber

        reader = self._open_reader(path)
        bookmarks = self._bookmarks(reader)
        details = PdfParseDetails()
        warnings: list[Warning] = []

        with pdfplumber.open(str(path), password="") as pdf:
            total = len(pdf.pages)

            # Pass 1: only what needs the whole document (font sizes, header/footer lines).
            levels: dict[float, int] = {}
            excluded: dict[int, set[int]] = {}
            if not bookmarks or self.exclude_headers_footers:
                sizes: Counter[float] = Counter()
                page_lines: list[list[LineItem]] = []
                heights: list[float] = []
                for idx in range(total):
                    page = pdf.pages[idx]
                    heights.append(float(page.height))
                    lines = self._lines(page) if self._has_text(page) else []
                    for ln in lines:
                        sizes[ln["size"]] += len(ln["text"])
                    page_lines.append(
                        [LineItem(ln["text"], ln["top"], ln["bottom"]) for ln in lines]
                        if self.exclude_headers_footers
                        else []
                    )
                    self._release(page)
                if not bookmarks:
                    levels = quantize_heading_levels(list(sizes.items()))
                if self.exclude_headers_footers:
                    hf = detect_headers_footers(page_lines, heights)
                    excluded = hf.excluded
                    details.exclusions = hf.records
                del page_lines

            # Pass 2: build one section per page.
            sections: list[Section] = []
            figures: list[ImageRef] = []
            for idx in range(total):
                page = pdf.pages[idx]
                section = self._page_section(
                    page, idx, levels, bookmarks.get(idx, []), excluded.get(idx, set()),
                    figures, details, warnings,
                )
                sections.append(section)
                self._release(page)

            info = pdf.metadata or {}

        if total > 0 and len(details.scanned_pages) == total:
            details.all_pages_scanned = True
            warnings.append(Warning("全ページにテキストレイヤがないため、全ページをScanned_Pageとして扱います"))

        meta = DocumentMetadata(
            source_filename=path.name,
            source_format="pdf",
            converted_at=datetime.now(timezone.utc),
            tool_version=__version__,
            total_pages=total,
        )
        if info.get("Title"):
            meta.title = str(info["Title"])
        if info.get("Author"):
            meta.author = str(info["Author"])
        if info.get("ModDate"):
            meta.modified_at = str(info["ModDate"])

        self.last_details = details
        return DocumentModel(
            source_path=path,
            source_format="pdf",
            metadata=meta,
            sections=sections,
            figures=figures,
            warnings=warnings,
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _release(page) -> None:
        flush = getattr(page, "flush_cache", None)
        if callable(flush):
            flush()

    @staticmethod
    def _render_region(page, box: BBox) -> bytes | None:
        """Render a page region to PNG bytes; None when it cannot be rendered."""
        try:
            px0, ptop, px1, pbottom = (float(v) for v in page.bbox)
            x0, top = max(box[0], px0), max(box[1], ptop)
            x1, bottom = min(box[2], px1), min(box[3], pbottom)
            if x1 <= x0 or bottom <= top:
                return None
            image = page.crop((x0, top, x1, bottom)).to_image(resolution=OCR_RENDER_DPI).original
            out = io.BytesIO()
            image.save(out, format="PNG")
            return out.getvalue()
        except Exception:
            return None

    @staticmethod
    def _has_text(page) -> bool:
        """Text layer present iff extract_text() yields >= 1 character (Req 7.2)."""
        text = page.extract_text()
        return bool(text) and len(text) >= 1

    @staticmethod
    def _lines(page) -> list[dict]:
        """Text lines with geometry. strip=False keeps every character."""
        raw = page.extract_text_lines(strip=False, return_chars=True)
        lines = []
        for ln in raw:
            text = ln["text"]
            if text == "":
                continue
            lines.append(
                {
                    "text": text,
                    "x0": float(ln["x0"]),
                    "x1": float(ln["x1"]),
                    "top": float(ln["top"]),
                    "bottom": float(ln["bottom"]),
                    "size": _line_size(ln.get("chars", [])),
                }
            )
        return lines

    # ------------------------------------------------------------------
    def _page_section(
        self,
        page,
        idx: int,
        levels: dict[float, int],
        marks: list[tuple[int, str]],
        excluded: set[int],
        figures: list[ImageRef],
        details: PdfParseDetails,
        warnings: list[Warning],
    ) -> Section:
        number = idx + 1
        label = f"page {number}"
        blocks: list[Block] = [PageBreakMarker(page_number=number)]
        section = Section(position_label=label, blocks=blocks)

        if not self._has_text(page):
            details.scanned_pages.append(number)
            blocks.extend(self._scanned_blocks(page, number, label, warnings))
            return section

        lines = self._lines(page)
        tables = page.find_tables()
        table_boxes: list[BBox] = [tuple(map(float, t.bbox)) for t in tables]  # type: ignore[misc]

        items: list[TextItem] = []
        payload: dict[int, Any] = {}

        def add(item: TextItem, data: Any) -> None:
            items.append(item)
            payload[id(item)] = data

        text_lines: list[dict] = []
        for n, ln in enumerate(lines):
            if n in excluded:
                continue
            cy = (ln["top"] + ln["bottom"]) / 2
            cx = (ln["x0"] + ln["x1"]) / 2
            if any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in table_boxes):
                continue
            text_lines.append(ln)

        line_items = [
            TextItem(ln["text"], ln["x0"], ln["x1"], ln["top"], ln["bottom"], ln["size"])
            for ln in text_lines
        ]
        pairs, unpaired = pair_bullet_markers(line_items)
        paired_markers = {m for m, _ in pairs}
        paired_bodies = {b: m for m, b in pairs}
        unpaired_set = set(unpaired)
        for n, ln in enumerate(text_lines):
            if n in paired_markers:
                continue
            if n in paired_bodies:
                mk = text_lines[paired_bodies[n]]
                merged = TextItem(
                    ln["text"],
                    min(mk["x0"], ln["x0"]),
                    ln["x1"],
                    min(mk["top"], ln["top"]),
                    max(mk["bottom"], ln["bottom"]),
                    ln["size"],
                )
                add(merged, ("bullet", ln))
            elif n in unpaired_set:
                add(line_items[n], ("marker", ln))
                warnings.append(
                    Warning(f"箇条書きの記号に対応する本文が見つかりません: 「{ln['text'].strip()}」", label)
                )
            else:
                add(line_items[n], ("line", ln))

        for tbl, box in zip(tables, table_boxes):
            rows = tbl.extract()
            if rows:
                add(TextItem("", box[0], box[2], box[1], box[3]), ("table", rows))

        image_boxes: list[BBox] = []
        for img in page.images:
            box = (float(img["x0"]), float(img["top"]), float(img["x1"]), float(img["bottom"]))
            image_boxes.append(box)
        drawings: list[BBox] = []
        for obj in list(page.rects) + list(page.lines) + list(page.curves):
            drawings.append((float(obj["x0"]), float(obj["top"]), float(obj["x1"]), float(obj["bottom"])))
        vector_boxes = vector_figure_boxes(
            drawings, table_boxes + image_boxes, (float(page.width), float(page.height))
        )
        skipped = dict(
            select_raster_figures(image_boxes, (float(page.width), float(page.height)), vector_boxes)
        )
        figure_boxes = [(b, "image", skipped.get(i)) for i, b in enumerate(image_boxes)] + [
            (b, "vector", None) for b in vector_boxes
        ]
        for order, (box, kind, rule) in enumerate(
            sorted(figure_boxes, key=lambda t: (t[0][1], t[0][0])), 1
        ):
            if rule is not None:
                warnings.append(
                    Warning(
                        f"背景または下敷きの画像を図から除外しました "
                        f"(p{number:03d}-{order:03d}, 規則: {rule}, "
                        f"範囲: x {box[0]:.1f}..{box[2]:.1f}, y {box[1]:.1f}..{box[3]:.1f})",
                        label,
                    )
                )
                continue
            ref = ImageRef(
                figure_id=f"p{number:03d}-{order:03d}",
                alt_text="",
                relative_path="",
                caption=None,
                context_before=None,
                context_after=None,
                position=FigurePosition(container=label, order_in_container=order),
                bbox=box,
                kind=kind,
            )
            if kind == "image":
                data = self._render_region(page, box)
                if data is not None:
                    ref.image_bytes = data
                    ref.source_ext = "png"
            figures.append(ref)
            add(TextItem("", box[0], box[2], box[1], box[3]), ("figure", ref))

        pending = list(marks)
        body: list[ParaLine] = []

        def flush_body() -> None:
            for group in join_paragraph_lines(body):
                text = join_line_texts([body[i].text for i in group])
                blocks.append(Paragraph(runs=[TextRun(text=text)]))
            body.clear()

        for item in sort_with_columns(items):
            kind, data = payload[id(item)]
            if kind == "table":
                flush_body()
                cells = normalize_table_rows(data)
                blocks.append(Table(rows=cells))
            elif kind == "figure":
                flush_body()
                blocks.append(data)
            elif kind == "bullet":
                flush_body()
                blocks.append(ListItem(level=0, ordered=False, runs=[TextRun(text=data["text"])]))
            else:
                text = data["text"]
                level = None
                if kind != "marker":
                    level = self._bookmark_level(text, pending)
                    if level is None and not marks:
                        level = heading_level_for(data["size"], levels)
                if level is not None:
                    flush_body()
                    blocks.append(Heading(level=min(level, MAX_HEADING_LEVEL), text=text))
                else:
                    body.append(
                        ParaLine(text, data["x0"], data["x1"], data["top"], data["bottom"], data["size"])
                    )
        flush_body()
        for level, title in pending:
            warnings.append(Warning(f"しおり「{title}」に対応する本文行が見つかりません", label))
        return section

    @staticmethod
    def _bookmark_level(text: str, pending: list[tuple[int, str]]) -> int | None:
        key = _key(text)
        if not key:
            return None
        for n, (level, title) in enumerate(pending):
            if _key(title) == key:
                del pending[n]
                return level
        return None

    # ------------------------------------------------------------------
    def _scanned_blocks(
        self, page, number: int, label: str, warnings: list[Warning]
    ) -> list[Block]:
        """Hand a Scanned_Page to the OCR integration (task 9.2), else a placeholder."""
        if self.scanned_page_hook is not None:
            ctx = ScannedPageContext(
                page_number=number,
                render_image=lambda dpi=OCR_RENDER_DPI, _p=page: _p.to_image(resolution=dpi).original,
                width=float(page.width),
                height=float(page.height),
            )
            try:
                blocks = self.scanned_page_hook(ctx)
            except Exception as exc:
                warnings.append(Warning(f"OCR処理に失敗しました: {exc}", label))
                blocks = None
            if blocks is not None:
                return list(blocks)
        else:
            warnings.append(Warning("テキストレイヤがないScanned_Pageです(OCR未適用)", label))
        return [
            Placeholder(
                reason_category="other",
                location=label,
                description="テキストレイヤのないページ(OCR未適用)",
            )
        ]


def parse_pdf(
    path: Path | str,
    exclude_headers_footers: bool = False,
    scanned_page_hook: ScannedPageHook | None = None,
) -> DocumentModel:
    return PdfParser(exclude_headers_footers, scanned_page_hook).parse(path)
