"""保存(Preservation)のプロパティテスト(ocr-output-fixes タスク2)。

バグ条件に当てはまらない入力の出力が、修正の前後で変わらないことを表明する。
修正前のコードで成功し、修正後も成功し続ける。

- 比較は、画像リンク(`![page N](...)`)と `ocr-excluded` を取り除いた形で行う(修正前にはどちらもない)
- 入力の OCR 行は、空白の正規化の対象にならないもの(ASCII の語、空白なしの日本語)に限る
- `exclude_threshold` 引数は、あれば 0 を渡し、なければ引数なしで呼ぶ(修正前の動作 = 閾値 0 の動作)

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10, 3.11, 3.12, 3.13, 3.14, 3.15, 3.16**
"""

from __future__ import annotations

import argparse
import inspect
import io
import json
import re
import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from doc2md.config import Config, ConfigLoader
from doc2md.errors import ConfigValidationError, OcrModelNotFoundError
from doc2md.model import ImageRef, OcrTextBlock
from doc2md.ocr.engine import OcrLine, OcrResult
from doc2md.ocr.pdf_integration import PdfOcrIntegration
from doc2md.parsers.pdf_parser import PdfParser
from doc2md.render.markdown_renderer import render

_SETTINGS = settings(max_examples=25, deadline=None)

_HAS_EXCLUDE_ARG = "exclude_threshold" in inspect.signature(PdfOcrIntegration.__init__).parameters


def _integ(engine, **kw) -> PdfOcrIntegration:
    """閾値 0(除外なし)の PdfOcrIntegration。修正前は引数なしで同じ動作になる。"""
    if _HAS_EXCLUDE_ARG:
        kw.setdefault("exclude_threshold", 0)
    return PdfOcrIntegration(Config(), engine=engine, **kw)


# --- PDF fixtures -------------------------------------------------------------------------


def _assemble(objs: list[bytes]) -> bytes:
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


def _pdf(page_contents: list[bytes]) -> bytes:
    """Each page: given content stream; image XObject Im1 and font F1 available."""
    pixels = bytes([255, 0, 0, 0, 255, 0, 0, 0, 255, 255, 255, 0])
    n = len(page_contents)
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    font_id = 3 + 2 * n
    img_id = font_id + 1
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode(),
    ]
    for i, content in enumerate(page_contents):
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Resources << /Font << /F1 {font_id} 0 R >> "
            f"/XObject << /Im1 {img_id} 0 R >> >> /Contents {4 + 2 * i} 0 R >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objs.append(
        b"<< /Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceRGB "
        b"/BitsPerComponent 8 /Length %d >>\nstream\n" % len(pixels) + pixels + b"\nendstream"
    )
    return _assemble(objs)


_SCAN = b"q 200 0 0 200 20 20 cm /Im1 Do Q\n"  # image only: no text layer
_TEXT = b"BT /F1 12 Tf 40 250 Td (Hello text layer) Tj ET\n"


class _Engine:
    def __init__(self, lines=None, error=None):
        self.lines = lines or []
        self.error = error

    def recognize(self, image, lang):
        if self.error:
            raise self.error
        return OcrResult(language=lang, lines=list(self.lines))


def _convert(pdf: bytes, integ: PdfOcrIntegration):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "doc.pdf"
        path.write_bytes(pdf)
        model = PdfParser(scanned_page_hook=integ.hook).parse(path)
    integ.finalize(model)
    return model, render(model)


def _strip_volatile(md: str) -> str:
    return "\n".join(ln for ln in md.split("\n") if not ln.startswith("converted_at:"))


_IMG_LINK = re.compile(r"^!\[page \d+\]\(.*\)$")


