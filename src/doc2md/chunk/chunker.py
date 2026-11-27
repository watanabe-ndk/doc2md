"""Chunker: split rendered Markdown into AI-context sized files (Req 12).

Splitting priority (Req 12.4-12.6): heading sections, then paragraph (block)
boundaries, then sentence ends (``。`` ``.`` ``!`` ``?``), then any position
that keeps the piece within the maximum size.

Guarantees:
- Lossless: the ``body`` of all chunks joined in order equals the original body
  (the Markdown after the Front Matter and its one separating blank line),
  except for the table header/separator rows duplicated into continuation
  fragments (Req 12.8, 12.12). No body text is stripped or normalized.
- Deterministic: no clocks, randomness or dict-order dependence (Req 12.15).
- Image references use the same relative paths in every chunk. Chunk files must
  be written to the same directory as the parent Markdown file, next to
  ``assets/`` (Req 12.16).
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any, Callable

from doc2md.config import Config
from doc2md.errors import ChunkSizeInvalidError, ChunkWriteError
from doc2md.model import DocumentModel, ImageRef, Warning
from doc2md.render import front_matter

SENTENCE_END_CHARS = "。.!?"

_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f"
# Token estimate (no external tokenizer): each CJK character is one token, runs of
# other letters/digits are one token, each remaining symbol is one token.
_TOKEN_RE = re.compile(rf"[{_CJK}]|(?:(?![{_CJK}])[^\W_])+|[^\w\s]|_")

_HEADING_RE = re.compile(r"#{1,6} ")
_LEVEL_COMMENT_PREFIX = "<!-- original-heading-level:"
_FIGURE_PREFIX = "<!-- figure-id: "
_FIGURE_ID_RE = re.compile(r'<!-- figure-id: (".*") -->')
_IMAGE_RE = re.compile(r"!\[.*\]\(.*\)\r?\n?")
_TABLE_SEP_RE = re.compile(r"\|(?:\s*:?-+:?\s*\|)+\s*")
_MARKER_LINE_RE = re.compile(r"<!-- (?:sheet|page|section|page-break)(?:: .*)? -->\r?\n?")
_POS_RE = re.compile(
    r'^<!-- (?:(?P<named>sheet|section): (?P<name>".*")|page: (?P<page>\d+)) -->\r?$',
    re.MULTILINE,
)
_FM_END_RE = re.compile(r"\n---[ \t]*(?:\r?\n|$)")


@dataclass(frozen=True)
class ChunkFile:
    filename: str
    index: int  # 1-based
    total: int
    body: str  # chunk body, without Front Matter (includes duplicated table headers)
    content: str  # full file content: Front Matter + blank line + body
    position: dict[str, Any] = field(default_factory=dict)


# --- validation --------------------------------------------------------------


def validate_chunk_size(value: Any) -> int:
    """Return the size if it is an int >= 1, otherwise raise ChunkSizeInvalidError."""
    if value is None:
        raise ChunkSizeInvalidError("最大サイズが指定されていません。1以上の整数を指定してください")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ChunkSizeInvalidError(f"最大サイズは1以上の整数で指定してください(指定値: {value!r})")
    if value < 1:
        raise ChunkSizeInvalidError(f"最大サイズは1以上の整数で指定してください(指定値: {value!r})")
    return value


def _sizer(unit: Any) -> Callable[[str], int]:
    if unit == "chars":
        return len
    if unit == "tokens":
        return lambda s: len(_TOKEN_RE.findall(s))
    raise ChunkSizeInvalidError(f"分割単位は chars または tokens を指定してください(指定値: {unit!r})")


# --- front matter split ------------------------------------------------------


def _split_body(markdown: str) -> str:
    """Return the body: text after the Front Matter block and its blank line."""
    if not markdown.startswith("---\n"):
        return markdown
    m = _FM_END_RE.search(markdown, 3)
    if m is None:
        return markdown
    body = markdown[m.end() :]
    if body.startswith("\n"):
        body = body[1:]
    return body


# --- block parsing -----------------------------------------------------------


@dataclass
class _Block:
    kind: str  # heading | marker | figure | table | html_table | para
    text: str
    lead: str = ""  # leading blank lines (first block only), part of ``text``
    header: str = ""  # table: header + separator rows
    rows: list[str] = field(default_factory=list)  # table: row lines
    tail: str = ""  # table: trailing blank lines
    label: str = ""  # figure id for warnings


def _split_lines(text: str) -> list[str]:
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def _is_blank(line: str) -> bool:
    return line in ("\n", "\r\n")


def _is_heading_start(lines: list[str], i: int) -> int:
    """Return the number of lines of a heading block starting at ``i`` (0 if none)."""
    line = lines[i]
    if _HEADING_RE.match(line):
        return 1
    if line.startswith(_LEVEL_COMMENT_PREFIX) and i + 1 < len(lines) and _HEADING_RE.match(lines[i + 1]):
        return 2
    return 0


def _is_table_start(lines: list[str], i: int) -> bool:
    return (
        lines[i].startswith("|")
        and i + 1 < len(lines)
        and _TABLE_SEP_RE.fullmatch(lines[i + 1].rstrip("\r\n")) is not None
    )


def _is_structure_start(lines: list[str], i: int) -> bool:
    line = lines[i]
    return (
        _is_heading_start(lines, i) > 0
        or line.startswith(_FIGURE_PREFIX)
        or line.startswith("<table>")
        or _is_table_start(lines, i)
    )


def _parse_figure(lines: list[str], starts: list[int], body: str, i: int, captions: dict[str, str]) -> tuple[int, str] | None:
    """Parse a figure unit at line ``i``. Return (end line index exclusive, figure id)."""
    m = _FIGURE_ID_RE.match(lines[i].rstrip("\r\n"))
    fig_id = ""
    if m:
        try:
            fig_id = json.loads(m.group(1))
        except ValueError:
            fig_id = ""
    j = i
    while j < len(lines) and lines[j].startswith("<!--"):
        j += 1
    if j >= len(lines) or not _IMAGE_RE.fullmatch(lines[j]):
        return None
    end_line = j + 1
    caption = captions.get(fig_id)
    if caption:
        image_end = starts[j] + len(lines[j])
        needle = "\n" + caption
        if body.startswith(needle, image_end):
            cap_end = image_end + len(needle)
            last = bisect_right(starts, cap_end - 1) - 1
            end_line = max(end_line, last + 1)
    return end_line, fig_id


def _parse_blocks(body: str, captions: dict[str, str]) -> list[_Block]:
    lines = _split_lines(body)
    n = len(lines)
    starts: list[int] = []
    pos = 0
    for line in lines:
        starts.append(pos)
        pos += len(line)

    blocks: list[_Block] = []
    i = 0
    while i < n:
        lead_begin = i
        while i < n and _is_blank(lines[i]):
            i += 1
        lead = "".join(lines[lead_begin:i])
        if i >= n:
            blocks.append(_Block("para", lead))
            break

        block = _Block("para", "")
        h = _is_heading_start(lines, i)
        if h:
            end = i + h
            block.kind = "heading"
        elif lines[i].startswith(_FIGURE_PREFIX) and (fig := _parse_figure(lines, starts, body, i, captions)):
            end, block.label = fig
            block.kind = "figure"
        elif lines[i].startswith("<table>"):
            end = i + 1
            while end < n and not lines[end - 1].startswith("</table>"):
                end += 1
            block.kind = "html_table"
        elif _is_table_start(lines, i):
            end = i + 2
            while end < n and lines[end].startswith("|"):
                end += 1
            block.kind = "table"
            block.header = "".join(lines[i : i + 2])
            block.rows = lines[i + 2 : end]
        else:
            end = i + 1
            while end < n and not _is_blank(lines[end]) and not _is_structure_start(lines, end):
                end += 1
            if end == i + 1 and _MARKER_LINE_RE.fullmatch(lines[i]):
                block.kind = "marker"
        content_end = end
        while end < n and _is_blank(lines[end]):
            end += 1
        if block.kind == "table":
            block.tail = "".join(lines[content_end:end])
        block.lead = lead
        block.text = lead + "".join(lines[i:end])
        blocks.append(block)
        i = end
    return blocks


def _group_sections(blocks: list[_Block]) -> list[list[_Block]]:
    """Group blocks into heading sections. Position markers directly before a
    heading belong to that heading's section."""
    sections: list[list[_Block]] = []
    cur: list[_Block] = []
    for b in blocks:
        if b.kind == "heading":
            markers: list[_Block] = []
            while cur and cur[-1].kind == "marker":
                markers.insert(0, cur.pop())
            if cur:
                sections.append(cur)
            cur = markers
        cur.append(b)
    if cur:
        sections.append(cur)
    return sections


