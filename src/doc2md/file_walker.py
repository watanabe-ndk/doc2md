"""Collect Source_Documents from a file or directory path."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".xlsx", ".docx", ".pdf"})


@dataclass(frozen=True)
class SkippedFile:
    """A file that was found but is not a supported Source_Document."""

    path: Path
    reason: str

    @property
    def warning_message(self) -> str:
        return f"対象外の拡張子のためスキップしました: {self.path} ({self.reason})"


def _is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def _skip(path: Path) -> SkippedFile:
    suffix = path.suffix if path.suffix else "(拡張子なし)"
    return SkippedFile(path=path, reason=f"未対応の拡張子: {suffix}")


def collect_source_documents(
    input_path: Path, recursive: bool
) -> tuple[list[Path], list[SkippedFile]]:
    """Return (supported documents, skipped files) for ``input_path``.

    - A single file is accepted or skipped by extension (Req 2.1, 2.10).
    - A directory yields its direct children, or all descendants when
      ``recursive`` is True (Req 2.2, 2.3). Unsupported files are skipped (Req 2.9).
    - A missing path raises ``FileNotFoundError`` with the path in the message (Req 2.8).

    Results are sorted by path for deterministic output.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"指定されたパスが存在しません: {input_path}")

    documents: list[Path] = []
    skipped: list[SkippedFile] = []

    if input_path.is_file():
        if _is_supported(input_path):
            documents.append(input_path)
        else:
            skipped.append(_skip(input_path))
        return documents, skipped

    if recursive:
        candidates: list[Path] = []
        for root, _dirs, files in os.walk(input_path):
            root_path = Path(root)
            candidates.extend(root_path / name for name in files)
    else:
        candidates = [p for p in input_path.iterdir() if p.is_file()]

    for path in sorted(candidates):
        if _is_supported(path):
            documents.append(path)
        else:
            skipped.append(_skip(path))
    return documents, skipped
