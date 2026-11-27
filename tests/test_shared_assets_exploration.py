"""Bug condition exploration for shared-assets-overwrite-fix (Property 1).

Several documents written into the same output directory must each keep their
own images: every image reference starts with ``assets/<stem>/``, resolves to an
existing file, and that file holds the document's own image data.

These tests encode the EXPECTED behavior, so they FAIL on the unfixed code
(failure confirms the bug) and pass once it is fixed.

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 2.1, 2.2, 2.3, 2.4, 2.5, 2.6**
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from doc2md.config import Config
from doc2md.orchestrator import convert_document
from doc2md.output_writer import write_document_output

_IMG_REF = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")


def _png(tag: str) -> bytes:
    """Small PNG-like payload whose content differs per ``tag``."""
    return b"\x89PNG\r\n\x1a\n" + tag.encode("utf-8")


def _md(stem: str, names: list[str], prefix: str = "assets/") -> str:
    lines = [f"# {stem}", ""]
    lines += [f"![fig]({prefix}{n})" for n in names]
    return "\n".join(lines) + "\n"


def _write(out: Path, stem: str, images: dict[str, bytes], *, overwrite: bool = False, md: str | None = None):
    """Write a document the way the orchestrator does today (``assets/<name>`` refs)."""
    # Expected behavior: refs point at assets/<stem>/<name>. The orchestrator passes
    # the rendered Markdown, whose refs come from the image-path generators; the
    # direct-writer tests use the expected post-fix form.
    text = md if md is not None else _md(stem, list(images), prefix=f"assets/{stem}/")
    return write_document_output(text, images, out / f"{stem}.md", overwrite=overwrite)


def _problems(out: Path, stem: str, expected: dict[str, bytes]) -> list[str]:
    """Return a list of violations of the per-document image contract for ``stem``."""
    md_path = out / f"{stem}.md"
    problems: list[str] = []
    refs = _IMG_REF.findall(md_path.read_text(encoding="utf-8"))
    for ref in refs:
        ref = unquote(ref)
        if not ref.startswith(f"assets/{stem}/"):
            problems.append(f"{stem}.md: ref {ref!r} does not start with assets/{stem}/")
        target = md_path.parent / ref
        if not target.is_file():
            problems.append(f"{stem}.md: ref {ref!r} target does not exist")
            continue
        name = Path(ref).name
        if name in expected and target.read_bytes() != expected[name]:
            problems.append(f"{stem}.md: ref {ref!r} content differs from own image")
    return problems


def _assert_ok(problems: list[str]) -> None:
    assert not problems, "\n".join(problems)


def test_later_document_does_not_delete_earlier_images(tmp_path):
    a = {"p001-001.png": _png("a1")}
    b = {"p001-002.png": _png("b2")}
    _write(tmp_path, "a", a)
    _write(tmp_path, "b", b)
    _assert_ok(_problems(tmp_path, "a", a) + _problems(tmp_path, "b", b))


def test_same_named_images_are_not_mixed_up(tmp_path):
    a = {"p001-scan.png": _png("A-page")}
    b = {"p001-scan.png": _png("B-page")}
    _write(tmp_path, "a", a)
    _write(tmp_path, "b", b)
    _assert_ok(_problems(tmp_path, "a", a) + _problems(tmp_path, "b", b))


def test_imageless_document_keeps_earlier_images(tmp_path):
    a = {"p001-001.png": _png("a1")}
    _write(tmp_path, "a", a)
    _write(tmp_path, "b", {})
    _assert_ok(_problems(tmp_path, "a", a))


def test_overwrite_replaces_only_own_images(tmp_path):
    a = {"p001-001.png": _png("a1")}
    b = {"p001-002.png": _png("b2")}
    _write(tmp_path, "a", a)
    _write(tmp_path, "b", b)
    a2 = {"p001-001.png": _png("a1-new")}
    _write(tmp_path, "a", a2, overwrite=True)
    _assert_ok(_problems(tmp_path, "a", a2) + _problems(tmp_path, "b", b))


# ------------------------------------------------------------------ reproduction


def _blank_pdf(shades: list[int]) -> bytes:
    """Text-less (scanned-looking) PDF; each page is a distinct filled gray block."""
    n = len(shades)
    streams = [
        f"{s / 255:.3f} g 100 100 300 300 re f".encode() for s in shades
    ]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
    ]
    for i, stream in enumerate(streams):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 400] "
            f"/Contents {4 + 2 * i} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1))
    for off in offsets:
        out.write(b"%010d 00000 n \n" % off)
    out.write(
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    )
    return out.getvalue()


def test_three_scanned_pdfs_converted_into_one_output_dir(tmp_path):
    pytest.importorskip("pdfplumber")
    pytest.importorskip("pypdfium2")
    src = tmp_path / "in"
    src.mkdir()
    stems = ["s01", "s02", "s03"]
    for k, stem in enumerate(stems):
        (src / f"{stem}.pdf").write_bytes(
            _blank_pdf([20 + 25 * k + 3 * p for p in range(8)])
        )

    def cfg(out: Path) -> Config:
        # OCR enabled but the engine is unavailable -> page images are referenced.
        return Config(output_dir=out, overwrite=True, ocr_engine="tesseract", ocr_lang="xx_unavailable")

    # Reference: each document converted alone into its own output directory.
    expected: dict[str, dict[str, bytes]] = {}
    for stem in stems:
        solo = tmp_path / f"solo-{stem}"
        res = convert_document(src / f"{stem}.pdf", src, cfg(solo))
        assert res.status == "success", res.errors
        imgs = {p.name: p.read_bytes() for p in solo.rglob("*.png")}
        assert imgs, "reference conversion produced no page images"
        expected[stem] = imgs

    shared = tmp_path / "shared"
    for stem in stems:
        res = convert_document(src / f"{stem}.pdf", src, cfg(shared))
        assert res.status == "success", res.errors

    problems: list[str] = []
    for stem in stems:
        assert _IMG_REF.search((shared / f"{stem}.md").read_text(encoding="utf-8")), stem
        problems += _problems(shared, stem, expected[stem])
    _assert_ok(problems)