# --- splitting ---------------------------------------------------------------


@dataclass
class _Piece:
    text: str  # original text (lossless part)
    size: int
    prefix: str = ""  # duplicated table header (not part of the original text)
    keep_with_next: bool = False
    break_before: bool = False
    break_after: bool = False


def _split_text(text: str, max_size: int, unit: str) -> list[str]:
    """Split at sentence ends, or at any position within the size limit."""
    sizer = _sizer(unit)
    cuts = [i + 1 for i, c in enumerate(text) if c in SENTENCE_END_CHARS]
    parts: list[str] = []
    start = 0
    while sizer(text[start:]) > max_size:
        cut = _best_cut(text, start, cuts, max_size, unit, sizer)
        parts.append(text[start:cut])
        start = cut
    parts.append(text[start:])
    return parts


def _best_cut(text: str, start: int, cuts: list[int], max_size: int, unit: str, sizer: Callable[[str], int]) -> int:
    first = bisect_right(cuts, start)
    if unit == "chars":
        limit = start + max_size
        idx = bisect_right(cuts, limit) - 1
        if idx >= first:
            return cuts[idx]
        return limit
    best = None
    for c in cuts[first:]:
        if sizer(text[start:c]) <= max_size:
            best = c
        else:
            break
    if best is not None:
        return best
    count = 0
    for m in _TOKEN_RE.finditer(text, start):
        count += 1
        if count == max_size:
            return m.end()
    return len(text)  # unreachable: remaining size exceeds max_size


