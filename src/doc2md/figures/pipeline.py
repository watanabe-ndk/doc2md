"""Figure pipeline: context extraction + image extraction on a DocumentModel.

Requirements: 8.1, 8.2, 8.8, 8.9, 8.14, 9.5, 9.9.

``process_figures`` fills every ``ImageRef`` of the model with alt text, a
relative path (``assets/...``), caption, Figure_Context (before/after) and keeps
the position info. It returns the image files to write plus aggregate data for
the Conversion_Report (figure count, width/height per figure).

The function does not touch the disk; call ``write_assets`` with ``result.files``.
"""

from __future__ import annotations

from doc2md.figures.context import apply_figure_context
from doc2md.figures.extractor import FigureExtractionResult, extract_figures
from doc2md.model import DocumentModel, FileResult, ImageRef

__all__ = ["FigurePipelineResult", "apply_figure_result", "process_figures"]

# The pipeline result is the extractor result (files, sizes, failures,
# figures_extracted); the alias keeps the public name stable.
FigurePipelineResult = FigureExtractionResult


def _fallback_alt(fig: ImageRef) -> str:
    """Alt text for figures whose parser supplied none (Req 8.8)."""
    if fig.alt_text and fig.alt_text.strip():
        return fig.alt_text
    if fig.caption and fig.caption.strip():
        return fig.caption
    return f"図 {fig.figure_id}"


def process_figures(
    model: DocumentModel,
    image_format: str = "png",
    assets_subdir: str | None = None,
) -> FigurePipelineResult:
    """Run context extraction (10.2) and image extraction (10.1) for ``model``.

    ``assets_subdir`` is passed to ``extract_figures``: relative paths become
    ``assets/<assets_subdir>/<name>`` (default ``assets/<name>``).

    Context is computed first, while the figure blocks still sit next to their
    neighbouring paragraphs; extraction may afterwards merge grouped figures or
    replace failed ones with placeholders.
    """
    for section in model.sections:
        apply_figure_context(section)
    result = extract_figures(model, image_format, assets_subdir)
    for fig in model.figures:
        fig.alt_text = _fallback_alt(fig)
    return result


def apply_figure_result(file_result: FileResult, result: FigurePipelineResult) -> None:
    """Record figure count and sizes in a FileResult (Req 8.14)."""
    file_result.figures_extracted = result.figures_extracted
    file_result.figure_sizes.extend(result.sizes)
    # Failed figures do not fail the file (Req 8.11): report them as warnings.
    file_result.warnings.extend(result.failures)
    # Captions of failed figures are not in the Markdown; record them (Req 2.15).
    file_result.exclusions.extend(result.exclusions)
