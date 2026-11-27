"""Bug condition exploration for ocr-output-fixes (fixes 1, 2 and 3).

These tests assert the EXPECTED (fixed) behaviour, so they fail on unfixed code.
A fake OCR engine is used; the PDF is generated in the test and has no text layer.

**Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.10, 2.11**
"""
import argparse
import io
import json
import re
from pathlib import Path

import pytest

from doc2md.chunk.chunker import chunk
from doc2md.config import Config, ConfigLoader
from doc2md.errors import ConfigValidationError
from doc2md.ocr.engine import OcrLine, OcrResult
from doc2md.ocr.pdf_integration import PdfOcrIntegration
from doc2md.parsers.pdf_parser import PdfParser
from doc2md.render.markdown_renderer import render

NOTE = "(図内の文字は判読できないため省略しました。ページ画像を参照してください)"
IMG = "![page 1](assets/doc/p001-scan.png)"


class _Image:
    def save(self, buf, format=None):
        buf.write(b"PNGDATA")


class _Engine:
    def __init__(self, lines, name="fake"):
        self.lines = lines
        self.name = name

    def recognize(self, image, lang):
        return OcrResult(language=lang, lines=list(self.lines))


def _scanned_pdf() -> bytes:
    """One page without a text layer (only a tiny image)."""
    content = b"q 100 0 0 80 100 200 cm /Im1 Do Q\n"
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 400] "
        b"/Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB "
        b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream",
    ]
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
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref))
    return out.getvalue()


def _convert(tmp_path, lines, name="fake"):
    path = tmp_path / "doc.pdf"
    path.write_bytes(_scanned_pdf())
    integ = PdfOcrIntegration(Config(), engine=_Engine(lines, name), assets_subdir="doc")
    # render_image of the real parser needs pypdfium; keep the real page image path logic
    model = PdfParser(scanned_page_hook=integ.hook).parse(path)
    integ.finalize(model)
    return model, integ, render(model)


def _body_lines(md):
    return md.split("\n")


def _comments(md, key):
    return [
        json.loads(m.group(1))
        for m in re.finditer(r"<!-- %s: (.*?) -->" % re.escape(key), md)
    ]


def test_visible_image_link_before_ocr_text(tmp_path):
    model, integ, md = _convert(tmp_path, [OcrLine("高い", 0.95)])
    assert isinstance(model.sections[0].blocks[0], object)
    lines = _body_lines(md)
    idx = next(i for i, l in enumerate(lines) if l.startswith("<!-- ocr-text:"))
    assert lines[idx - 1] == IMG
    assert md.count(IMG) == 1
    assert _comments(md, "ocr-text")[0]["source_page_image"] == "assets/doc/p001-scan.png"


@pytest.mark.parametrize(
    "src,expected",
    [
        ("な ぜ AI の 仕組 み を", "なぜAIの仕組みを"),
        ("セク ショ ン 2 : Al を 理解 する", "セクション2 : Alを理解する"),
        ("使え る 二 使い こなす", "使える二使いこなす"),
    ],
)
def test_japanese_spaces_removed_in_body_and_comment(tmp_path, src, expected):
    model, integ, md = _convert(tmp_path, [OcrLine(src, 0.6)])
    assert expected in md.split("\n")
    low = _comments(md, "ocr-low-confidence")
    assert low and all(expected in json.dumps(c, ensure_ascii=False) for c in low)
    assert src not in md
    assert integ.ocr_records[0].confidences[0].confidence == 0.6
    assert integ.ocr_records[0].confidences[0].text_excerpt == expected


def test_ascii_spaces_preserved_and_confidence_unchanged(tmp_path):
    # Mixed page: normalization applies but ASCII token spacing stays.
    model, integ, md = _convert(tmp_path, [OcrLine("(Operation Only) な ぜ", 0.9)])
    assert "(Operation Only) なぜ" in md.split("\n")
    assert integ.ocr_records[0].confidences[0].confidence == 0.9


def test_chunk_output_has_image_link(tmp_path):
    model, integ, md = _convert(tmp_path, [OcrLine("高い", 0.95)])
    chunks = chunk(md, model, Config(chunk_size=100000))
    ocr_chunks = [c for c in chunks if "ocr-text:" in c.body]
    assert ocr_chunks and all(IMG in c.body for c in ocr_chunks)


def test_engine_name_independent(tmp_path):
    for name in ("rapidocr", "tesseract"):
        _, _, md = _convert(tmp_path, [OcrLine("な ぜ", 0.95)], name=name)
        assert IMG in md and "なぜ" in md.split("\n")