def _split_table(block: _Block, max_size: int, sizer: Callable[[str], int], warn: Callable[[str], None]) -> list[_Piece]:
    header = block.header
    rows = list(block.rows)
    rows[-1] = rows[-1] + block.tail
    header_size = sizer(header)
    pieces: list[_Piece] = []
    cur_rows: list[str] = []
    acc = sizer(block.lead) + header_size
    first = True
    oversize_row = False

    def emit() -> None:
        nonlocal first
        text = "".join(cur_rows)
        if first:
            pieces.append(_Piece(block.lead + header + text, acc))
        else:
            pieces.append(_Piece(text, acc, prefix=header, break_before=True))
        first = False

    for row in rows:
        rs = sizer(row)
        if cur_rows and acc + rs > max_size:
            emit()
            cur_rows = []
            acc = header_size
        cur_rows.append(row)
        acc += rs
        if len(cur_rows) == 1 and acc > max_size:
            oversize_row = True
    emit()
    if oversize_row:
        warn("表のヘッダー行と1行の合計サイズが最大サイズを超えています。行の途中では分割せず、超過したまま出力します")
    return pieces


def _block_pieces(block: _Block, max_size: int, unit: str, sizer: Callable[[str], int], warn: Callable[[str], None]) -> list[_Piece]:
    size = sizer(block.text)
    if block.kind in ("figure", "html_table"):
        if size > max_size:
            if block.kind == "figure":
                warn(
                    f"画像参照・キャプション・Figure_Context の合計サイズ({size})が最大サイズ({max_size})を超えています。"
                    f"分割せず1つの Chunk に収めます(図: {block.label})"
                )
            else:
                warn(f"HTML表のサイズ({size})が最大サイズ({max_size})を超えています。分割せず1つの Chunk に収めます")
            return [_Piece(block.text, size, break_before=True, break_after=True)]
        return [_Piece(block.text, size)]
    keep = block.kind in ("heading", "marker")
    if size <= max_size:
        return [_Piece(block.text, size, keep_with_next=keep)]
    if block.kind == "table":
        if block.rows:
            return _split_table(block, max_size, sizer, warn)
        warn(f"表のサイズ({size})が最大サイズ({max_size})を超えています。分割せず1つの Chunk に収めます")
        return [_Piece(block.text, size, break_before=True, break_after=True)]
    return [_Piece(t, sizer(t)) for t in _split_text(block.text, max_size, unit)]


def _pack(pieces: list[_Piece], max_size: int) -> list[list[_Piece]]:
    chunks: list[list[_Piece]] = []
    cur: list[_Piece] = []
    cur_size = 0

    def flush() -> None:
        nonlocal cur, cur_size
        if cur:
            chunks.append(cur)
        cur, cur_size = [], 0

    for p in pieces:
        if cur and (p.break_before or cur_size + p.size > max_size):
            carry: list[_Piece] = []
            if not p.break_before:
                k = len(cur)
                while k > 0 and cur[k - 1].keep_with_next:
                    k -= 1
                carry = cur[k:]
                if sum(c.size for c in carry) + p.size > max_size:
                    carry = []
            if carry:
                cur = cur[: len(cur) - len(carry)]
            flush()
            cur = carry
            cur_size = sum(c.size for c in carry)
        cur.append(p)
        cur_size += p.size
        if p.break_after:
            flush()
    flush()
    return chunks


# --- position info -----------------------------------------------------------


def _scan_positions(bodies: list[str]) -> list[dict[str, Any]]:
    active: dict[str, Any] = {"sheet": None, "section": None, "page": None}
    result: list[dict[str, Any]] = []
    for body in bodies:
        found: list[tuple[int, str, Any]] = []
        for m in _POS_RE.finditer(body):
            if m.group("page") is not None:
                found.append((m.start(), "page", int(m.group("page"))))
            else:
                try:
                    value = json.loads(m.group("name"))
                except ValueError:
                    continue
                found.append((m.start(), m.group("named"), value))
        first_off = found[0][0] if found else len(body)
        include_active = not found or any(not ch.isspace() for ch in body[:first_off])
        values: dict[str, list[Any]] = {"sheet": [], "section": [], "page": []}
        for kind in values:
            if include_active and active[kind] is not None:
                values[kind].append(active[kind])
        for _, kind, value in found:
            values[kind].append(value)
            active[kind] = value
        pos: dict[str, Any] = {}
        pages = values["page"]
        if pages:
            pos["page_start"] = pages[0]
            pos["page_end"] = pages[-1]
        for key, kind in (("sheets", "sheet"), ("sections", "section")):
            uniq = list(dict.fromkeys(values[kind]))
            if uniq:
                pos[key] = uniq
        result.append(pos)
    return result


