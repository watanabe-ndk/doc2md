"""Unit/integration tests for shared-assets-overwrite-fix (task 3.4).

Complements the exploration and preservation tests with the per-document
``assets/<stem>/`` layout: path generators, writer edge cases, chunk references,
nested output directories, same-stem skipping and the killed-worker cleanup.

**Validates: Requirements 2.4, 2.6, 2.7, 3.1, 3.3, 3.5**
"""

from __future__ import annotations

import io
import os
import re
import time
from pathlib import Path
from urllib.parse import unquote

import pytest
from PIL import Image

from doc2md.config import Config
from doc2md.figures.extractor import extract_figures
from doc2md.figures.pipeline import process_figures
from doc2md.orchestrator import ConversionOrchestrator, convert_document
from doc2md.output_writer import write_document_output

from test_figure_extractor import _fig, _model, _png as _fig_png
from test_pdf_ocr_integration import _Engine, _ctx
from doc2md.ocr.engine import OcrLine
from doc2md.ocr.pdf_integration import PdfOcrIntegration

_IMG_REF = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def _bytes(tag: str) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + tag.encode("utf-8")


def _write(out: Path, stem: str, images: dict[str, bytes], *, overwrite: bool = False, rel: str = ""):
    base = out / rel if rel else out
    text = f"# {stem}\n\n" + "".join(f"![f](assets/{stem}/{n})\n" for n in images)
    return write_document_output(text, images, base / f"{stem}.md", overwrite=overwrite)


# ------------------------------------------------------------ path generators


def test_extract_figures_with_assets_subdir():
    m = _model([_fig(1, data=_fig_png())])
    r = extract_figures(m, "png", assets_subdir="doc")
    assert m.figures[0].relative_path == "assets/doc/p003-001.png"
    assert list(r.files) == ["p003-001.png"]


def test_extract_figures_without_assets_subdir_keeps_flat_form():
    m = _model([_fig(1, data=_fig_png())])
    extract_figures(m, "png")
    assert m.figures[0].relative_path == "assets/p003-001.png"


def test_process_figures_passes_assets_subdir():
    m = _model([_fig(1, data=_fig_png())])
    process_figures(m, assets_subdir="doc")
    assert m.figures[0].relative_path == "assets/doc/p003-001.png"


def test_pdf_ocr_integration_assets_subdir():
    integ = PdfOcrIntegration(
        Config(), engine=_Engine([OcrLine("高", 0.95)]), assets_subdir="doc"
    )
    blocks = integ.hook(_ctx(2))
    assert blocks[0].source_page_image_relative_path == "assets/doc/p002-scan.png"
    assert list(integ.assets) == ["p002-scan.png"]


# ------------------------------------------------------------ writer behavior


def test_two_documents_written_in_sequence_keep_own_subdirs(tmp_path):
    _write(tmp_path, "a", {"x.png": _bytes("a")})
    _write(tmp_path, "b", {"x.png": _bytes("b")})
    assert (tmp_path / "assets" / "a" / "x.png").read_bytes() == _bytes("a")
    assert (tmp_path / "assets" / "b" / "x.png").read_bytes() == _bytes("b")


def test_rewrite_without_images_removes_only_own_subdir(tmp_path):
    _write(tmp_path, "a", {"x.png": _bytes("a")})
    _write(tmp_path, "b", {"y.png": _bytes("b")})
    res = _write(tmp_path, "a", {}, overwrite=True)
    assert res.status == "written"
    assert not (tmp_path / "assets" / "a").exists()
    assert (tmp_path / "assets" / "b" / "y.png").read_bytes() == _bytes("b")


def test_empty_parent_assets_is_removed(tmp_path):
    _write(tmp_path, "a", {"x.png": _bytes("a")})
    _write(tmp_path, "a", {}, overwrite=True)
    assert not (tmp_path / "assets").exists()


def test_imageless_first_write_creates_no_assets(tmp_path):
    _write(tmp_path, "a", {})
    assert not (tmp_path / "assets").exists()


def test_legacy_flat_files_are_preserved(tmp_path):
    legacy = tmp_path / "assets"
    legacy.mkdir()
    (legacy / "p001-001.png").write_bytes(_bytes("legacy"))
    _write(tmp_path, "a", {"x.png": _bytes("a")})
    _write(tmp_path, "a", {}, overwrite=True)
    assert (legacy / "p001-001.png").read_bytes() == _bytes("legacy")
    assert not (legacy / "a").exists()


