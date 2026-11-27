"""ConversionOrchestrator: per-format pipelines, parallel execution, failure isolation.

Pipeline per Source_Document (requirements 2.11, 15.1, 15.4, 16.8-16.10, 16.19)::

    parser -> figure pipeline -> (vision) -> render -> FidelityChecker
           -> (strict decision) -> write -> (chunker)

* The Fidelity check runs after rendering and before anything is written. With
  ``strict`` and at least one difference the file fails and nothing is written.
* Files run in a ``ProcessPoolExecutor(max_workers=jobs)``. Each file gets
  ``per_file_timeout_sec`` measured from submission; at most ``jobs`` files are
  in flight, so submission is (almost) the start time. A timed-out worker cannot
  be cancelled, so the pool's worker processes are terminated, the output the
  file left behind is removed, and the other in-flight files are resubmitted to
  a fresh pool.
* Every exception raised while converting one file becomes a
  ``FileResult(status="failed")`` that records the exception type, message and
  the target file; the remaining files continue (2.11, 14.8, 15.6).
* ``convert_context`` is active while converting, so model downloaders wrapped in
  ``forbid_network_during_convert`` are blocked (1.18).

Determinism (2.15, 16.19): results are returned in input order and no step uses
clocks or randomness except ``DocumentMetadata.converted_at`` set by the parsers.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from collections import deque
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from doc2md.config import Config
from doc2md.errors import (
    DocumentParseError,
    FidelityStrictModeError,
    PerFileTimeoutError,
)
from doc2md.fidelity.checker import (
    FidelityResult,
    check_segments,
    format_excluded_range,
    is_strict_failure,
)
from doc2md.fidelity.independent_extractor import extract_independent_segments
from doc2md.fidelity.notation import _drop_front_matter, strip_converter_notation
from doc2md.figures.pipeline import apply_figure_result, process_figures
from doc2md.model import (
    DocumentModel,
    FidelityReportEntry,
    FileResult,
    Heading,
    ImageRef,
    ListItem,
    ReportEntry,
    Warning,
)
from doc2md.net_guard import convert_context
from doc2md.output_writer import (
    output_markdown_path,
    prepare_output_dir,
    write_document_output,
)
from doc2md.render.markdown_renderer import render
from doc2md.report import ConversionReport, ConversionReportBuilder

__all__ = [
    "ConversionOrchestrator",
    "ProgressEvent",
    "RunSummary",
    "convert_document",
    "split_markdown_by_location",
]

SourceFormat = Literal["docx", "xlsx", "pdf"]
_FORMATS: dict[str, SourceFormat] = {".docx": "docx", ".xlsx": "xlsx", ".pdf": "pdf"}
_TMP_PREFIX = ".doc2md-tmp-"
_POLL_SEC = 1.0

_PAGE_LOC = re.compile(r"^\s*page\s+(\d+)\s*$", re.IGNORECASE)
_SHEET_MARK = re.compile(r'^<!-- sheet: (".*") -->$')
_SECTION_MARK = re.compile(r'^<!-- section: (".*") -->$')
_PAGE_MARK = re.compile(r"^<!-- page: (\d+) -->$")
_SEGMENT_GUARD = "<!-- segment -->"  # keeps a literal leading "---" from being read as Front Matter


# ---------------------------------------------------------------- public types


@dataclass(frozen=True)
class ProgressEvent:
    """Progress notification (14.7, 15.2).

    ``kind`` is "start" when a file is submitted and "done" when its result is
    known. ``completed`` counts finished files out of ``total``.
    """

    kind: Literal["start", "done"]
    path: Path
    completed: int
    total: int
    status: Literal["success", "failed"] | None = None


@dataclass(frozen=True)
class RunSummary:
    """Aggregate counts of one run (14.7)."""

    total: int = 0
    succeeded: int = 0  # status == "success" (including those with warnings)
    failed: int = 0
    files_with_warnings: int = 0  # succeeded or failed files with >= 1 warning
    warning_count: int = 0  # total number of warnings


ProgressCallback = Callable[[ProgressEvent], None]


# ---------------------------------------------------------------- helpers


def _format_of(path: Path) -> SourceFormat:
    fmt = _FORMATS.get(path.suffix.lower())
    if fmt is None:
        raise DocumentParseError(f"未対応の拡張子です: {path.suffix or '(なし)'} ({path})")
    return fmt


def _location_fields(location: str | None, fmt: str) -> tuple[str | None, int | None]:
    """(sheet_name, page_number) for a warning location string."""
    if not location:
        return None, None
    m = _PAGE_LOC.match(location)
    if m:
        return None, int(m.group(1))
    if fmt == "xlsx":
        return location, None
    return None, None


def _entry(message: str, location: str | None, fmt: str) -> ReportEntry:
    sheet, page = _location_fields(location, fmt)
    return ReportEntry(message=message, sheet_name=sheet, page_number=page)


def _failure_message(exc: BaseException, path: Path) -> str:
    return f"{type(exc).__name__}: {exc} (対象ファイル: {path})"


def _drop_empty_lines(text: str) -> str:
    """Remove lines that are exactly empty. Only block separators disappear; no
    character of a non-empty line is touched."""
    return "\n".join(line for line in text.split("\n") if line != "")


def _subtract_caption(text: str, caption: str, occurrence: int) -> str:
    """Remove exactly one occurrence of a failed figure's caption from ``text``.

    Whitespace is ignored when matching (as ``normalize_for_fidelity`` does).
    Whole-line matches are preferred; the ``occurrence``-th (0-based) is removed,
    or the last one if there are fewer. Without a whole-line match, the same
    procedure runs without the whole-line constraint. No match: unchanged.
    """
    chars = [c for c in caption if not c.isspace()]
    if not chars:
        return text
    body = r"\s*".join(re.escape(c) for c in chars)
    patterns = (
        r"(?m)^[^\S\n]*" + body + r"[^\S\n]*$",
        body,
    )
    for pattern in patterns:
        matches = list(re.finditer(pattern, text))
        if matches:
            m = matches[occurrence if 0 <= occurrence < len(matches) else -1]
            return text[: m.start()] + text[m.end():]
    return text


def split_markdown_by_location(markdown: str, fmt: str) -> list[tuple[str, str]]:
    """Split rendered Markdown into (location, raw Markdown) per sheet/page.

    Locations match ``extract_independent_segments``: docx -> "document",
    xlsx -> sheet name, pdf -> "page N". Front Matter and anything before the
    first position marker are dropped for xlsx/pdf.
    """
    if fmt == "docx":
        return [("document", markdown)]
    segments: list[tuple[str, list[str]]] = []
    for line in _drop_front_matter(markdown.split("\n")):
        loc: str | None = None
        m = _SHEET_MARK.match(line) or _SECTION_MARK.match(line)
        if m:
            loc = json.loads(m.group(1))
        else:
            m = _PAGE_MARK.match(line)
            if m:
                loc = f"page {int(m.group(1))}"
        if loc is not None:
            segments.append((loc, []))
        elif segments:
            segments[-1][1].append(line)
    return [(loc, "\n".join(lines)) for loc, lines in segments]


def build_restored_segments(model: DocumentModel, markdown: str) -> list[tuple[str, str]]:
    """Per-location restored text of ``markdown`` (notation removed, escapes undone).

    Compared against the independent extraction: empty lines are dropped on both
    sides, xlsx comment list items (not part of the sheet XML) are removed, and
    Grid_Sheet label separators are stripped only on Grid_Sheet sheets.
    """
    fmt = model.source_format
    grid_sheets = {g.sheet_name for g in model.grid_sheets if g.is_grid}
    comments: dict[str, list[str]] = {}
    if fmt == "xlsx":
        for section in model.sections:
            for block in section.blocks:
                if isinstance(block, ListItem) and block.level == 0 and not block.ordered:
                    comments.setdefault(section.position_label, []).append(
                        "".join(r.text for r in block.runs)
                    )

    sheet_headings: dict[str, str] = {}
    if fmt == "xlsx":
        for section in model.sections:
            if section.blocks and isinstance(section.blocks[0], Heading):
                sheet_headings[section.position_label] = section.blocks[0].text

    restored: list[tuple[str, str]] = []
    for loc, raw in split_markdown_by_location(markdown, fmt):
        text = raw if fmt == "docx" else f"{_SEGMENT_GUARD}\n{raw}"
        stripped = strip_converter_notation(
            text,
            strip_grid_label_separator=loc in grid_sheets,
            strip_inline_markup=True,
        )
        for comment in comments.get(loc, []):
            stripped = stripped.replace(comment, "", 1)
        if loc in sheet_headings:  # the sheet title heading is generated, not sheet content
            lines = stripped.split("\n")
            if sheet_headings[loc] in lines:
                lines.remove(sheet_headings[loc])
                stripped = "\n".join(lines)
        restored.append((loc, _drop_empty_lines(stripped)))
    return restored


# ---------------------------------------------------------------- per-file pipeline


class _Job:
    """State of one file conversion."""

    def __init__(self, path: Path, input_root: Path | None, config: Config) -> None:
        self.path = path
        self.input_root = input_root
        self.config = config
        self.fmt: SourceFormat = _format_of(path)
        self.result = FileResult(source_path=str(path), status="failed")
        self.model: DocumentModel | None = None
        self._flushed = 0
        self.ocr_excluded: list[str] = []  # pages whose OCR_Text is outside the Fidelity check

    # -- warnings ---------------------------------------------------------
    def flush_model_warnings(self) -> None:
        if self.model is None:
            return
        for w in self.model.warnings[self._flushed :]:
            self.result.warnings.append(_entry(w.message, w.location, self.fmt))
        self._flushed = len(self.model.warnings)

    def warn(self, message: str, location: str | None = None) -> None:
        self.result.warnings.append(_entry(message, location, self.fmt))

    # -- stages -----------------------------------------------------------
    def parse(self) -> dict[str, bytes]:
        """Run the parser. Returns extra asset files (OCR page images)."""
        cfg = self.config
        extra: dict[str, bytes] = {}
        if self.fmt == "docx":
            from doc2md.parsers.docx_parser import DocxParser

            self.model = DocxParser().parse(self.path)
        elif self.fmt == "xlsx":
            from doc2md.parsers.xlsx_parser import XlsxParser

            self.model = XlsxParser(
                include_hidden_sheets=cfg.include_hidden_sheets,
                grid_sheet_mode=cfg.grid_sheet_mode,
            ).parse(self.path)
        else:
            from doc2md.ocr.pdf_integration import PdfOcrIntegration
            from doc2md.parsers.pdf_parser import PdfParser

            ocr = PdfOcrIntegration(
                cfg,
                exclude_threshold=cfg.ocr_exclude_threshold,
                assets_subdir=self.path.stem,
            )
            parser = PdfParser(
                exclude_headers_footers=cfg.exclude_headers_footers,
                scanned_page_hook=ocr.hook,
            )
            self.model = parser.parse(self.path)
            ocr.finalize(self.model)
            self.model.exclusions.extend(parser.last_details.exclusions)
            self.result.ocr.extend(ocr.ocr_records)
            self.ocr_excluded = list(ocr.excluded_locations)
            extra.update(ocr.assets)

        model = self.model
        self.result.exclusions.extend(model.exclusions)
        self.result.grid_sheets.extend(model.grid_sheets)
        if self.fmt == "pdf":
            self.result.pages_processed = model.metadata.total_pages
        elif self.fmt == "xlsx":
            self.result.sheets_processed = len(model.sections)
        return extra

    def figures(self, files: dict[str, bytes]) -> None:
        assert self.model is not None
        fig = process_figures(
            self.model, self.config.image_format, assets_subdir=self.path.stem
        )
        apply_figure_result(self.result, fig)
        files.update(fig.files)

    def vision(self, files: dict[str, bytes]) -> None:
        assert self.model is not None
        if not self.config.vision_enabled:
            return
        from doc2md.vision.describer import VisionRun, build_vision_describer

        describer = build_vision_describer(self.config)
        if describer is None:
            self.warn("視覚モデルを使用できないため、図の自動説明文を生成しませんでした")
            return
        run = VisionRun(describer)
        figure_ids = {f.figure_id for f in self.model.figures}
        for section in self.model.sections:
            blocks = []
            for block in section.blocks:
                blocks.append(block)
                if isinstance(block, ImageRef) and block.figure_id in figure_ids:
                    data = files.get(Path(block.relative_path).name)
                    if not data:
                        continue
                    sheet, page = _location_fields(block.position.container, self.fmt)
                    if self.fmt == "xlsx" and sheet is None:
                        sheet = block.position.container
                    desc = run.describe_figure(
                        block.figure_id, data, page_number=page, sheet_name=sheet
                    )
                    if desc is not None:
                        blocks.append(desc)
            section.blocks = blocks
        if run.model_used is not None:
            self.model.metadata.vision_model = run.model_used
        self.result.warnings.extend(run.warnings)

    def fidelity(self, markdown: str) -> FidelityResult | None:
        """Run the Fidelity check and record it. Returns None if it could not run."""
        assert self.model is not None
        model = self.model
        try:
            independent = extract_independent_segments(self.path, self.fmt)
        except Exception as exc:  # noqa: BLE001 - verification must not crash the pipeline
            self.warn(f"Fidelity検証用の独立テキスト抽出に失敗しました: {type(exc).__name__}: {exc}")
            return None

        hidden = [x.location for x in model.exclusions if x.category == "hidden_sheet"]
        hidden_set = set(hidden)
        header_footer: dict[str, list[str]] = {}
        for x in model.exclusions:
            if x.category in ("header", "footer") and x.excerpt:
                header_footer.setdefault(x.location, []).append(x.excerpt)
        failed_captions: dict[str, list] = {}
        for x in model.exclusions:
            if x.category == "failed_figure_caption" and x.excerpt:
                failed_captions.setdefault(x.location, []).append(x)

        expected: list[tuple[str, str]] = []
        for loc, text in independent:
            if loc in hidden_set:
                continue  # excluded sheets are reported in excluded_ranges
            for excerpt in header_footer.get(loc, []):
                text = text.replace(excerpt, "", 1)  # removed on purpose (6.9)
            for rec in failed_captions.get(loc, []):
                text = _subtract_caption(text, rec.excerpt or "", rec.occurrence)
            expected.append((loc, _drop_empty_lines(text)))

        restored = build_restored_segments(model, markdown)
        result = check_segments(expected, restored, excluded_locations=self.ocr_excluded)
        for loc in hidden:
            result.excluded_ranges.append(format_excluded_range(loc, "hidden_sheet"))
        self.result.fidelity = FidelityReportEntry(
            diffs=list(result.diffs),
            excluded_ranges=list(result.excluded_ranges),
            strict_mode_applied=self.config.strict,
        )
        return result


def _fidelity_messages(result: FidelityResult) -> dict[str, list[str]]:
    by_loc: dict[str, list[str]] = {}
    for d in result.diffs:
        by_loc.setdefault(d.location, []).append(d.kind)
    return by_loc


def convert_document(path: Path, input_root: Path | None, config: Config) -> FileResult:
    """Convert one Source_Document. Never raises (except KeyboardInterrupt/SystemExit).

    Module-level so it can run in a worker process.
    """
    path = Path(path)
    try:
        job = _Job(path, input_root, config)
    except Exception as exc:  # unsupported extension
        r = FileResult(source_path=str(path), status="failed")
        r.errors.append(ReportEntry(message=_failure_message(exc, path)))
        return r

    result = job.result
    md_path = output_markdown_path(path, input_root, config.output_dir)
    try:
        with convert_context():
            if md_path.exists() and not config.overwrite:
                job.warn(
                    f"出力先に同名のファイルが既に存在するためスキップしました: {md_path} "
                    "(上書きするには --overwrite を指定してください)"
                )
                result.status = "success"
                return result

            files = job.parse()
            job.figures(files)
            job.vision(files)
            assert job.model is not None
            markdown = render(job.model)

            fid = job.fidelity(markdown)
            job.flush_model_warnings()
            if fid is not None:
                for loc, kinds in _fidelity_messages(fid).items():
                    message = f"Fidelity差異を検出しました({loc}): {len(kinds)}件"
                    if config.strict:
                        result.errors.append(_entry(message, loc, job.fmt))
                    else:
                        job.warn(message, loc)
                if is_strict_failure(fid, config.strict):
                    raise FidelityStrictModeError(
                        f"--strict のためFidelity差異 {len(fid.diffs)} 件を失敗として扱います。"
                        "出力は書き込んでいません"
                    )
            elif config.strict:
                raise FidelityStrictModeError(
                    "--strict でFidelity検証を実行できなかったため失敗として扱います。"
                    "出力は書き込んでいません"
                )

            written = write_document_output(markdown, files, md_path, overwrite=config.overwrite)
            if written.status == "skipped":
                if written.warning:
                    job.warn(written.warning)
                result.status = "success"
                return result

            if config.chunk_size is not None:
                from doc2md.chunk.chunker import split_and_write

                chunk_warnings: list[Warning] = []
                try:
                    split_and_write(
                        markdown, job.model, config, md_path.parent, warnings=chunk_warnings
                    )
                except BaseException:
                    _remove_file(md_path)  # no incomplete Document_Output (15.7)
                    raise
                finally:
                    for w in chunk_warnings:
                        job.warn(w.message, w.location)
            result.status = "success"
            return result
    except Exception as exc:  # noqa: BLE001 - isolate every failure (2.11, 14.8)
        job.flush_model_warnings()
        result.status = "failed"
        result.errors.append(ReportEntry(message=_failure_message(exc, path)))
        return result


def _remove_file(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- orchestrator


class ConversionOrchestrator:
    """Runs conversions for a list of Source_Documents and builds the report."""

    def __init__(
        self,
        worker: Callable[[Path, Path | None, Config], FileResult] = convert_document,
    ) -> None:
        self._worker = worker
        self.summary = RunSummary()

    # -- public ------------------------------------------------------------
    def run(
        self,
        documents: list[Path],
        config: Config,
        *,
        input_root: Path | None = None,
        progress: ProgressCallback | None = None,
    ) -> ConversionReport:
        """Convert ``documents`` and return the report (results in input order).

        Raises ``OutputDirectoryError`` before converting anything when the
        output directory is unusable. ``input_root`` reproduces the input
        directory structure under the output directory (11.3).
        """
        docs = [Path(d) for d in documents]
        prepare_output_dir(config.output_dir)
        results = self._execute(docs, config, input_root, progress)

        builder = ConversionReportBuilder()
        for r in results:
            builder.add(r)
        self.summary = RunSummary(
            total=len(results),
            succeeded=sum(1 for r in results if r.status == "success"),
            failed=sum(1 for r in results if r.status == "failed"),
            files_with_warnings=sum(1 for r in results if r.warnings),
            warning_count=sum(len(r.warnings) for r in results),
        )
        return builder.build()

    def _convert_one(self, path: Path, config: Config, input_root: Path | None = None) -> FileResult:
        """Convert one file in this process (no timeout enforcement)."""
        return self._worker(path, input_root, config)

    # -- execution -----------------------------------------------------------
    def _execute(
        self,
        docs: list[Path],
        config: Config,
        input_root: Path | None,
        progress: ProgressCallback | None,
    ) -> list[FileResult]:
        total = len(docs)
        results: dict[int, FileResult] = {}
        started: set[int] = set()

        def emit(kind: Literal["start", "done"], idx: int) -> None:
            if progress is None:
                return
            status = results[idx].status if kind == "done" else None
            progress(ProgressEvent(kind, docs[idx], len(results), total, status))

        def record(idx: int, result: FileResult) -> None:
            results[idx] = result
            emit("done", idx)

        queue: deque[int] = deque(range(total))
        inflight: dict[Future, tuple[int, float, float]] = {}  # idx, monotonic t0, wall t0
        timeout = config.per_file_timeout_sec
        pool = ProcessPoolExecutor(max_workers=config.jobs)
        try:
            while queue or inflight:
                while queue and len(inflight) < config.jobs:
                    idx = queue.popleft()
                    if idx not in started:
                        started.add(idx)
                        emit("start", idx)
                    fut = pool.submit(self._worker, docs[idx], input_root, config)
                    inflight[fut] = (idx, time.monotonic(), time.time())

                now = time.monotonic()
                nearest = min(t0 + timeout - now for _, t0, _ in inflight.values())
                done, _ = wait(
                    list(inflight), timeout=max(0.01, min(_POLL_SEC, nearest)), return_when=FIRST_COMPLETED
                )

                broken = False
                for fut in done:
                    idx, _, _ = inflight.pop(fut)
                    result, was_broken = self._result_of(fut, docs[idx])
                    broken = broken or was_broken
                    record(idx, result)

                now = time.monotonic()
                expired = [f for f, (_, t0, _) in inflight.items() if now - t0 > timeout]
                if expired:
                    for fut in expired:
                        idx, _, wall = inflight.pop(fut)
                        if fut.done():  # finished while we were checking
                            record(idx, self._result_of(fut, docs[idx])[0])
                            continue
                        record(idx, self._timeout_result(docs[idx], timeout))
                        self._remove_outputs_since(docs[idx], input_root, config, wall)
                    self._restart_pool_after_kill(pool, inflight, docs, input_root, config, queue, record)
                    pool = ProcessPoolExecutor(max_workers=config.jobs)
                elif broken:
                    # A worker crashed: the pool is unusable. Resubmit what is still pending.
                    pool.shutdown(wait=False, cancel_futures=True)
                    for fut, (idx, _, _) in list(inflight.items()):
                        queue.appendleft(idx)
                    inflight.clear()
                    pool = ProcessPoolExecutor(max_workers=config.jobs)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return [results[i] for i in range(total)]

    @staticmethod
    def _result_of(fut: Future, path: Path) -> tuple[FileResult, bool]:
        """(FileResult, pool_broken) for a finished future."""
        try:
            return fut.result(), False
        except BrokenProcessPool as exc:
            r = FileResult(source_path=str(path), status="failed")
            r.errors.append(ReportEntry(message=_failure_message(exc, path)))
            return r, True
        except BaseException as exc:  # noqa: BLE001 - e.g. unpicklable result
            r = FileResult(source_path=str(path), status="failed")
            r.errors.append(ReportEntry(message=_failure_message(exc, path)))
            return r, False

    @staticmethod
    def _timeout_result(path: Path, timeout: int) -> FileResult:
        exc = PerFileTimeoutError(f"変換が {timeout} 秒以内に完了しませんでした")
        r = FileResult(source_path=str(path), status="failed")
        r.errors.append(ReportEntry(message=_failure_message(exc, path)))
        return r

    def _restart_pool_after_kill(
        self,
        pool: ProcessPoolExecutor,
        inflight: dict[Future, tuple[int, float, float]],
        docs: list[Path],
        input_root: Path | None,
        config: Config,
        queue: deque[int],
        record: Callable[[int, FileResult], None],
    ) -> None:
        """Terminate the worker processes and requeue files that were still running."""
        processes = list(getattr(pool, "_processes", {}).values())
        for proc in processes:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
        pool.shutdown(wait=False, cancel_futures=True)
        for proc in processes:
            try:
                proc.join(timeout=5)
            except Exception:  # noqa: BLE001
                pass
        requeue: list[int] = []
        for fut, (idx, _, wall) in sorted(inflight.items(), key=lambda kv: kv[1][0]):
            if fut.done() and not fut.cancelled():
                result, _ = self._result_of(fut, docs[idx])
                if result.status == "success" or not isinstance(fut.exception(), BrokenProcessPool):
                    record(idx, result)
                    continue
            self._remove_outputs_since(docs[idx], input_root, config, wall)
            requeue.append(idx)
        inflight.clear()
        for idx in reversed(requeue):
            queue.appendleft(idx)

    @staticmethod
    def _remove_outputs_since(
        path: Path, input_root: Path | None, config: Config, since_wall: float
    ) -> None:
        """Delete output a killed worker may have left behind (15.7).

        Removes the Markdown file and chunk files of ``path`` modified at or after
        ``since_wall`` and leftover temporary directories of the atomic writer.
        The document's own ``assets/<stem>/`` directory is removed when it was
        modified at or after ``since_wall``. Other documents' ``assets/<stem>/``
        directories are left alone.
        """
        try:
            md_path = output_markdown_path(path, input_root, config.output_dir)
            target = md_path.parent
            if not target.is_dir():
                return
            for tmp in target.glob(f"{_TMP_PREFIX}*"):
                shutil.rmtree(tmp, ignore_errors=True)
            candidates = [md_path]
            pattern = re.compile(rf"^{re.escape(path.stem)}-\d+\.md$")
            candidates.extend(p for p in target.iterdir() if pattern.match(p.name))
            for p in candidates:
                try:
                    if p.is_file() and p.stat().st_mtime >= since_wall - 1.0:
                        p.unlink()
                except OSError:
                    pass
            own_assets = target / "assets" / path.stem
            try:
                if own_assets.is_dir() and own_assets.stat().st_mtime >= since_wall - 1.0:
                    shutil.rmtree(own_assets, ignore_errors=True)
                    try:
                        own_assets.parent.rmdir()
                    except OSError:
                        pass
            except OSError:
                pass
        except OSError:
            pass
