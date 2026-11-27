"""OCR engines: RapidOCR (default) and Tesseract (optional)."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from typing import Any, Protocol

from doc2md.config import Config
from doc2md.errors import (
    MissingOptionalDependencyError,
    OcrEngineNotInstalledError,
    OcrModelNotFoundError,
    UnsupportedLanguageError,
)
from doc2md.ocr.model_cache import SETUP_OCR_HINT_JA, models_available

__all__ = [
    "OcrEngine",
    "OcrLine",
    "OcrResult",
    "RapidOcrEngine",
    "SUPPORTED_LANGUAGES",
    "TesseractOcrEngine",
    "build_ocr_engine",
]

SUPPORTED_LANGUAGES = ("jpn", "eng", "jpn+eng")

RAPIDOCR_INSTALL = 'pip install "doc2md[ocr]"'
TESSERACT_INSTALL = 'pip install "doc2md[ocr-tesseract]"'


@dataclass
class OcrLine:
    text: str
    confidence: float  # 0.0 - 1.0 (OCR_Confidence per line)


@dataclass
class OcrResult:
    language: str
    lines: list[OcrLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


class OcrEngine(Protocol):
    def recognize(self, image: Any, lang: str) -> OcrResult: ...


def _check_language(lang: str, available: tuple[str, ...] = SUPPORTED_LANGUAGES) -> None:
    if lang not in SUPPORTED_LANGUAGES or lang not in available:
        raise UnsupportedLanguageError(
            f"OCR言語 {lang!r} は利用できません(利用可能: {', '.join(available)})"
        )


def _require_package(module: str, package: str, command: str) -> None:
    try:
        found = importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        raise MissingOptionalDependencyError(
            f"OCRに必要なパッケージ {package} がインストールされていません。"
            f"次のコマンドで導入してください: {command}"
        )


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


class RapidOcrEngine:
    """Default engine based on rapidocr-onnxruntime (no OS binaries needed)."""

    name = "rapidocr"

    def __init__(self) -> None:
        _require_package("rapidocr_onnxruntime", "rapidocr-onnxruntime", RAPIDOCR_INSTALL)
        self._ocr: Any = None

    def _get_ocr(self) -> Any:
        if self._ocr is None:
            if not models_available("rapidocr"):
                # No network access here; the user must run setup-ocr.
                raise OcrModelNotFoundError(SETUP_OCR_HINT_JA)
            try:
                from rapidocr_onnxruntime import RapidOCR  # type: ignore
            except ImportError as exc:
                raise MissingOptionalDependencyError(
                    "OCRに必要なパッケージ rapidocr-onnxruntime を読み込めません。"
                    f"次のコマンドで導入してください: {RAPIDOCR_INSTALL}"
                ) from exc
            self._ocr = RapidOCR()
        return self._ocr

    def recognize(self, image: Any, lang: str) -> OcrResult:
        _check_language(lang)
        ocr = self._get_ocr()
        import numpy as np  # installed together with onnxruntime

        array = np.asarray(image.convert("RGB"))
        raw, _elapsed = ocr(array)
        lines: list[OcrLine] = []
        for item in raw or []:
            # item = [box, text, score]; score may be a str in some versions.
            text = str(item[1])
            try:
                score = _clamp(float(item[2]))
            except (TypeError, ValueError):
                score = 0.0
            lines.append(OcrLine(text, score))
        return OcrResult(language=lang, lines=lines)


class TesseractOcrEngine:
    """Optional engine using pytesseract (needs the Tesseract binary on the OS)."""

    name = "tesseract"

    def __init__(self) -> None:
        _require_package("pytesseract", "pytesseract", TESSERACT_INSTALL)

    def recognize(self, image: Any, lang: str) -> OcrResult:
        import pytesseract  # type: ignore

        _check_language(lang)
        try:
            installed = set(pytesseract.get_languages(config=""))
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrEngineNotInstalledError(
                "Tesseract 本体がインストールされていません。"
                "OSのパッケージ管理でTesseract(日本語データ jpn を含む)を導入し、"
                f"Pythonパッケージは {TESSERACT_INSTALL} で導入してください。"
            ) from exc
        needed = lang.split("+")
        missing = [code for code in needed if code not in installed]
        if missing:
            raise UnsupportedLanguageError(
                f"Tesseractに言語データがありません: {', '.join(missing)}"
            )
        try:
            data = pytesseract.image_to_data(
                image, lang=lang, output_type=pytesseract.Output.DICT
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrEngineNotInstalledError(
                "Tesseract 本体がインストールされていません。"
                f"導入後、必要なら {TESSERACT_INSTALL} も実行してください。"
            ) from exc

        grouped: dict[tuple[int, int, int], list[tuple[str, float]]] = {}
        for i, word in enumerate(data["text"]):
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                continue
            if conf < 0 or word == "":
                continue
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            grouped.setdefault(key, []).append((word, conf / 100.0))
        lines = [
            OcrLine(
                " ".join(w for w, _ in words),
                _clamp(sum(c for _, c in words) / len(words)),
            )
            for _, words in sorted(grouped.items())
        ]
        return OcrResult(language=lang, lines=lines)


def build_ocr_engine(config: Config) -> OcrEngine:
    """Create the engine selected by ``config.ocr_engine`` (1:1 mapping).

    Raises MissingOptionalDependencyError when the engine's Python package is absent.
    """
    if config.ocr_engine == "rapidocr":
        return RapidOcrEngine()
    if config.ocr_engine == "tesseract":
        return TesseractOcrEngine()
    raise ValueError(f"未対応のOCRエンジンです: {config.ocr_engine!r}")
