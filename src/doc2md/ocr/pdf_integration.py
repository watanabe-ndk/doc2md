"""OCR integration for PDF Scanned_Pages (Req 7.1, 7.3, 7.7-7.10, 1.15, 16.11, 16.14-16.18).

``PdfOcrIntegration.hook`` is passed to ``PdfParser(scanned_page_hook=...)``.
After parsing, call ``finalize(model)`` to copy warnings and OCR metadata into
the DocumentModel. ``assets`` holds the saved page images (file name -> bytes)
for the Assets_Directory; ``excluded_locations`` lists the pages whose OCR
output must be skipped by the Fidelity check, and ``ocr_records`` feeds the
Conversion_Report.
"""

from __future__ import annotations

import io
from typing import Any, Callable

from doc2md.config import Config
from doc2md.errors import (
    MissingOptionalDependencyError,
    OcrEngineNotInstalledError,
    OcrModelNotFoundError,
    UnsupportedLanguageError,
)
from doc2md.figures.extractor import ASSETS_DIR_NAME
from doc2md.model import (
    Block,
    CharConfidence,
    DocumentModel,
    FigurePosition,
    ImageRef,
    OcrExcludedRun,
    OcrReportRecord,
    OcrTextBlock,
    Warning,
)
from doc2md.ocr.engine import OcrEngine, OcrLine, build_ocr_engine
from doc2md.ocr.text_normalize import normalize_ocr_line
from doc2md.parsers.pdf_parser import ScannedPageContext

DEFAULT_CONFIDENCE_THRESHOLD = 0.80
DEFAULT_OCR_EXCLUDE_THRESHOLD = 0.50

# Errors that make the engine unusable for the whole run (not just one page).
_ENGINE_ERRORS = (
    MissingOptionalDependencyError,
    OcrEngineNotInstalledError,
    OcrModelNotFoundError,
    UnsupportedLanguageError,
)


