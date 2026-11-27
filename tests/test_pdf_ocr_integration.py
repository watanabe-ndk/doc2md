from datetime import datetime
from pathlib import Path

from doc2md.config import Config
from doc2md.errors import MissingOptionalDependencyError, OcrModelNotFoundError
from doc2md.model import (
    DocumentMetadata,
    DocumentModel,
    ImageRef,
    OcrTextBlock,
)
from doc2md.ocr.engine import OcrLine, OcrResult
from doc2md.ocr.model_cache import SETUP_OCR_HINT_JA
from doc2md.ocr.pdf_integration import PdfOcrIntegration
from doc2md.parsers.pdf_parser import ScannedPageContext


class _Image:
    def save(self, buf, format=None):
        buf.write(b"PNGDATA")


def _ctx(n=1):
    return ScannedPageContext(page_number=n, render_image=lambda dpi=200: _Image())


class _Engine:
    def __init__(self, lines=None, error=None):
        self.lines = lines or []
        self.error = error

    def recognize(self, image, lang):
        if self.error:
            raise self.error
        return OcrResult(language=lang, lines=self.lines)


def _model():
    meta = DocumentMetadata("a.pdf", "pdf", datetime.now(), "0")
    return DocumentModel(Path("a.pdf"), "pdf", meta)


def test_ocr_success_marks_low_confidence_and_metadata():
    integ = PdfOcrIntegration(Config(), engine=_Engine([OcrLine("高", 0.95), OcrLine("低", 0.5)]))
    blocks = integ.hook(_ctx(2))
    assert isinstance(blocks[0], OcrTextBlock)
    assert blocks[0].source_page_image_relative_path == "assets/p002-scan.png"
    assert [c.below_threshold for c in blocks[0].char_confidences] == [False, True]
    assert "p002-scan.png" in integ.assets
    assert integ.excluded_locations == ["page 2"]
    model = _model()
    integ.finalize(model)
    assert model.metadata.ocr_used and model.metadata.ocr_languages == ["jpn+eng"]
    assert any("閾値" in w.message for w in model.warnings)


def test_no_ocr_warns_with_page_number():
    integ = PdfOcrIntegration(Config(ocr_enabled=False), engine=_Engine())
    assert integ.hook(_ctx(3)) is None
    assert "3" in integ.warnings[0].message and not integ.used


def test_model_missing_saves_image_and_continues():
    integ = PdfOcrIntegration(Config(), engine=_Engine(error=OcrModelNotFoundError(SETUP_OCR_HINT_JA)))
    for n in (1, 2):
        blocks = integ.hook(_ctx(n))
        assert isinstance(blocks[0], ImageRef)
    assert len(integ.assets) == 2
    assert "setup-ocr" in integ.warnings[0].message
    assert not integ.used


def test_engine_not_installed_falls_back():
    def factory(cfg):
        raise MissingOptionalDependencyError("pip install doc2md[ocr]")

    integ = PdfOcrIntegration(Config(), engine_factory=factory)
    assert isinstance(integ.hook(_ctx())[0], ImageRef)


def test_page_failure_is_not_sticky():
    integ = PdfOcrIntegration(Config(), engine=_Engine(error=RuntimeError("boom")))
    assert isinstance(integ.hook(_ctx())[0], ImageRef)
    integ._engine = _Engine([OcrLine("x", 0.9)])
    assert isinstance(integ.hook(_ctx(2))[0], OcrTextBlock)
