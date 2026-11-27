"""``setup-ocr`` subcommand: the only path that fetches OCR models over the network."""

from __future__ import annotations

import sys
from typing import TextIO

from doc2md.config import Config
from doc2md.ocr.model_cache import (
    DownloadResult,
    ModelDownloader,
    download_models,
    model_cache_dir,
)

__all__ = ["run_setup_ocr"]


def run_setup_ocr(
    config: Config,
    downloader: ModelDownloader,
    *,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Fetch the selected engine's OCR models into the local cache.

    Prints success or failure in Japanese. Returns 0 on success, 1 on failure.
    """
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    engine = config.ocr_engine

    print(f"OCRモデルを取得しています(エンジン: {engine})...", file=out)
    try:
        result: DownloadResult = download_models(downloader, engine)
    except Exception as exc:  # network errors, guard errors, etc.
        print(f"OCRモデルの取得に失敗しました: {exc}", file=err)
        return 1

    if not result.success:
        detail = f": {result.message}" if result.message else ""
        print(f"OCRモデルの取得に失敗しました{detail}", file=err)
        return 1

    saved = result.saved_to if result.saved_to is not None else model_cache_dir()
    print(f"OCRモデルの取得が完了しました。保存先: {saved}", file=out)
    if result.message:
        print(result.message, file=out)
    return 0