def _ocr_body(md: str) -> dict:
    """ocr-text と ocr-text-end の間を、本文行・低信頼度コメント・その他に分ける。"""
    lines = md.split("\n")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("<!-- ocr-text: "))
    end = next(i for i, ln in enumerate(lines) if ln.startswith("<!-- ocr-text-end"))
    inner = lines[start + 1 : end]
    low = [
        json.loads(ln[len("<!-- ocr-low-confidence: ") : -len(" -->")])
        for ln in inner
        if ln.startswith("<!-- ocr-low-confidence: ")
    ]
    body = [ln for ln in inner if not ln.startswith("<!--")]
    return {"start": lines[start], "end": lines[end], "low": low, "body": body}


# --- strategies ---------------------------------------------------------------------------

_ASCII_WORD = st.text(alphabet="ABCDEFGabcdefg0123456789", min_size=1, max_size=6)
_ASCII_LINE = st.lists(_ASCII_WORD, min_size=1, max_size=4).map(" ".join)  # single spaces, ASCII only
_JA_LINE = st.text(alphabet="あいうえお漢字仕組カタカナー、。", min_size=1, max_size=10)  # no whitespace
_LINE_TEXT = st.one_of(_ASCII_LINE, _JA_LINE)
_CONF = st.floats(min_value=0.5, max_value=1.0, allow_nan=False)
_CONF_ANY = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


def _lines(conf):
    return st.lists(st.builds(OcrLine, _LINE_TEXT, conf), min_size=1, max_size=6)


# --- 3.1 / 3.2: OCR できなかったページ -----------------------------------------------------


def test_unavailable_ocr_page_keeps_fallback_image_output():
    integ = _integ(_Engine(error=OcrModelNotFoundError("setup")))
    _, md = _convert(_pdf([_SCAN]), integ)
    assert "![page 1-001](assets/p001-scan.png)" in md
    assert '<!-- figure-id: "p001-scan" -->' in md
    assert md.count("p001-scan.png") == 1  # one image reference only
    assert not re.search(r"^!\[page 1\]\(", md, re.M)
    assert "ocr-text" not in md
    assert any("OCRできない" in w.message for w in integ.warnings)
    assert list(integ.assets) == ["p001-scan.png"]


def test_no_ocr_flag_keeps_placeholder_output():
    integ = PdfOcrIntegration(Config(ocr_enabled=False), engine=_Engine([OcrLine("x", 0.9)]))
    model, md = _convert(_pdf([_SCAN]), integ)
    assert not integ.assets and not integ.used
    assert "ocr-text" not in md and "ocr_used" not in md
    assert not re.search(r"^!\[page 1\]\(", md, re.M)
    assert any("--no-ocr" in w.message for w in model.warnings)


def test_page_failure_falls_back_and_next_page_ocr_works():
    class Flaky:
        def __init__(self):
            self.n = 0

        def recognize(self, image, lang):
            self.n += 1
            if self.n == 1:
                raise RuntimeError("boom")
            return OcrResult(language=lang, lines=[OcrLine("Next page", 0.95)])

    integ = _integ(Flaky())
    _, md = _convert(_pdf([_SCAN, _SCAN]), integ)
    assert "![page 1-001](assets/p001-scan.png)" in md
    assert '<!-- figure-id: "p001-scan" -->' in md
    assert _ocr_body(md)["body"] == ["Next page"]
    assert md.count("p001-scan.png") == 1


# --- 3.3 / 3.16: テキストレイヤのある PDF --------------------------------------------------


def test_text_layer_pdf_has_no_ocr_output():
    called = []

    class Spy:
        def recognize(self, image, lang):
            called.append(1)
            return OcrResult(language=lang, lines=[])

    integ = _integ(Spy())
    _, md = _convert(_pdf([_TEXT]), integ)
    assert not called and not integ.used and not integ.ocr_records
    assert "Hello text layer" in md
    assert "ocr-text" not in md and "ocr-excluded" not in md and "ocr_used" not in md
    assert not re.search(r"^!\[page \d+\]\(", md, re.M)


# --- 3.5 / 3.6 / 3.7: 行の本文 -------------------------------------------------------------


