import pytest

from doc2md.config import Config
from doc2md.errors import (
    MissingOptionalDependencyError,
    NetworkDuringConvertError,
    UnsupportedLanguageError,
)
from doc2md.net_guard import convert_context
from doc2md.ocr import engine as eng
from doc2md.ocr.engine import RapidOcrEngine, TesseractOcrEngine, build_ocr_engine
from doc2md.ocr.model_cache import DownloadResult, download_models, models_available


class _Downloader:
    def __init__(self):
        self.calls = 0

    def fetch(self, engine):
        self.calls += 1
        return DownloadResult(True)


def test_build_engine_maps_config(monkeypatch):
    monkeypatch.setattr(eng, "_require_package", lambda *a: None)
    assert isinstance(build_ocr_engine(Config()), RapidOcrEngine)
    assert isinstance(build_ocr_engine(Config(ocr_engine="tesseract")), TesseractOcrEngine)


def test_missing_dependency_message(monkeypatch):
    monkeypatch.setattr(eng.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(MissingOptionalDependencyError) as e:
        RapidOcrEngine()
    assert "rapidocr-onnxruntime" in str(e.value)
    assert 'pip install "doc2md[ocr]"' in str(e.value)


def test_unsupported_language(monkeypatch):
    monkeypatch.setattr(eng, "_require_package", lambda *a: None)
    with pytest.raises(UnsupportedLanguageError):
        RapidOcrEngine().recognize(None, "fra")


def test_models_available_offline(tmp_path, monkeypatch):
    monkeypatch.setattr("doc2md.ocr.model_cache.bundled_model_dir", lambda: None)
    assert not models_available("rapidocr", tmp_path)
    (tmp_path / "det.onnx").write_bytes(b"x")
    assert models_available("rapidocr", tmp_path)
    monkeypatch.setattr("doc2md.ocr.model_cache.bundled_model_dir", lambda: tmp_path)
    assert models_available("rapidocr", tmp_path / "none")


def test_downloader_blocked_during_convert():
    d = _Downloader()
    with convert_context():
        with pytest.raises(NetworkDuringConvertError):
            download_models(d, "rapidocr")
    assert d.calls == 0
    assert download_models(d, "rapidocr").success and d.calls == 1
