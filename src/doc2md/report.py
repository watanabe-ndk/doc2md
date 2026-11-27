"""Conversion_Report (JSON) construction and writing (Req 14, 16.9, 16.11, 16.12, 16.14, 16.15)."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from doc2md.errors import ReportWriteError
from doc2md.model import (
    ExclusionRecord,
    FidelityDiff,
    FidelityReportEntry,
    FileResult,
    FigureSizeRecord,
    GridSheetRecord,
    OcrReportRecord,
    ReportEntry,
)


def _entry(e: ReportEntry) -> dict[str, Any]:
    # sheet_name / page_number are always present (null when not applicable) (14.3, 14.4)
    return {"message": e.message, "sheet_name": e.sheet_name, "page_number": e.page_number}


def _diff(d: FidelityDiff) -> dict[str, Any]:
    return {
        "kind": d.kind,
        "location": d.location,
        "expected_excerpt": d.expected_excerpt,
        "actual_excerpt": d.actual_excerpt,
    }


def _fidelity(f: FidelityReportEntry) -> dict[str, Any]:
    return {
        "diffs": [_diff(d) for d in f.diffs],
        "excluded_ranges": list(f.excluded_ranges),
        "strict_mode_applied": f.strict_mode_applied,
    }


def _exclusion(x: ExclusionRecord) -> dict[str, Any]:
    return {"category": x.category, "excerpt": x.excerpt, "location": x.location}


def _figure(s: FigureSizeRecord) -> dict[str, Any]:
    return {"figure_id": s.figure_id, "width": s.width, "height": s.height}


def _grid(g: GridSheetRecord) -> dict[str, Any]:
    return {
        "sheet_name": g.sheet_name,
        "is_grid": g.is_grid,
        "auto_result": g.auto_result,
        "mode": g.mode,
        "override_applied": g.override_applied,
        "column_count": g.column_count,
        "narrow_column_count": g.narrow_column_count,
        "width_threshold": g.width_threshold,
        "min_columns": g.min_columns,
        "narrow_ratio": g.narrow_ratio,
    }


def _ocr(o: OcrReportRecord) -> dict[str, Any]:
    return {
        "page_number": o.page_number,
        "language": o.language,
        "confidences": [
            {
                "text_excerpt": c.text_excerpt,
                "confidence": c.confidence,
                "below_threshold": c.below_threshold,
                "excluded": c.excluded,
            }
            for c in o.confidences
        ],
        "excluded_from_fidelity_check": o.excluded_from_fidelity_check,
    }


def file_result_to_dict(r: FileResult) -> dict[str, Any]:
    return {
        "source_path": r.source_path,
        "status": r.status,
        "warning_count": len(r.warnings),
        "warnings": [_entry(w) for w in r.warnings],
        "error_count": len(r.errors),
        "errors": [_entry(e) for e in r.errors],
        "pages_processed": r.pages_processed,
        "sheets_processed": r.sheets_processed,
        "figures_extracted": r.figures_extracted,
        "figure_sizes": [_figure(s) for s in r.figure_sizes],
        "fidelity": _fidelity(r.fidelity) if r.fidelity is not None else None,
        "exclusions": [_exclusion(x) for x in r.exclusions],
        "grid_sheets": [_grid(g) for g in r.grid_sheets],
        "ocr": [_ocr(o) for o in r.ocr],
    }


@dataclass
class ConversionReport:
    results: list[FileResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"files": [file_result_to_dict(r) for r in self.results]}

    def to_json(self) -> str:
        """UTF-8 JSON text; non-ASCII characters are kept as-is (14.5)."""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    def write(self, path: Path | str) -> None:
        """Write the report as UTF-8. On failure print the cause to stderr and raise
        ReportWriteError so the CLI can exit non-zero (14.9)."""
        p = Path(path)
        try:
            text = self.to_json()
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8", newline="\n")
        except (OSError, UnicodeError) as exc:
            msg = f"Conversion_Report の書き込みに失敗しました: {p}: {exc}"
            print(msg, file=sys.stderr)
            raise ReportWriteError(msg) from exc


class ConversionReportBuilder:
    """Accumulates FileResult entries and builds the ConversionReport."""

    def __init__(self) -> None:
        self._results: list[FileResult] = []

    def add(self, result: FileResult) -> None:
        self._results.append(result)

    def build(self) -> ConversionReport:
        return ConversionReport(results=list(self._results))

    @staticmethod
    def grid_record(decision: Any) -> GridSheetRecord:
        """Convert a parsers.grid_sheet.GridDecision into a report record (5.5, 5.6)."""
        return GridSheetRecord(
            sheet_name=decision.sheet_name,
            is_grid=decision.is_grid,
            auto_result=decision.auto_result,
            mode=decision.mode,
            override_applied=decision.override_applied,
            column_count=decision.column_count,
            narrow_column_count=decision.narrow_column_count,
            width_threshold=decision.width_threshold,
            min_columns=decision.min_columns,
            narrow_ratio=decision.narrow_ratio,
        )