def test_known_unchanged_lines_pass_through():
    texts = [
        "(Operation Only) (Optimization & Troubleshooting)",
        " 先頭に空白",
        "末尾に空白 ",
        "を (Operation",
        "A & B",
    ]
    integ = _integ(_Engine([OcrLine(t, 0.9) for t in texts]))
    _, md = _convert(_pdf([_SCAN]), integ)
    assert _ocr_body(md)["body"] == texts


@_SETTINGS
@given(lines=_lines(_CONF_ANY))
def test_lines_kept_in_order_with_same_confidence_and_markers(lines):
    integ = _integ(_Engine(lines))
    model, md = _convert(_pdf([_SCAN]), integ)
    expected_text = [ln.text for ln in lines]
    parts = _ocr_body(md)
    assert parts["body"] == expected_text  # count, order, text unchanged (3.5, 3.6, 3.7)

    block = next(b for s in model.sections for b in s.blocks if isinstance(b, OcrTextBlock))
    assert block.text == "\n".join(expected_text)
    assert [c.confidence for c in block.char_confidences] == [ln.confidence for ln in lines]
    assert [c.text_excerpt for c in block.char_confidences] == expected_text
    assert [c.below_threshold for c in block.char_confidences] == [ln.confidence < 0.8 for ln in lines]

    rec = integ.ocr_records[0]
    assert [c.confidence for c in rec.confidences] == [ln.confidence for ln in lines]
    assert rec.excluded_from_fidelity_check is True

    low_lines = [ln for ln in lines if ln.confidence < 0.8]
    assert [d["text"] for d in parts["low"]] == [ln.text for ln in low_lines]
    assert [d["confidence"] for d in parts["low"]] == [ln.confidence for ln in low_lines]
    warns = [w for w in integ.warnings if "閾値" in w.message]
    assert len(warns) == (1 if low_lines else 0)
    if low_lines:
        assert f" {len(low_lines)} 件" in warns[0].message


# --- 3.8 / 3.14: 0.50 以上の行 -------------------------------------------------------------


@_SETTINGS
@given(lines=_lines(_CONF))
def test_lines_at_or_above_half_keep_marker_rules(lines):
    integ = _integ(_Engine(lines))
    _, md = _convert(_pdf([_SCAN]), integ)
    parts = _ocr_body(md)
    assert parts["body"] == [ln.text for ln in lines]
    marked = [d["text"] for d in parts["low"]]
    assert marked == [ln.text for ln in lines if ln.confidence < 0.80]
    assert "ocr-excluded" not in md  # 3.13


# --- 3.9 / 3.10 / 3.11: メタデータ ---------------------------------------------------------


def test_metadata_front_matter_and_fidelity_exclusion():
    integ = _integ(_Engine([OcrLine("Hello", 0.9)]), assets_subdir=None)
    model, md = _convert(_pdf([_SCAN]), integ)
    assert md.startswith("---\n")
    assert "ocr_used: true" in md and "jpn+eng" in md and "ocr_fidelity_disclaimer: true" in md
    parts = _ocr_body(md)
    meta = json.loads(parts["start"][len("<!-- ocr-text: ") : -len(" -->")])
    assert meta == {
        "origin": "ocr",
        "page": 1,
        "language": "jpn+eng",
        "source_page_image": "assets/p001-scan.png",
    }
    assert list(meta) == ["origin", "page", "language", "source_page_image"]
    assert parts["end"] == "<!-- ocr-text-end: 1 -->"
    assert integ.excluded_locations == ["page 1"]
    assert model.metadata.ocr_used and model.metadata.ocr_languages == ["jpn+eng"]
    assert list(integ.assets) == ["p001-scan.png"]  # saved once


@_SETTINGS
@given(lines=_lines(_CONF_ANY))
def test_same_input_twice_is_identical_except_timestamp(lines):
    _, a = _convert(_pdf([_SCAN]), _integ(_Engine(lines)))
    _, b = _convert(_pdf([_SCAN]), _integ(_Engine(lines)))
    assert _strip_volatile(a) == _strip_volatile(b)


