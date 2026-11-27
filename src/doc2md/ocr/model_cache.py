"""OCR model cache: offline presence check and the downloader Protocol.

Presence checks never touch the network. Downloaders may only be invoked from the
``setup-ocr`` path via :func:`download_models`; during a convert run the
``forbid_network_during_convert`` guard blocks the call.
"""

from __future__ import annotations

import importlib.util
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from doc2md.net_guard import forbid_network_during_convert

__all__ = [
    "DownloadResult",
    "ModelDownloader",
    "SETUP_OCR_HINT_JA",
    "bundled_model_dir",
    "download_models",
    "model_cache_dir",
    "models_available",
]

MODEL_DIR_ENV = "DOC2MD_OCR_MODEL_DIR"
_MODEL_SUFFIXES = (".onnx",)
RAPIDOCR_PACKAGE = "rapidocr_onnxruntime"

SETUP_OCR_HINT_JA = (
    "OCRモデルが見つかりません。`doc2md setup-ocr` を実行してモデルを取得してください。"
)


@dataclass(frozen=True)
class DownloadResult:
    success: bool
    message: str = ""
    saved_to: Path | None = None


class ModelDownloader(Protocol):
    """Fetches OCR models over the network. Only the setup-ocr command may call it."""

    def fetch(self, engine: str) -> DownloadResult: ...


def model_cache_dir() -> Path:
    """Local model cache directory (``DOC2MD_OCR_MODEL_DIR`` overrides the default)."""
    override = os.environ.get(MODEL_DIR_ENV)
    if override:
        return Path(override)
    return Path.home() / ".cache" / "doc2md" / "ocr"


def _has_model_files(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
        return any(
            p.is_file() and p.suffix.lower() in _MODEL_SUFFIXES
            for p in directory.rglob("*")
        )
    except OSError:
        return False


def bundled_model_dir() -> Path | None:
    """Directory of models shipped inside the rapidocr package, if any.

    Located via ``find_spec`` without importing the package. No network access.
    """
    try:
        spec = importlib.util.find_spec(RAPIDOCR_PACKAGE)
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.submodule_search_locations:
        return None
    for location in spec.submodule_search_locations:
        candidate = Path(location) / "models"
        if _has_model_files(candidate):
            return candidate
    return None


def models_available(engine: str, cache_dir: Path | None = None) -> bool:
    """Return True when the engine's models exist locally (bundled or cached).

    Never touches the network. Tesseract keeps its own language data, so it has
    no doc2md-managed model and is always reported as available here.
    """
    if engine == "tesseract":
        return True
    if engine != "rapidocr":
        return False
    if bundled_model_dir() is not None:
        return True
    return _has_model_files(cache_dir if cache_dir is not None else model_cache_dir())


def download_models(downloader: ModelDownloader, engine: str) -> DownloadResult:
    """Run the downloader. Blocked (NetworkDuringConvertError) during convert."""
    return forbid_network_during_convert(lambda: downloader.fetch(engine))
