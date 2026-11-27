"""Figure_Context の抽出(要件9.1〜9.4、9.6〜9.8)。

- キャプション: 直後ブロックが「図」「Figure」「Fig.」で始まる場合のみ採用(9.1、9.2)
- 前後段落: 各最大500文字(先頭から切り捨て)。文書の端では空(None)(9.3、9.4)
- 図形内テキスト: 読み順(上→下、左→右)(9.6)
- ラスター画像内テキスト: OCR利用可能時のみ実行し、30秒超で省略+警告(9.7、9.8)

本文文字列は切り出し(スライス)以外で変更しない(strip/normalize等を呼ばない)。
"""

from __future__ import annotations

import concurrent.futures
import io
from dataclasses import dataclass
from typing import Any, Sequence

from doc2md.model import Block, ImageRef, Paragraph, Section, Warning
from doc2md.ocr.engine import OcrEngine
from doc2md.parsers.pdf_layout import TextItem, sort_figure_text

__all__ = [
    "CAPTION_PREFIXES",
    "CONTEXT_MAX_CHARS",
    "OCR_TIMEOUT_SEC",
    "FigureContext",
    "OcrFigureResult",
    "apply_figure_context",
    "detect_caption",
    "extract_figure_context",
    "figure_shape_text",
    "ocr_figure_text",
]

CAPTION_PREFIXES = ("図", "Figure", "Fig.")
CONTEXT_MAX_CHARS = 500
OCR_TIMEOUT_SEC = 30.0


@dataclass
class FigureContext:
    caption: str | None
    before: str | None
    after: str | None


def _paragraph_text(block: Block | None) -> str | None:
    """段落ブロックの本文。段落でない、または空なら None。"""
    if not isinstance(block, Paragraph):
        return None
    text = "".join(run.text for run in block.runs)
    return text if text != "" else None


def _truncate(text: str | None, limit: int = CONTEXT_MAX_CHARS) -> str | None:
    if text is None:
        return None
    return text[:limit]


def detect_caption(next_block: Block | None) -> str | None:
    """直後ブロックが段落で、「図」「Figure」「Fig.」で始まればその全文を返す(要件9.1、9.2)。"""
    text = _paragraph_text(next_block)
    if text is None:
        return None
    if text.startswith(CAPTION_PREFIXES):
        return text
    return None


def extract_figure_context(blocks: Sequence[Block], index: int) -> FigureContext:
    """blocks[index] の図に対するキャプションと前後段落を返す。

    キャプションが採用された場合、「直後の段落」はキャプションの次のブロックを指す
    (キャプションと重複させない)。
    """
    before = _paragraph_text(blocks[index - 1]) if index > 0 else None
    nxt = blocks[index + 1] if index + 1 < len(blocks) else None
    caption = detect_caption(nxt)
    if caption is not None:
        after_block = blocks[index + 2] if index + 2 < len(blocks) else None
    else:
        after_block = nxt
    return FigureContext(
        caption=caption,
        before=_truncate(before),
        after=_truncate(_paragraph_text(after_block)),
    )


def apply_figure_context(section: Section) -> None:
    """セクション内の各 ImageRef に caption / context_before / context_after を設定する。

    既にパーサがキャプションを設定している場合は上書きせず、直後の段落も再採用しない。
    採用したキャプション段落は ``section.blocks`` から削除する(出力での重複を避ける)。
    """
    i = 0
    while i < len(section.blocks):
        block = section.blocks[i]
        if isinstance(block, ImageRef):
            ctx = extract_figure_context(section.blocks, i)
            adopted = block.caption is None and ctx.caption is not None
            if adopted:
                block.caption = ctx.caption
            block.context_before = ctx.before
            block.context_after = ctx.after
            if adopted:
                del section.blocks[i + 1]
        i += 1


def figure_shape_text(items: Sequence[TextItem]) -> list[str]:
    """ベクター図形内テキストを読み順(上→下、左→右)で返す(要件9.6)。"""
    return [item.text for item in sort_figure_text(items)]


@dataclass
class OcrFigureResult:
    text: str | None  # 省略時は None
    warning: Warning | None = None


def _to_image(image: Any) -> Any:
    if isinstance(image, (bytes, bytearray)):
        from PIL import Image

        img = Image.open(io.BytesIO(bytes(image)))
        img.load()
        return img
    return image


def ocr_figure_text(
    image: Any,
    engine: OcrEngine | None,
    lang: str,
    *,
    location: str | None = None,
    timeout_sec: float = OCR_TIMEOUT_SEC,
) -> OcrFigureResult:
    """ラスター画像内テキストをOCRで抽出する(要件9.7、9.8)。

    engine が None(OCR無効・利用不可)の場合は何も実行せず省略する。
    timeout_sec を超えた場合・OCR失敗時は結果を省略し、警告を返す。
    """
    if engine is None:
        return OcrFigureResult(None)
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        future = executor.submit(lambda: engine.recognize(_to_image(image), lang))
        try:
            result = future.result(timeout=timeout_sec)
        except concurrent.futures.TimeoutError:
            future.cancel()
            return OcrFigureResult(
                None,
                Warning(
                    f"図内テキストのOCRが{timeout_sec:g}秒以内に完了しなかったため、結果を省略しました",
                    location,
                ),
            )
        except Exception as exc:  # noqa: BLE001 - OCR失敗は警告にして継続
            return OcrFigureResult(
                None,
                Warning(f"図内テキストのOCRに失敗したため、結果を省略しました: {exc}", location),
            )
        return OcrFigureResult(result.text)
    finally:
        # タイムアウト後も待たずに戻る(実行中スレッドの完了は待たない)
        executor.shutdown(wait=False)
