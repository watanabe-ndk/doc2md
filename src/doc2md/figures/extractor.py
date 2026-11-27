"""Figure extraction: encode figures as images, dedupe, and name them.

Requirements: 8.1, 8.2, 8.5-8.7, 8.10-8.14.

``extract_figures`` mutates the ``DocumentModel`` in place:

* successful figures get ``relative_path`` set to ``assets/<name>``;
* figures that belong to one group are merged into a single image and only the
  first member stays in the model (Req 8.6);
* failed figures are removed from their section (no ``Placeholder`` and no
  restored caption paragraph); the failure and the caption are recorded only in
  the result (Req 8.11); processing continues with the remaining figures.

The function does not touch the disk. The caller writes ``result.files`` into
the Assets_Directory (see ``write_assets``).
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PIL import Image, UnidentifiedImageError

from doc2md.errors import FigureExtractionError
from doc2md.model import (
    DocumentModel,
    FigureRef,
    FigureSizeRecord,
    ExclusionRecord,
    Paragraph,
    ReportEntry,
)

ASSETS_DIR_NAME = "assets"
_EXT = {"png": "png", "jpeg": "jpg"}
_PIL_FORMAT = {"png": "PNG", "jpeg": "JPEG"}
_PAGE_RE = re.compile(r"^\s*page[\s_-]*(\d+)\s*$", re.IGNORECASE)
_UNSAFE_RE = re.compile(r'[\\/:*?"<>|\s\x00-\x1f]')


@dataclass
class FigureExtractionResult:
    """Outcome of ``extract_figures``."""

    files: dict[str, bytes] = field(default_factory=dict)  # file name -> bytes
    sizes: list[FigureSizeRecord] = field(default_factory=list)  # Req 8.14
    failures: list[ReportEntry] = field(default_factory=list)  # Req 8.11
    figures_extracted: int = 0  # figures (after merging) referencing a saved image
    # Captions of failed figures, removed from the Markdown (recorded for Fidelity).
    exclusions: list[ExclusionRecord] = field(default_factory=list)


def container_prefix(container: str) -> str:
    """File-name prefix for a figure container (page or sheet name)."""
    m = _PAGE_RE.match(container)
    if m:
        return f"p{int(m.group(1)):03d}"
    safe = _UNSAFE_RE.sub("_", container)
    return safe or "figure"


def _group_key(fig: FigureRef, serial: int) -> tuple:
    if fig.group_id:
        return ("group", fig.position.container, fig.group_id)
    if fig.caption:
        return ("caption", fig.position.container, fig.caption)
    return ("single", serial)


# Object reprs such as "<_io.BytesIO object at 0x...>" vary from run to run.
_MEMORY_ADDRESS_REPR = re.compile(r"<[^<>]*\bat 0x[0-9A-Fa-f]+>")


def _open(fig: FigureRef) -> Image.Image:
    if not fig.image_bytes:
        raise FigureExtractionError("画像データがありません(描画オブジェクトの画像化に未対応または失敗)")
    try:
        img = Image.open(io.BytesIO(fig.image_bytes))
        img.load()
    except UnidentifiedImageError as exc:
        raise FigureExtractionError(
            "画像を読み込めません: 画像形式を判別できません(データの破損または未対応の形式)"
        ) from exc
    except Exception as exc:  # Pillow raises many types for corrupt data
        detail = _MEMORY_ADDRESS_REPR.sub("<画像データ>", str(exc))
        raise FigureExtractionError(
            f"画像を読み込めません: {type(exc).__name__}: {detail}"
        ) from exc
    return img


def _flatten_to_rgb(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    bg = Image.new("RGB", rgba.size, (255, 255, 255))
    bg.paste(rgba, mask=rgba.getchannel("A"))
    return bg


def _merge_vertical(images: list[Image.Image]) -> Image.Image:
    """Stack images top to bottom in document order (no geometry is available)."""
    width = max(i.width for i in images)
    height = sum(i.height for i in images)
    canvas = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    y = 0
    for im in images:
        rgba = im.convert("RGBA")
        canvas.paste(rgba, (0, y))
        y += im.height
    return canvas


def _encode(members: list[FigureRef], image_format: str) -> tuple[bytes, int, int]:
    """Encode one figure (or merged group). Raises FigureExtractionError."""
    images = [_open(m) for m in members]
    try:
        if len(images) == 1:
            img = images[0]
            if img.format == _PIL_FORMAT[image_format] and members[0].image_bytes:
                # Already in the requested format: keep the original bytes.
                return members[0].image_bytes, img.width, img.height
        else:
            img = _merge_vertical(images)
        out = io.BytesIO()
        if image_format == "jpeg":
            _flatten_to_rgb(img).save(out, format="JPEG", quality=90)
        else:
            if img.mode not in ("RGB", "RGBA", "L", "LA", "P", "1"):
                img = img.convert("RGBA")
            img.save(out, format="PNG")
        return out.getvalue(), img.width, img.height
    except FigureExtractionError:
        raise
    except Exception as exc:
        raise FigureExtractionError(f"画像を{image_format.upper()}へ変換できません: {exc}") from exc


def _report_entry(container: str, message: str) -> ReportEntry:
    m = _PAGE_RE.match(container)
    if m:
        return ReportEntry(message=message, page_number=int(m.group(1)))
    return ReportEntry(message=message, sheet_name=container)


def _fidelity_location(model: DocumentModel, container: str) -> str:
    """Location label used by Fidelity for exclusions (document / page N / sheet)."""
    if model.source_format == "docx":
        return "document"
    m = _PAGE_RE.match(container)
    if model.source_format == "pdf" and m:
        return f"page {int(m.group(1))}"
    return container


def _paragraph_text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def extract_figures(
    model: DocumentModel,
    image_format: str = "png",
    assets_subdir: str | None = None,
) -> FigureExtractionResult:
    """Encode every figure of ``model`` as an image. See module docstring.

    ``assets_subdir`` puts the references under ``assets/<assets_subdir>/<name>``
    instead of ``assets/<name>``. The keys of ``result.files`` stay bare file names.
    """
    assets_prefix = f"{ASSETS_DIR_NAME}/{assets_subdir}" if assets_subdir else ASSETS_DIR_NAME
    if image_format not in _EXT:
        raise ValueError(f"unsupported image format: {image_format!r}")
    ext = _EXT[image_format]
    result = FigureExtractionResult()

    # Group figures, preserving first-appearance order.
    groups: dict[tuple, list[FigureRef]] = {}
    for serial, fig in enumerate(model.figures):
        groups.setdefault(_group_key(fig, serial), []).append(fig)

    name_by_digest: dict[str, str] = {}
    digest_by_name: dict[str, str] = {}
    size_by_name: dict[str, tuple[int, int]] = {}
    replacements: dict[int, list | None] = {}  # id(figure) -> replacement blocks/None(remove)
    kept: list[FigureRef] = []
    failed_captions: dict[int, tuple[str, str]] = {}  # id(member) -> (caption, location)

    for members in groups.values():
        rep = members[0]
        pos = rep.position
        try:
            data, width, height = _encode(members, image_format)
        except FigureExtractionError as exc:
            reason = str(exc)
            location = f"{pos.container} #{pos.order_in_container}"
            result.failures.append(
                _report_entry(
                    pos.container,
                    f"Figure抽出失敗 ({rep.figure_id}, 位置: {location}): {reason}",
                )
            )
            replacements[id(rep)] = []
            for m in members:
                if m.caption:
                    failed_captions[id(m)] = (m.caption, _fidelity_location(model, m.position.container))
            for other in members[1:]:
                replacements[id(other)] = None
            continue

        digest = hashlib.sha256(data).hexdigest()
        name = name_by_digest.get(digest)
        if name is None:
            prefix = container_prefix(pos.container)
            index = pos.order_in_container
            name = f"{prefix}-{index:03d}.{ext}"
            while name in digest_by_name:  # different content, same slot: bump deterministically
                index += 1
                name = f"{prefix}-{index:03d}.{ext}"
            name_by_digest[digest] = name
            digest_by_name[name] = digest
            size_by_name[name] = (width, height)
            result.files[name] = data
        width, height = size_by_name[name]

        rep.relative_path = f"{assets_prefix}/{name}"
        if len(members) > 1:
            rep.caption = next((m.caption for m in members if m.caption), None)
            rep.context_before = members[0].context_before
            rep.context_after = members[-1].context_after
            rep.image_bytes = data
            rep.source_ext = ext
            for other in members[1:]:
                replacements[id(other)] = None
        result.sizes.append(FigureSizeRecord(figure_id=rep.figure_id, width=width, height=height))
        kept.append(rep)

    result.figures_extracted = len(kept)

    paragraph_counts: dict[tuple[str, str], int] = {}
    for section in model.sections:
        new_blocks = []
        for block in section.blocks:
            if isinstance(block, Paragraph):
                key = (section.position_label, _paragraph_text(block))
                paragraph_counts[key] = paragraph_counts.get(key, 0) + 1
            if id(block) in failed_captions:
                caption, location = failed_captions[id(block)]
                n = paragraph_counts.get((location, caption), 0)
                result.exclusions.append(
                    ExclusionRecord("failed_figure_caption", caption, location, occurrence=n)
                )
            if id(block) in replacements:
                repl = replacements[id(block)]
                if repl is not None:
                    new_blocks.extend(repl)
            else:
                new_blocks.append(block)
        section.blocks = new_blocks
    model.figures = kept
    model.exclusions.extend(result.exclusions)
    return result


def write_assets(files: dict[str, bytes], assets_dir: Path) -> None:
    """Write extracted image files (keyed by bare file name) into ``assets_dir``.

    When ``extract_figures`` was called with ``assets_subdir``, pass the matching
    directory (``<Assets_Directory>/<assets_subdir>``) as ``assets_dir``.
    """
    assets_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (assets_dir / name).write_bytes(data)