class PdfOcrIntegration:
    def __init__(
        self,
        config: Config,
        engine: OcrEngine | None = None,
        engine_factory: Callable[[Config], OcrEngine] = build_ocr_engine,
        threshold: float | None = None,
        assets_subdir: str | None = None,
        exclude_threshold: float | None = None,
    ) -> None:
        self.config = config
        self.exclude_threshold = (
            exclude_threshold
            if exclude_threshold is not None
            else getattr(config, "ocr_exclude_threshold", DEFAULT_OCR_EXCLUDE_THRESHOLD)
        )
        self._assets_subdir = assets_subdir
        self.threshold = (
            threshold
            if threshold is not None
            else getattr(config, "fidelity_confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)
        )
        self._engine = engine
        self._engine_factory = engine_factory
        self._engine_error: str | None = None
        self.assets: dict[str, bytes] = {}
        self.warnings: list[Warning] = []
        self.ocr_records: list[OcrReportRecord] = []
        self.excluded_locations: list[str] = []
        self.used = False
        self.languages: list[str] = []

    # ------------------------------------------------------------ engine
    def _get_engine(self) -> OcrEngine | None:
        """Build the engine once. Returns None (with ``_engine_error`` set) if unusable."""
        if self._engine is not None:
            return self._engine
        if self._engine_error is not None:
            return None
        try:
            self._engine = self._engine_factory(self.config)
        except _ENGINE_ERRORS as exc:
            self._engine_error = str(exc)
        return self._engine

    # ------------------------------------------------------------ hook
    def hook(self, ctx: ScannedPageContext) -> list[Block] | None:
        number = ctx.page_number
        label = f"page {number}"

        if not self.config.ocr_enabled:
            self.warnings.append(
                Warning(f"ページ {number} はテキストレイヤがないScanned_Pageですが、--no-ocr のためOCRを実行しません", label)
            )
            return None

        try:
            image = ctx.render_image(200)
            image_path = self._save_page_image(number, image)
        except Exception as exc:
            self.warnings.append(Warning(f"ページ {number} の画像化に失敗しました: {exc}", label))
            return None

        engine = self._get_engine()
        if engine is None:
            return self._fallback(number, label, image_path, self._engine_error or "")

        try:
            result = engine.recognize(image, self.config.ocr_lang)
        except _ENGINE_ERRORS as exc:
            self._engine_error = str(exc)
            return self._fallback(number, label, image_path, self._engine_error)
        except Exception as exc:  # page-level failure: continue with the next page
            return self._fallback(number, label, image_path, f"OCRに失敗しました: {exc}")

        # Normalize whitespace once for every engine; confidences are unchanged.
        result.lines = [OcrLine(normalize_ocr_line(line.text), line.confidence) for line in result.lines]

        confidences = [
            CharConfidence(
                text_excerpt=line.text,
                confidence=line.confidence,
                below_threshold=line.confidence < self.threshold,
                excluded=line.confidence < self.exclude_threshold,
            )
            for line in result.lines
        ]
        kept_texts: list[str] = []
        excluded_runs: list[OcrExcludedRun] = []
        in_run = False
        for c in confidences:
            if c.excluded:
                if in_run:
                    excluded_runs[-1].line_count += 1
                else:
                    excluded_runs.append(OcrExcludedRun(len(kept_texts), 1))
                    in_run = True
            else:
                kept_texts.append(c.text_excerpt)
                in_run = False
        excluded_count = sum(1 for c in confidences if c.excluded)
        if excluded_count:
            self.warnings.append(
                Warning(
                    f"ページ {number} のOCR結果に信頼度が閾値 {self.exclude_threshold:.2f} 未満の行が"
                    f" {excluded_count} 件あり、本文から除外しました",
                    label,
                )
            )
        low = [c for c in confidences if c.below_threshold and not c.excluded]
        if low:
            self.warnings.append(
                Warning(
                    f"ページ {number} のOCR結果に信頼度が閾値 {self.threshold:.2f} 未満の行が"
                    f" {len(low)} 件あります",
                    label,
                )
            )
        if not result.lines:
            self.warnings.append(Warning(f"ページ {number} のOCRで文字を認識できませんでした", label))

        self.used = True
        if result.language not in self.languages:
            self.languages.append(result.language)
        self.excluded_locations.append(label)
        self.ocr_records.append(
            OcrReportRecord(
                page_number=number,
                language=result.language,
                confidences=confidences,
                excluded_from_fidelity_check=True,
            )
        )
        return [
            OcrTextBlock(
                page_number=number,
                language=result.language,
                text="\n".join(kept_texts),
                char_confidences=confidences,
                source_page_image_relative_path=image_path,
                excluded_runs=excluded_runs,
                exclude_threshold=self.exclude_threshold,
            )
        ]

    # ------------------------------------------------------------ helpers
    def _save_page_image(self, number: int, image: Any) -> str:
        name = f"p{number:03d}-scan.png"
        buf = io.BytesIO()
        image.save(buf, format="PNG")
        self.assets[name] = buf.getvalue()
        prefix = f"{ASSETS_DIR_NAME}/{self._assets_subdir}" if self._assets_subdir else ASSETS_DIR_NAME
        return f"{prefix}/{name}"

    def _fallback(self, number: int, label: str, image_path: str, reason: str) -> list[Block]:
        """OCR unavailable or failed: reference the saved page image and continue (Req 7.8-7.10)."""
        # Engine errors already carry the install / setup-ocr guidance in ``reason``.
        self.warnings.append(
            Warning(f"ページ {number} をOCRできないため画像として保存しました: {reason}", label)
        )
        return [
            ImageRef(
                figure_id=f"p{number:03d}-scan",
                alt_text=f"ページ {number} (スキャン画像)",
                relative_path=image_path,
                caption=None,
                context_before=None,
                context_after=None,
                position=FigurePosition(container=label, order_in_container=1),
            )
        ]

    # ------------------------------------------------------------ finalize
    def finalize(self, model: DocumentModel) -> None:
        """Copy warnings and OCR metadata into the parsed model."""
        model.warnings.extend(self.warnings)
        if self.used:
            model.metadata.ocr_used = True
            for lang in self.languages:
                if lang not in model.metadata.ocr_languages:
                    model.metadata.ocr_languages.append(lang)
            model.metadata.ocr_fidelity_disclaimer = True


__all__ = ["DEFAULT_CONFIDENCE_THRESHOLD", "PdfOcrIntegration"]