@pytest.mark.parametrize("stem", ["my doc", "報告書(最終)", "a (1)"])
def test_stem_with_space_paren_japanese_resolves(tmp_path, stem):
    imgs = {"p001-001.png": _bytes(stem)}
    res = write_document_output(
        f"![f](assets/{stem}/p001-001.png)\n", imgs, tmp_path / f"{stem}.md"
    )
    assert res.status == "written"
    assert res.assets_dir == tmp_path / "assets" / stem
    assert (res.assets_dir / "p001-001.png").read_bytes() == imgs["p001-001.png"]


def test_nested_relative_directory_layout(tmp_path):
    _write(tmp_path, "x", {"p001-001.png": _bytes("x")}, rel="sub")
    assert (tmp_path / "sub" / "assets" / "x" / "p001-001.png").is_file()
    assert not (tmp_path / "assets").exists()


# ------------------------------------------------------------ integration


def _docx_with_figure(path: Path, paragraphs: int = 1) -> Path:
    docx = pytest.importorskip("docx")
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "red").save(buf, "PNG")
    png = path.parent / f"{path.stem}.png"
    png.write_bytes(buf.getvalue())
    d = docx.Document()
    for i in range(paragraphs):
        d.add_paragraph(f"本文 {i} " + "あ" * 200)
    d.add_picture(str(png))
    d.add_paragraph("図1 題", style="Caption")
    for i in range(paragraphs):
        d.add_paragraph(f"後続 {i} " + "い" * 200)
    d.save(path)
    return path


def test_chunk_files_reference_per_document_assets(tmp_path):
    src = _docx_with_figure(tmp_path / "doc one.docx", paragraphs=4)
    out = tmp_path / "out"
    res = convert_document(src, tmp_path, Config(output_dir=out, overwrite=True, chunk_size=300))
    assert res.status == "success", res.errors
    chunks = [p for p in out.glob("doc one-*.md")]
    assert chunks, "expected chunk files"
    refs = [r for p in chunks for r in _IMG_REF.findall(p.read_text(encoding="utf-8"))]
    assert refs
    for p in chunks:
        for r in _IMG_REF.findall(p.read_text(encoding="utf-8")):
            assert unquote(r).startswith("assets/doc one/")
            assert (p.parent / unquote(r)).is_file()


def test_convert_document_into_subdirectory_of_input(tmp_path):
    root = tmp_path / "in"
    (root / "sub").mkdir(parents=True)
    src = _docx_with_figure(root / "sub" / "x.docx")
    out = tmp_path / "out"
    res = convert_document(src, root, Config(output_dir=out, overwrite=True))
    assert res.status == "success", res.errors
    md = (out / "sub" / "x.md").read_text(encoding="utf-8")
    refs = _IMG_REF.findall(md)
    assert refs and all(r.startswith("assets/x/") for r in refs)
    assert all((out / "sub" / r).is_file() for r in refs)


def test_same_stem_second_document_is_skipped_without_overwrite(tmp_path):
    first = _docx_with_figure(tmp_path / "a.docx")
    out = tmp_path / "out"
    r1 = convert_document(first, tmp_path, Config(output_dir=out))
    assert r1.status == "success", r1.errors
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    other = tmp_path / "other"
    other.mkdir()
    # Same stem, different source file (a.docx and a.pdf collide on a.md / assets/a/).
    second = _docx_with_figure(other / "a.docx", paragraphs=3)
    r2 = convert_document(second, other, Config(output_dir=out))
    assert any("スキップ" in w.message or "skip" in w.message.lower() for w in r2.warnings), r2.warnings
    after = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert before == after


def test_remove_outputs_since_keeps_other_documents_assets(tmp_path):
    out = tmp_path / "out"
    _write(out, "a", {"x.png": _bytes("a")})
    _write(out, "b", {"x.png": _bytes("b")})
    since = time.time() - 5
    (out / ".doc2md-tmp-zzz").mkdir()
    cfg = Config(output_dir=out)
    ConversionOrchestrator._remove_outputs_since(tmp_path / "b.docx", tmp_path, cfg, since)
    assert not (out / "b.md").exists()
    assert not (out / "assets" / "b").exists()
    assert not (out / ".doc2md-tmp-zzz").exists()
    assert (out / "a.md").is_file()
    assert (out / "assets" / "a" / "x.png").read_bytes() == _bytes("a")


def test_remove_outputs_since_ignores_old_subdir(tmp_path):
    out = tmp_path / "out"
    _write(out, "a", {"x.png": _bytes("a")})
    old = time.time() - 3600
    for p in (out / "assets" / "a", out / "assets" / "a" / "x.png", out / "a.md"):
        os.utime(p, (old, old))
    ConversionOrchestrator._remove_outputs_since(
        tmp_path / "a.docx", tmp_path, Config(output_dir=out), time.time()
    )
    assert (out / "assets" / "a" / "x.png").is_file()
    assert (out / "a.md").is_file()
