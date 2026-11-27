import json

import pytest

from doc2md.errors import ReportWriteError
from doc2md.model import (
    CharConfidence,
    ExclusionRecord,
    FidelityReportEntry,
    FigureSizeRecord,
    FileResult,
    GridSheetRecord,
    OcrReportRecord,
    ReportEntry,
)
from doc2md.report import ConversionReport


def _result() -> FileResult:
    return FileResult(
        source_path="資料.xlsx",
        status="success",
        warnings=[ReportEntry("警告", sheet_name="シート1"), ReportEntry("w", page_number=3)],
        errors=[ReportEntry("e")],
        sheets_processed=2,
        figures_extracted=1,
        fidelity=FidelityReportEntry([], ["OCR p.3"]),
        exclusions=[ExclusionRecord("header", "ヘッダ", "p.1")],
        figure_sizes=[FigureSizeRecord("fig1", 640, 480)],
        grid_sheets=[GridSheetRecord("シート1", True, True, "auto", False, 6, 5, 2.5, 5, 0.8)],
        ocr=[OcrReportRecord(3, "jpn", [CharConfidence("あ", 0.5, True)])],
    )


def test_to_json_contains_required_fields_utf8():
    text = ConversionReport([_result()]).to_json()
    assert "資料.xlsx" in text  # ensure_ascii=False
    f = json.loads(text)["files"][0]
    assert f["status"] == "success"
    assert f["warning_count"] == 2 and f["error_count"] == 1
    assert f["warnings"][0]["sheet_name"] == "シート1"
    assert f["warnings"][1]["page_number"] == 3
    assert f["figure_sizes"] == [{"figure_id": "fig1", "width": 640, "height": 480}]
    assert f["fidelity"]["diffs"] == [] and f["fidelity"]["excluded_ranges"] == ["OCR p.3"]
    assert f["exclusions"][0]["category"] == "header"
    assert f["grid_sheets"][0]["is_grid"] is True
    assert f["ocr"][0]["confidences"][0]["below_threshold"] is True
    assert f["ocr"][0]["excluded_from_fidelity_check"] is True


def test_write_roundtrip(tmp_path):
    p = tmp_path / "sub" / "report.json"
    ConversionReport([_result()]).write(p)
    assert json.loads(p.read_text(encoding="utf-8"))["files"][0]["source_path"] == "資料.xlsx"


def test_write_failure_reports_stderr_and_raises(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(ReportWriteError):
        ConversionReport([_result()]).write(blocker / "report.json")
    assert "report.json" in capsys.readouterr().err