GARBAGE1 = "Se) | EE em SoD GREE Tc AE TT a |"
GARBAGE2 = "RAEMS"


def _mixed_lines():
    return [OcrLine(GARBAGE1, 0.3), OcrLine(GARBAGE2, 0.3), OcrLine("中程度の行", 0.6), OcrLine("確かな行", 0.9)]


def test_low_confidence_lines_excluded(tmp_path):
    model, integ, md = _convert(tmp_path, _mixed_lines())
    assert GARBAGE1 not in md and GARBAGE2 not in md
    excl = _comments(md, "ocr-excluded")
    assert excl == [{"page": 1, "lines": 2, "reason": "low_confidence", "threshold": 0.5}]
    lines = _body_lines(md)
    i = next(i for i, l in enumerate(lines) if l.startswith("<!-- ocr-excluded:"))
    assert lines[i + 1] == NOTE
    # order preserved: excluded run, then 0.6 line, then 0.9 line
    assert lines.index("中程度の行") > i and lines.index("確かな行") > lines.index("中程度の行")
    low = _comments(md, "ocr-low-confidence")
    assert len(low) == 1 and "中程度の行" in json.dumps(low[0], ensure_ascii=False)
    assert "確かな行" not in json.dumps(low, ensure_ascii=False)
    # report keeps excluded lines with confidences, flagged as excluded
    confs = integ.ocr_records[0].confidences
    assert [c.confidence for c in confs] == [0.3, 0.3, 0.6, 0.9]
    assert [getattr(c, "excluded", None) for c in confs] == [True, True, False, False]
    warns = [w for w in model.warnings if "除外" in w.message]
    assert len(warns) == 1 and "2" in warns[0].message


def test_all_lines_excluded_keeps_image_link(tmp_path):
    model, integ, md = _convert(tmp_path, [OcrLine("zzz", 0.3), OcrLine("yyy", 0.3)])
    lines = [l for l in _body_lines(md) if l]
    i = next(i for i, l in enumerate(lines) if l == IMG)
    assert lines[i + 1].startswith("<!-- ocr-text:")
    assert lines[i + 2].startswith("<!-- ocr-excluded:")
    assert lines[i + 3] == NOTE
    assert lines[i + 4].startswith("<!-- ocr-text-end")


def test_exclusion_after_normalization(tmp_path):
    model, integ, md = _convert(
        tmp_path, [OcrLine("な ぜ AI の 仕組 み を", 0.9), OcrLine("ご み ゴ ミ", 0.2)]
    )
    assert "なぜAIの仕組みを" in md.split("\n")
    assert "ごみゴミ" not in md and "ご み ゴ ミ" not in md


def test_exclusion_chunk_output(tmp_path):
    model, integ, md = _convert(tmp_path, _mixed_lines())
    chunks = chunk(md, model, Config(chunk_size=100000))
    body = "\n".join(c.body for c in chunks)
    assert "ocr-excluded:" in body and NOTE in body and GARBAGE1 not in body


# ---------------------------------------------------------------- config
loader = ConfigLoader()


def test_config_default_threshold():
    assert Config().ocr_exclude_threshold == 0.50


@pytest.mark.parametrize("bad", [-0.01, 1.01, float("nan"), True, "0.5"])
def test_config_rejects_bad_values(bad):
    with pytest.raises(ConfigValidationError) as e:
        loader.load({"ocr_exclude_threshold": bad})
    assert "ocr_exclude_threshold" in str(e.value)


@pytest.mark.parametrize("good", [0, 1, 0.3])
def test_config_accepts_good_values(good):
    assert loader.load({"ocr_exclude_threshold": good}).ocr_exclude_threshold == good


def test_config_file_cli_precedence(tmp_path):
    y = tmp_path / "c.yaml"
    y.write_text("ocr_exclude_threshold: 0.2\n", encoding="utf-8")
    t = tmp_path / "c.toml"
    t.write_text("ocr_exclude_threshold = 0.3\n", encoding="utf-8")
    assert loader.load(argparse.Namespace(config=y)).ocr_exclude_threshold == 0.2
    assert loader.load(argparse.Namespace(config=t)).ocr_exclude_threshold == 0.3
    cfg = loader.load(argparse.Namespace(config=y, ocr_exclude_threshold=0.7))
    assert cfg.ocr_exclude_threshold == 0.7
