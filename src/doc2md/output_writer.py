"""Write a Document_Output (Markdown file + Assets_Directory) to disk.

Requirements: 2.4-2.7, 11.1-11.3, 11.10, 11.13-11.15, 15.7.

Layout for a source ``<input_root>/<rel_dir>/<stem>.<ext>``::

    <output_dir>/<rel_dir>/<stem>.md
    <output_dir>/<rel_dir>/assets/<stem>/<image files>

The ``assets/<stem>/`` directory sits next to the Markdown file so that the
``assets/<stem>/<name>`` references resolve. Each document owns only its own
``assets/<stem>/`` subdirectory; other documents' subdirectories are never
touched.

Writing is atomic per Source_Document: everything is written into a temporary
directory inside the target directory first, then moved into place. When any
step fails, the previous state is restored and the temporary directory is
removed, so no incomplete Document_Output remains (Req 11.15, 15.7).
"""

from __future__ import annotations

import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from doc2md.errors import OutputDirectoryError, OutputWriteError
from doc2md.figures.extractor import ASSETS_DIR_NAME

MARKDOWN_SUFFIX = ".md"
_TMP_PREFIX = ".doc2md-tmp-"


@dataclass(frozen=True)
class WriteResult:
    """Outcome of ``write_document_output``."""

    status: Literal["written", "skipped"]
    markdown_path: Path
    assets_dir: Path
    warning: str | None = None  # set when skipped (Req 11.14)


def markdown_filename(source: Path) -> str:
    """Base name of ``source`` without its extension, plus ``.md`` (Req 11.2)."""
    return Path(source).stem + MARKDOWN_SUFFIX


def output_markdown_path(source: Path, input_root: Path | None, output_dir: Path) -> Path:
    """Output path of the Markdown file for ``source``.

    When ``input_root`` is a directory, its relative sub-directory structure is
    reproduced under ``output_dir`` (Req 11.3). When ``input_root`` is None, or
    a file (single-file input), the file is placed directly in ``output_dir``.
    """
    source = Path(source)
    output_dir = Path(output_dir)
    rel_parent = Path()
    if input_root is not None and Path(input_root).is_dir():
        try:
            rel_parent = source.parent.relative_to(input_root)
        except ValueError:
            try:
                rel_parent = source.resolve().parent.relative_to(Path(input_root).resolve())
            except ValueError:
                rel_parent = Path()
    return output_dir / rel_parent / markdown_filename(source)


def prepare_output_dir(output_dir: Path) -> Path:
    """Create ``output_dir`` if needed and verify it is writable (Req 2.6, 2.7).

    Call once before any conversion starts. Raises ``OutputDirectoryError``
    with the cause when the directory cannot be created or written to.
    """
    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        probe = output_dir / f"{_TMP_PREFIX}probe-{uuid.uuid4().hex}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        raise OutputDirectoryError(
            f"出力先ディレクトリを作成または書き込みできません: {output_dir} ({exc})"
        ) from exc
    return output_dir


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


def write_document_output(
    markdown: str,
    assets: dict[str, bytes] | None,
    markdown_path: Path,
    *,
    overwrite: bool = False,
) -> WriteResult:
    """Atomically write ``markdown`` and ``assets`` for one Source_Document.

    Only this document's ``assets/<markdown_path.stem>/`` is replaced; the
    parent ``assets/`` and sibling subdirectories are left untouched.

    - If ``markdown_path`` exists and ``overwrite`` is False, nothing is changed
      and a skipped result with a warning is returned (Req 11.14).
    - With ``overwrite`` the existing Markdown file and this document's
      ``assets/<stem>/`` are replaced (Req 11.13). If no assets are given, the
      old ``assets/<stem>/`` is removed. An emptied parent ``assets/`` is removed.
    - The Markdown file is UTF-8 without BOM, with ``\\n`` line endings kept
      as given (Req 11.10).
    - Raises ``OutputWriteError`` on failure, leaving the previous state intact
      and no partial output (Req 11.15, 15.7).
    """
    markdown_path = Path(markdown_path)
    target_dir = markdown_path.parent
    assets_parent = target_dir / ASSETS_DIR_NAME
    assets_dir = assets_parent / markdown_path.stem
    assets = assets or {}

    if markdown_path.exists() and not overwrite:
        return WriteResult(
            status="skipped",
            markdown_path=markdown_path,
            assets_dir=assets_dir,
            warning=(
                f"出力先に同名のファイルが既に存在するためスキップしました: {markdown_path} "
                "(上書きするには --overwrite を指定してください)"
            ),
        )

    tmp_root: Path | None = None
    moved: list[tuple[Path, Path]] = []  # (original, backup) pairs for rollback
    placed: list[Path] = []  # new items already moved into place
    created_dirs: list[Path] = []  # directories created by this call
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        tmp_root = Path(tempfile.mkdtemp(prefix=_TMP_PREFIX, dir=target_dir))
        new_md = tmp_root / "new" / markdown_path.name
        new_assets = tmp_root / "new" / "assets-doc"
        backup = tmp_root / "backup"
        new_md.parent.mkdir()
        backup.mkdir()

        # Encode explicitly: UTF-8 without BOM, no newline translation.
        with open(new_md, "wb") as fh:
            fh.write(markdown.encode("utf-8"))
        if assets:
            new_assets.mkdir()
            for name, data in assets.items():
                if Path(name).name != name:
                    raise OutputWriteError(f"不正な画像ファイル名です: {name!r}")
                (new_assets / name).write_bytes(data)

        # Commit: move old items to backup, move new items into place.
        if markdown_path.exists():
            bk = backup / markdown_path.name
            os.replace(markdown_path, bk)
            moved.append((markdown_path, bk))
        if assets_dir.exists():
            bk = backup / "assets-doc"
            os.replace(assets_dir, bk)
            moved.append((assets_dir, bk))
        if assets:
            if not assets_parent.exists():
                assets_parent.mkdir(parents=True, exist_ok=True)
                created_dirs.append(assets_parent)
            os.replace(new_assets, assets_dir)
            placed.append(assets_dir)
        os.replace(new_md, markdown_path)
        placed.append(markdown_path)
    except BaseException as exc:
        # Roll back: remove anything newly placed, restore backups.
        for path in placed:
            _remove(path)
        for original, bk in reversed(moved):
            try:
                os.replace(bk, original)
            except OSError:
                pass
        for d in reversed(created_dirs):
            try:
                d.rmdir()
            except OSError:
                pass
        if tmp_root is not None:
            shutil.rmtree(tmp_root, ignore_errors=True)
        if isinstance(exc, OutputWriteError):
            raise
        if isinstance(exc, OSError):
            raise OutputWriteError(f"出力の書き込みに失敗しました: {markdown_path} ({exc})") from exc
        raise
    shutil.rmtree(tmp_root, ignore_errors=True)
    # Remove the parent assets/ when it is now empty (best effort).
    try:
        assets_parent.rmdir()
    except OSError:
        pass
    return WriteResult(status="written", markdown_path=markdown_path, assets_dir=assets_dir)