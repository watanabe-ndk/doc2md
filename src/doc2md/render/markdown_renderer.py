"""DocumentModel -> Markdown renderer.

Rules (Req 2.15, 16.3, 16.7):
- Output is deterministic: only ordered lists are iterated, no clocks, no random IDs.
- Body text is never altered. No strip/lower/upper/normalize/width conversion is
  applied to body text. Only Converter_Notation (markers, escapes, metadata
  comments) is added, in forms that ``strip_converter_notation`` recognizes:
  one-line HTML comments, ``> [...]`` placeholder lines, image references,
  table rows with ``escape_for_table_cell``.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from typing import Any

from doc2md.fidelity.notation import escape_for_table_cell
from doc2md.model import (
    Block,
    Cell,
    DocumentModel,
    Footnote,
    Heading,
    ImageRef,
    ListItem,
    OcrTextBlock,
    PageBreakMarker,
    Paragraph,
    Placeholder,
    Section,
    ShapeRelation,
    ShapeText,
    Table,
    TextRun,
    VisionDescription,
)
from doc2md.render import front_matter

MAX_HEADING_LEVEL = 6
MAX_LIST_LEVEL = 8  # 0-8 => 9 levels
LIST_INDENT = "   "  # 3 spaces: valid nesting under both "- " and "1. "
CONTEXT_MAX_CHARS = 500

_PLACEHOLDER_LABELS = {
    "figure_extraction_failed": "Figure抽出失敗",
    "text_unrenderable": "テキスト出力不可",
    "other": "出力不可",
}


@dataclass(frozen=True)
class RenderOptions:
    include_front_matter: bool = True


# --- helpers ---------------------------------------------------------------


def _comment(key: str, value: Any) -> str:
    """One-line HTML comment ``<!-- key: <json> -->``.

    JSON keeps the comment on one line; "--" is written as unicode escapes so the
    comment can never be terminated early. The value stays valid JSON.
    """
    payload = json.dumps(value, ensure_ascii=False, separators=(", ", ": "))
    payload = payload.replace("--", "\\u002d\\u002d")
    return f"<!-- {key}: {payload} -->"


def _url(url: str) -> str:
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def _split_ws(text: str) -> tuple[str, str, str]:
    """Split into (leading whitespace, core, trailing whitespace) by index.

    Done without str.strip so no body character is ever dropped; the whitespace
    is only moved outside emphasis markers.
    """
    start = 0
    end = len(text)
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return text[:start], text[start:end], text[end:]


def _render_run(run: TextRun) -> str:
    text = run.text
    if text == "":
        return ""
    lead, core, trail = _split_ws(text)
    if core == "":
        return text
    if run.bold and run.italic:
        core = f"***{core}***"
    elif run.bold:
        core = f"**{core}**"
    elif run.italic:
        core = f"*{core}*"
    if run.link_url is not None:
        core = f"[{core}]({_url(run.link_url)})"
    return f"{lead}{core}{trail}"


def _render_runs(runs: list[TextRun]) -> str:
    return "".join(_render_run(r) for r in runs)


def _one_line(text: str) -> str:
    """Make metadata text single-line (metadata only, never body text)."""
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


# --- block renderers -------------------------------------------------------


def _render_heading(block: Heading) -> list[str]:
    lines: list[str] = []
    level = block.level if block.level >= 1 else 1
    if level > MAX_HEADING_LEVEL:
        lines.append(_comment("original-heading-level", level))
        level = MAX_HEADING_LEVEL
    lines.append(f"{'#' * level} {block.text}")
    return lines


def _render_list_item(block: ListItem) -> str:
    level = min(max(block.level, 0), MAX_LIST_LEVEL)
    marker = "1. " if block.ordered else "- "
    return f"{LIST_INDENT * level}{marker}{_render_runs(block.runs)}"


def _needs_html(table: Table) -> bool:
    if table.is_html_required:
        return True
    if not table.rows:
        return False
    width = len(table.rows[0])
    return any(len(row) != width for row in table.rows)


def _render_grid_table(rows: list[list[Cell]]) -> list[str]:
    lines: list[str] = []
    width = len(rows[0])
    for idx, row in enumerate(rows):
        lines.append("| " + " | ".join(escape_for_table_cell(c.text) for c in row) + " |")
        if idx == 0:
            lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
    return lines


def _render_html_table(rows: list[list[Cell]]) -> list[str]:
    lines = ["<table>"]
    for idx, row in enumerate(rows):
        tag = "th" if idx == 0 else "td"
        lines.append("<tr>")
        for cell in row:
            if not cell.is_merge_origin:
                continue  # covered by a span from its origin cell
            attrs = ""
            if cell.colspan > 1:
                attrs += f' colspan="{cell.colspan}"'
            if cell.rowspan > 1:
                attrs += f' rowspan="{cell.rowspan}"'
            body = html.escape(cell.text, quote=False).replace("\n", "<br>")
            lines.append(f"<{tag}{attrs}>{body}</{tag}>")
        lines.append("</tr>")
    lines.append("</table>")
    return lines


def _render_table(block: Table) -> list[str]:
    if not block.rows or all(len(r) == 0 for r in block.rows):
        return []
    if _needs_html(block):
        return _render_html_table(block.rows)
    return _render_grid_table(block.rows)


def _render_image(block: ImageRef) -> list[str]:
    pos = block.position
    fallback_alt = f"{pos.container}-{pos.order_in_container:03d}"
    alt = block.caption if block.caption else fallback_alt
    alt = _one_line(alt).replace("[", "(").replace("]", ")")
    lines = [
        _comment("figure-id", block.figure_id),
        _comment(
            "figure-position",
            {"container": pos.container, "order": pos.order_in_container},
        ),
    ]
    if block.context_before is not None:
        lines.append(_comment("figure-context-before", block.context_before[:CONTEXT_MAX_CHARS]))
    if block.context_after is not None:
        lines.append(_comment("figure-context-after", block.context_after[:CONTEXT_MAX_CHARS]))
    lines.append(f"![{alt}]({_url(block.relative_path)})")
    if block.caption:
        lines.append("")
        lines.append(block.caption)
    return lines


def _render_footnote(block: Footnote) -> list[str]:
    return [f"[^{block.ref_id}]: {block.text}"]


def _render_page_break(block: PageBreakMarker) -> list[str]:
    if block.page_number is None:
        return ["<!-- page-break -->"]
    return [f"<!-- page: {block.page_number} -->"]


def _render_placeholder(block: Placeholder) -> list[str]:
    label = _PLACEHOLDER_LABELS.get(block.reason_category, _PLACEHOLDER_LABELS["other"])
    detail = _one_line(f"{block.location} / {block.description}")
    return [f"> [{label}: {detail}]"]


_OCR_EXCLUDED_NOTE = "(図内の文字は判読できないため省略しました。ページ画像を参照してください)"


def _render_ocr(block: OcrTextBlock) -> list[str]:
    lines = [
        f"![page {block.page_number}]({_url(block.source_page_image_relative_path)})",
        _comment(
            "ocr-text",
            {
                "origin": "ocr",
                "page": block.page_number,
                "language": block.language,
                "source_page_image": block.source_page_image_relative_path,
            },
        )
    ]
    for conf in block.char_confidences:
        if conf.below_threshold and not conf.excluded:
            lines.append(
                _comment(
                    "ocr-low-confidence",
                    {"text": conf.text_excerpt, "confidence": conf.confidence},
                )
            )
    if not block.excluded_runs:
        lines.append(block.text)
    else:
        kept = [c.text_excerpt for c in block.char_confidences if not c.excluded]
        runs = {r.before_line_index: r for r in block.excluded_runs}
        for idx in range(len(kept) + 1):
            run = runs.get(idx)
            if run is not None:
                lines.append(
                    _comment(
                        "ocr-excluded",
                        {
                            "page": block.page_number,
                            "lines": run.line_count,
                            "reason": "low_confidence",
                            "threshold": block.exclude_threshold,
                        },
                    )
                )
                lines.append(_OCR_EXCLUDED_NOTE)
            if idx < len(kept):
                lines.append(kept[idx])
    lines.append(_comment("ocr-text-end", block.page_number))
    return lines


def _render_vision(block: VisionDescription) -> list[str]:
    lines = [
        _comment(
            "auto-generated",
            {"kind": "vision-description", "figure_id": block.figure_id, "model": block.model},
        )
    ]
    for text_line in block.text.split("\n"):
        lines.append(f"> {text_line}")
    lines.append(_comment("auto-generated-end", block.figure_id))
    return lines


def _render_shape_text(block: ShapeText) -> list[str]:
    lines: list[str] = []
    meta: dict[str, str] = {}
    if block.range is not None:
        meta["range"] = block.range
    if block.name:
        meta["name"] = block.name
    if meta:
        lines.append(_comment("shape", meta))
    lines.extend(block.paragraphs)
    return lines


def _render_shape_relation(block: ShapeRelation) -> list[str]:
    src = _one_line(block.source) if block.source is not None else "不明"
    dst = _one_line(block.target) if block.target is not None else "不明"
    return [f"> [図形の関係: {src} {block.direction} {dst}]"]


def _render_block(block: Block) -> list[str]:
    if isinstance(block, ShapeText):
        return _render_shape_text(block)
    if isinstance(block, ShapeRelation):
        return _render_shape_relation(block)
    if isinstance(block, Heading):
        return _render_heading(block)
    if isinstance(block, Paragraph):
        return [_render_runs(block.runs)]
    if isinstance(block, ListItem):
        return [_render_list_item(block)]
    if isinstance(block, Table):
        return _render_table(block)
    if isinstance(block, ImageRef):
        return _render_image(block)
    if isinstance(block, Footnote):
        return _render_footnote(block)
    if isinstance(block, PageBreakMarker):
        return _render_page_break(block)
    if isinstance(block, OcrTextBlock):
        return _render_ocr(block)
    if isinstance(block, Placeholder):
        return _render_placeholder(block)
    if isinstance(block, VisionDescription):
        return _render_vision(block)
    raise TypeError(f"Unsupported block type: {type(block).__name__}")


def _position_comment(section: Section, source_format: str) -> str:
    label = section.position_label
    if source_format == "xlsx":
        return _comment("sheet", label)
    if source_format == "pdf" and label.startswith("page "):
        num = label[len("page ") :]
        if num.isdigit():
            return f"<!-- page: {int(num)} -->"
    return _comment("section", label)


def _render_section(section: Section, source_format: str) -> list[list[str]]:
    """Return chunks (each a list of lines). Chunks are separated by a blank line,
    except consecutive list items which stay adjacent."""
    chunks: list[list[str]] = []
    first = section.blocks[0] if section.blocks else None
    if not (isinstance(first, PageBreakMarker) and first.page_number is not None):
        chunks.append([_position_comment(section, source_format)])

    prev_is_list = False
    for block in section.blocks:
        lines = _render_block(block)
        if not lines:
            continue
        is_list = isinstance(block, ListItem)
        if is_list and prev_is_list:
            chunks[-1].extend(lines)
        else:
            chunks.append(list(lines))
        prev_is_list = is_list
    return chunks


def render(model: DocumentModel, options: RenderOptions | None = None) -> str:
    """Render the DocumentModel to a Markdown string (UTF-8, LF, trailing newline)."""
    opts = options if options is not None else RenderOptions()
    chunks: list[list[str]] = []
    for section in model.sections:
        chunks.extend(_render_section(section, model.source_format))

    body = "\n\n".join("\n".join(chunk) for chunk in chunks)
    parts: list[str] = []
    if opts.include_front_matter:
        parts.append(front_matter.build(model.metadata))
        if body:
            parts.append("\n")
    if body:
        parts.append(body)
        parts.append("\n")
    return "".join(parts)