# --- public API --------------------------------------------------------------


def _parent_name(model: DocumentModel) -> str:
    name = PurePath(model.metadata.source_filename).stem
    return name if name else model.source_path.stem


def _captions(model: DocumentModel) -> dict[str, str]:
    caps: dict[str, str] = {}
    refs: list[ImageRef] = list(model.figures)
    for section in model.sections:
        refs.extend(b for b in section.blocks if isinstance(b, ImageRef))
    for ref in refs:
        if ref.caption:
            caps.setdefault(ref.figure_id, ref.caption)
    return caps


def chunk(
    markdown: str,
    model: DocumentModel,
    config: Config,
    warnings: list[Warning] | None = None,
) -> list[ChunkFile]:
    """Split ``markdown`` into chunks of at most ``config.chunk_size`` (chars or tokens).

    Raises ChunkSizeInvalidError (no output) when the size is not an int >= 1.
    Warnings (e.g. unsplittable figure units over the limit) are appended to
    ``warnings``, or to ``model.warnings`` when it is not given.
    """
    max_size = validate_chunk_size(config.chunk_size)
    sizer = _sizer(config.chunk_unit)
    unit = config.chunk_unit
    sink = model.warnings if warnings is None else warnings

    def warn(message: str) -> None:
        sink.append(Warning(message=message))

    body = _split_body(markdown)
    blocks = _parse_blocks(body, _captions(model))

    pieces: list[_Piece] = []
    for section in _group_sections(blocks):
        sec_size = sum(sizer(b.text) for b in section)
        if sec_size <= max_size:
            pieces.append(_Piece("".join(b.text for b in section), sec_size))
            continue
        sec_pieces: list[_Piece] = []
        for b in section:
            sec_pieces.extend(_block_pieces(b, max_size, unit, sizer, warn))
        if sec_pieces:
            sec_pieces[0].break_before = True
        pieces.extend(sec_pieces)

    groups = _pack(pieces, max_size) or [[]]
    bodies = ["".join(p.prefix + p.text for p in g) for g in groups]
    positions = _scan_positions(bodies)

    total = len(bodies)
    width = len(str(total))
    parent = _parent_name(model)
    result: list[ChunkFile] = []
    for idx, (text, pos) in enumerate(zip(bodies, positions), start=1):
        fm = front_matter.build(
            model.metadata,
            extra={"chunk_index": idx, "chunk_total": total, "chunk_position": pos},
        )
        result.append(
            ChunkFile(
                filename=f"{parent}-{idx:0{width}d}.md",
                index=idx,
                total=total,
                body=text,
                content=f"{fm}\n{text}",
                position=pos,
            )
        )
    return result


def _default_writer(path: Path, content: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)


def write_chunk_files(
    chunks: list[ChunkFile],
    output_dir: Path,
    writer: Callable[[Path, str], None] | None = None,
) -> list[Path]:
    """Write chunks as UTF-8 (no BOM). On failure, delete files created in this
    call and raise ChunkWriteError (Req 12.17)."""
    write = writer or _default_writer
    written: list[Path] = []
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        for c in chunks:
            path = output_dir / c.filename
            written.append(path)
            write(path, c.content)
    except Exception as exc:  # noqa: BLE001 - any write failure must clean up
        for path in written:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        raise ChunkWriteError(f"Chunk の書き込みに失敗しました: {exc}") from exc
    return written


def split_and_write(
    markdown: str,
    model: DocumentModel,
    config: Config,
    output_dir: Path,
    warnings: list[Warning] | None = None,
    writer: Callable[[Path, str], None] | None = None,
) -> list[Path]:
    """Write chunks to ``output_dir`` (the directory of the parent Markdown file).

    When splitting is not configured (``chunk_size`` is None) the Markdown is
    written unchanged as one file ``{parent}.md`` (Req 12.13).
    """
    if config.chunk_size is None:
        one = ChunkFile(
            filename=f"{_parent_name(model)}.md",
            index=1,
            total=1,
            body=_split_body(markdown),
            content=markdown,
        )
        return write_chunk_files([one], output_dir, writer)
    return write_chunk_files(chunk(markdown, model, config, warnings), output_dir, writer)
