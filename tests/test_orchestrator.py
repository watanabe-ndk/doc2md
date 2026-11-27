from pathlib import Path

from doc2md.config import Config
from doc2md.fidelity.notation import strip_converter_notation
from doc2md.model import FileResult, ReportEntry
from doc2md.orchestrator import (
    ConversionOrchestrator,
    ProgressEvent,
    convert_document,
    split_markdown_by_location,
)


def _worker(path, input_root, config):
    # Module-level so it can be pickled for the process pool.
    if path.name.startswith("bad"):
        raise RuntimeError("boom")
    return FileResult(source_path=str(path), status="success")


def test_split_by_location_xlsx_and_pdf():
    md = '---\na: 1\n---\n\n<!-- sheet: "S1" -->\n\n| a |\n| --- |\n\n<!-- sheet: "S2" -->\n\nx\n'
    assert [loc for loc, _ in split_markdown_by_location(md, "xlsx")] == ["S1", "S2"]
    md = "<!-- page: 1 -->\n\nfoo\n\n<!-- page: 2 -->\n\nbar\n"
    assert [loc for loc, _ in split_markdown_by_location(md, "pdf")] == ["page 1", "page 2"]


def test_strip_inline_markup():
    md = "**太字** と *斜体* と [リンク](http://x/y) と ***両方***"
    assert strip_converter_notation(md, strip_inline_markup=True) == "太字 と 斜体 と リンク と 両方"
    assert strip_converter_notation(md) == md  # opt-in only


def test_strip_inline_markup_html_table_and_vision():
    md = "\n".join(
        [
            "<table>",
            "<tr>",
            '<th colspan="2">a&amp;b<br>c</th>',
            "</tr>",
            "</table>",
            '<!-- auto-generated: {"kind": "vision-description"} -->',
            "> 自動生成",
            "<!-- auto-generated-end: p001-001 -->",
            "[^1]: 脚注",
        ]
    )
    assert strip_converter_notation(md, strip_inline_markup=True) == "a&b\nc"


def test_unsupported_extension_fails_without_raising(tmp_path: Path):
    f = tmp_path / "a.txt"
    f.write_text("x")
    result = convert_document(f, None, Config(output_dir=tmp_path / "out"))
    assert result.status == "failed"
    assert str(f) in result.errors[0].message


def test_failure_isolation_and_progress(tmp_path: Path):
    docs = [tmp_path / "ok1.pdf", tmp_path / "bad.pdf", tmp_path / "ok2.pdf"]
    events: list[ProgressEvent] = []
    orch = ConversionOrchestrator(worker=_worker)
    report = orch.run(docs, Config(output_dir=tmp_path / "out", jobs=2), progress=events.append)
    assert [r.status for r in report.results] == ["success", "failed", "success"]
    assert "RuntimeError: boom" in report.results[1].errors[0].message
    assert orch.summary.succeeded == 2 and orch.summary.failed == 1
    assert [e.kind for e in events].count("done") == 3
    assert events[-1].completed == 3 and events[-1].total == 3
