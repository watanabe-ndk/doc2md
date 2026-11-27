"""Intermediate representation and report data models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal, Union


@dataclass
class TextRun:
    text: str
    bold: bool = False
    italic: bool = False
    link_url: str | None = None


@dataclass
class Heading:
    level: int  # 1-6
    text: str
    original_level: int | None = None  # set only when level was saturated (e.g. 7 -> 6)


@dataclass
class Paragraph:
    runs: list[TextRun]


@dataclass
class ListItem:
    level: int  # 0-8
    ordered: bool
    runs: list[TextRun]


@dataclass
class Cell:
    text: str
    colspan: int = 1
    rowspan: int = 1
    is_merge_origin: bool = True


@dataclass
class Table:
    rows: list[list[Cell]]
    is_html_required: bool = False


@dataclass
class FigurePosition:
    container: str
    order_in_container: int


@dataclass
class ImageRef:
    figure_id: str
    alt_text: str
    relative_path: str
    caption: str | None
    context_before: str | None
    context_after: str | None
    position: FigurePosition
    # Raw data collected by parsers; saving is done by the figure pipeline.
    # image_bytes is None for graphics (shapes/charts) that need rendering.
    image_bytes: bytes | None = None
    source_ext: str | None = None
    # PDF only: (x0, top, x1, bottom) in page points, top-left origin, so the
    # figure pipeline can crop/render the region (Req 8.5).
    bbox: tuple[float, float, float, float] | None = None
    # PDF only: "image" for embedded raster images, "vector" for drawings.
    kind: str | None = None
    # Parsers set the same group_id on parts of one grouped figure (Req 8.6).
    group_id: str | None = None


@dataclass
class Footnote:
    ref_id: str
    text: str


@dataclass
class PageBreakMarker:
    page_number: int | None = None


@dataclass
class Section:
    position_label: str
    blocks: list[Block] = field(default_factory=list)


@dataclass
class DocumentMetadata:
    source_filename: str
    source_format: str
    converted_at: datetime
    tool_version: str
    sheet_names: list[str] | None = None
    total_pages: int | None = None
    title: str | None = None
    author: str | None = None
    modified_at: str | None = None
    ocr_used: bool = False
    ocr_languages: list[str] = field(default_factory=list)
    ocr_fidelity_disclaimer: bool = False
    vision_model: str | None = None


@dataclass
class CharConfidence:
    text_excerpt: str
    confidence: float  # 0.0 - 1.0
    below_threshold: bool
    excluded: bool = False


@dataclass
class OcrExcludedRun:
    before_line_index: int  # index among the lines kept in the body
    line_count: int


@dataclass
class OcrTextBlock:
    page_number: int
    language: str
    text: str
    char_confidences: list[CharConfidence]
    source_page_image_relative_path: str
    excluded_runs: list[OcrExcludedRun] = field(default_factory=list)
    exclude_threshold: float | None = None


@dataclass
class Placeholder:
    reason_category: Literal["figure_extraction_failed", "text_unrenderable", "other"]
    location: str
    description: str


@dataclass
class VisionDescription:
    """Auto-generated figure description from the local vision model (Req 10.3, 10.4)."""

    figure_id: str
    text: str
    model: str | None = None


@dataclass
class ShapeText:
    """Text inside a drawing shape or text box.

    ``range`` is the A1-style anchor range (xlsx only); None for docx.
    """

    name: str
    paragraphs: list[str]
    range: str | None = None


@dataclass
class ShapeRelation:
    """Relation between two shapes (connector or block arrow).

    ``None`` for source/target means unknown.
    """

    source: str | None
    target: str | None
    direction: Literal["→", "↔"]


Block = Union[
    Heading,
    Paragraph,
    ListItem,
    Table,
    ImageRef,
    Footnote,
    PageBreakMarker,
    OcrTextBlock,
    Placeholder,
    VisionDescription,
    ShapeText,
    ShapeRelation,
]


@dataclass
class ExclusionRecord:
    category: Literal[
        "hidden_sheet", "empty_row", "empty_column", "header", "footer", "failed_figure_caption"
    ]
    excerpt: str | None
    location: str
    occurrence: int = 0  # failed_figure_caption only: same-text paragraphs before the figure


@dataclass
class Warning:
    """A non-fatal conversion warning attached to a DocumentModel."""

    message: str
    location: str | None = None


# Figures are represented in the document by ImageRef.
FigureRef = ImageRef


@dataclass
class DocumentModel:
    source_path: Path
    source_format: Literal["docx", "xlsx", "pdf"]
    metadata: DocumentMetadata
    sections: list[Section] = field(default_factory=list)
    figures: list[FigureRef] = field(default_factory=list)
    warnings: list[Warning] = field(default_factory=list)
    # Collected by parsers for the Conversion_Report (Req 4.2, 4.7, 5.5, 5.6).
    exclusions: list[ExclusionRecord] = field(default_factory=list)
    grid_sheets: list[GridSheetRecord] = field(default_factory=list)


@dataclass
class FidelityDiff:
    kind: Literal["missing", "extra", "mismatch"]
    location: str
    expected_excerpt: str
    actual_excerpt: str


@dataclass
class ReportEntry:
    message: str
    sheet_name: str | None = None
    page_number: int | None = None


@dataclass
class FidelityReportEntry:
    diffs: list[FidelityDiff]
    excluded_ranges: list[str]
    strict_mode_applied: bool = False


@dataclass
class FigureSizeRecord:
    """Measured pixel size of an extracted figure (Req 8.14)."""

    figure_id: str
    width: int
    height: int


@dataclass
class GridSheetRecord:
    """Grid_Sheet decision recorded in the report (Req 5.5, 5.6)."""

    sheet_name: str
    is_grid: bool
    auto_result: bool
    mode: str
    override_applied: bool
    column_count: int
    narrow_column_count: int
    width_threshold: float
    min_columns: int
    narrow_ratio: float


@dataclass
class OcrReportRecord:
    """OCR run recorded in the report (Req 16.14, 16.15)."""

    page_number: int
    language: str
    confidences: list[CharConfidence] = field(default_factory=list)
    excluded_from_fidelity_check: bool = True


@dataclass
class FileResult:
    source_path: str
    status: Literal["success", "failed"]
    warnings: list[ReportEntry] = field(default_factory=list)
    errors: list[ReportEntry] = field(default_factory=list)
    pages_processed: int | None = None
    sheets_processed: int | None = None
    figures_extracted: int = 0
    fidelity: FidelityReportEntry | None = None
    exclusions: list[ExclusionRecord] = field(default_factory=list)
    figure_sizes: list[FigureSizeRecord] = field(default_factory=list)
    grid_sheets: list[GridSheetRecord] = field(default_factory=list)
    ocr: list[OcrReportRecord] = field(default_factory=list)
