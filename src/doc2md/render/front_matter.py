"""Front Matter (YAML) builder and parser.

The Front Matter is the YAML block at the top of a Markdown file, delimited by
``---`` lines. Output is a ``str`` that the caller writes as UTF-8 without BOM.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

import yaml

from doc2md.model import DocumentMetadata

_DELIM = "---"


def _to_mapping(metadata: DocumentMetadata) -> dict[str, Any]:
    """Build the ordered mapping. Dict insertion order is the fixed key order."""
    converted_at = metadata.converted_at
    if converted_at.tzinfo is None or converted_at.utcoffset() is None:
        # ISO 8601 with UTC offset is required (Req 11.5); treat naive as UTC.
        converted_at = converted_at.replace(tzinfo=timezone.utc)

    data: dict[str, Any] = {
        "source_filename": metadata.source_filename,
        "source_format": metadata.source_format,
        "converted_at": converted_at.isoformat(),
        "tool_version": metadata.tool_version,
    }
    if metadata.sheet_names is not None:
        data["sheet_names"] = list(metadata.sheet_names)
    if metadata.total_pages is not None:
        data["total_pages"] = int(metadata.total_pages)
    if metadata.title is not None:
        data["title"] = metadata.title
    if metadata.author is not None:
        data["author"] = metadata.author
    if metadata.modified_at is not None:
        data["modified_at"] = metadata.modified_at
    if metadata.ocr_used:
        data["ocr_used"] = True
        data["ocr_languages"] = list(metadata.ocr_languages)
    if metadata.ocr_fidelity_disclaimer:
        data["ocr_fidelity_disclaimer"] = True
    if metadata.vision_model is not None:
        data["vision_model"] = metadata.vision_model
    return data


def build(metadata: DocumentMetadata, extra: Mapping[str, Any] | None = None) -> str:
    """Return the Front Matter block, starting and ending with a ``---`` line.

    ``extra`` keys (e.g. chunk index/total/position, Req 12.11) are appended after
    the standard keys in the given order. ``parse`` ignores keys it does not know.
    """
    data = _to_mapping(metadata)
    if extra:
        data.update(extra)
    body = yaml.safe_dump(
        data,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
        width=2**31 - 1,
    )
    return f"{_DELIM}\n{body}{_DELIM}\n"


def parse(front_matter_text: str) -> DocumentMetadata:
    """Parse a Front Matter block produced by :func:`build`.

    Raises ValueError if the block is malformed or required keys are missing.
    """
    lines = front_matter_text.splitlines()
    if not lines or lines[0].rstrip() != _DELIM:
        raise ValueError("Front Matter must start with '---'")
    end = None
    for i in range(1, len(lines)):
        if lines[i].rstrip() == _DELIM:
            end = i
            break
    if end is None:
        raise ValueError("Front Matter must end with '---'")

    try:
        data = yaml.safe_load("\n".join(lines[1:end]) + "\n")
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid Front Matter YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Front Matter must be a YAML mapping")

    required = ("source_filename", "source_format", "converted_at", "tool_version")
    missing = [k for k in required if k not in data]
    if missing:
        raise ValueError(f"Missing required Front Matter keys: {', '.join(missing)}")

    converted_at = data["converted_at"]
    if isinstance(converted_at, str):
        converted_at = datetime.fromisoformat(converted_at)

    sheet_names = data.get("sheet_names")
    return DocumentMetadata(
        source_filename=data["source_filename"],
        source_format=data["source_format"],
        converted_at=converted_at,
        tool_version=data["tool_version"],
        sheet_names=list(sheet_names) if sheet_names is not None else None,
        total_pages=data.get("total_pages"),
        title=data.get("title"),
        author=data.get("author"),
        modified_at=data.get("modified_at"),
        ocr_used=bool(data.get("ocr_used", False)),
        ocr_languages=list(data.get("ocr_languages") or []),
        ocr_fidelity_disclaimer=bool(data.get("ocr_fidelity_disclaimer", False)),
        vision_model=data.get("vision_model"),
    )