# --- 3.12 / 3.13: 閾値 0 と全行が閾値以上 ---------------------------------------------------


@_SETTINGS
@given(lines=_lines(_CONF_ANY))
def test_threshold_zero_keeps_every_line_without_exclusion_output(lines):
    integ = _integ(_Engine(lines))  # exclude_threshold=0 when supported
    _, md = _convert(_pdf([_SCAN]), integ)
    assert _ocr_body(md)["body"] == [ln.text for ln in lines]
    assert "ocr-excluded" not in md
    assert "図内の文字は判読できないため省略しました" not in md
    assert all("除外" not in w.message for w in integ.warnings)
    assert len(integ.ocr_records[0].confidences) == len(lines)


@_SETTINGS
@given(lines=_lines(_CONF))
def test_all_lines_at_or_above_default_threshold_equal_threshold_zero_output(lines):
    default_integ = PdfOcrIntegration(Config(), engine=_Engine(lines))  # default 0.50 after the fix
    zero_integ = _integ(_Engine(lines))
    _, default_md = _convert(_pdf([_SCAN]), default_integ)
    _, zero_md = _convert(_pdf([_SCAN]), zero_integ)
    assert _strip_volatile(default_md) == _strip_volatile(zero_md)
    assert [(w.message, w.location_label if hasattr(w, "location_label") else None) for w in default_integ.warnings] == [
        (w.message, w.location_label if hasattr(w, "location_label") else None) for w in zero_integ.warnings
    ]
    assert default_integ.ocr_records == zero_integ.ocr_records


# --- 3.15: 既存の閾値 ----------------------------------------------------------------------

_loader = ConfigLoader()


def test_fidelity_confidence_threshold_default_and_cli():
    assert Config().fidelity_confidence_threshold == 0.80
    assert _loader.load(argparse.Namespace()).fidelity_confidence_threshold == 0.80
    cfg = _loader.load(argparse.Namespace(fidelity_confidence_threshold=0.3))
    assert cfg.fidelity_confidence_threshold == 0.3


@pytest.mark.parametrize("bad", [-0.01, 1.01, float("nan"), True, "0.5"])
def test_fidelity_confidence_threshold_validation_unchanged(bad):
    with pytest.raises(ConfigValidationError) as e:
        _loader.load({"fidelity_confidence_threshold": bad})
    assert "fidelity_confidence_threshold" in str(e.value)


@pytest.mark.parametrize("good", [0, 1, 0.5, 0.8])
def test_fidelity_confidence_threshold_accepts_range(good):
    assert _loader.load({"fidelity_confidence_threshold": good}).fidelity_confidence_threshold == good


def test_integration_threshold_follows_fidelity_setting():
    integ = _integ(_Engine([OcrLine("a", 0.7), OcrLine("b", 0.9)]))
    cfg_integ = PdfOcrIntegration(
        Config(fidelity_confidence_threshold=0.95),
        engine=_Engine([OcrLine("a", 0.7), OcrLine("b", 0.9)]),
        **({"exclude_threshold": 0} if _HAS_EXCLUDE_ARG else {}),
    )
    assert integ.threshold == 0.80
    assert cfg_integ.threshold == 0.95
    _, md = _convert(_pdf([_SCAN]), cfg_integ)
    assert [d["text"] for d in _ocr_body(md)["low"]] == ["a", "b"]


def test_page_image_model_types_unchanged():
    integ = _integ(_Engine(error=OcrModelNotFoundError("setup")))
    model, _ = _convert(_pdf([_SCAN]), integ)
    blocks = [b for s in model.sections for b in s.blocks]
    assert any(isinstance(b, ImageRef) and b.figure_id == "p001-scan" for b in blocks)
    assert not any(isinstance(b, OcrTextBlock) for b in blocks)
