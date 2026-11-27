"""Concrete ModelDownloader for the ``setup-ocr`` command.

This is the only code that opens a connection to an external host. It must be
invoked through :func:`doc2md.ocr.model_cache.download_models` so that the
``forbid_network_during_convert`` guard applies.

Assumption: when ``rapidocr-onnxruntime`` already ships its models inside the
package, nothing is downloaded. Otherwise the PP-OCRv4 ONNX files are fetched
over HTTPS from ``MODEL_URLS`` into ``model_cache_dir()``.
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

from doc2md.ocr.model_cache import (
    DownloadResult,
    bundled_model_dir,
    model_cache_dir,
)

__all__ = ["MODEL_URLS", "RapidOcrModelDownloader"]

_BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/master/onnx/PP-OCRv4"
MODEL_URLS: Mapping[str, str] = {
    "ch_PP-OCRv4_det_infer.onnx": f"{_BASE}/det/ch_PP-OCRv4_det_infer.onnx",
    "ch_PP-OCRv4_rec_infer.onnx": f"{_BASE}/rec/ch_PP-OCRv4_rec_infer.onnx",
    "ch_ppocr_mobile_v2.0_cls_infer.onnx": f"{_BASE}/cls/ch_ppocr_mobile_v2.0_cls_infer.onnx",
}
_TIMEOUT_SEC = 60.0
_CHUNK = 1 << 20

Opener = Callable[[str, float], "object"]


def _default_open(url: str, timeout: float):  # noqa: ANN202
    return urllib.request.urlopen(url, timeout=timeout)  # noqa: S310 - https URL constants only


class RapidOcrModelDownloader:
    """Fetches RapidOCR model files into the local cache directory."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        urls: Mapping[str, str] | None = None,
        opener: Callable | None = None,
    ) -> None:
        self._cache_dir = cache_dir
        self._urls = dict(urls if urls is not None else MODEL_URLS)
        self._open = opener or _default_open

    def fetch(self, engine: str) -> DownloadResult:
        if engine == "tesseract":
            return DownloadResult(
                True, "Tesseract は独自の言語データを使うため、doc2md 側のモデル取得は不要です"
            )
        if engine != "rapidocr":
            return DownloadResult(False, f"未対応のOCRエンジンです: {engine}")

        bundled = bundled_model_dir()
        if bundled is not None:
            return DownloadResult(
                True, "OCRモデルは rapidocr-onnxruntime に同梱されているため、取得は不要です", bundled
            )

        target = self._cache_dir if self._cache_dir is not None else model_cache_dir()
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return DownloadResult(False, f"保存先を作成できません: {target} ({exc})")

        for name, url in self._urls.items():
            if not url.lower().startswith("https://"):
                return DownloadResult(False, f"HTTPS以外のURLは使用できません: {url}")
            dest = target / name
            if dest.is_file() and dest.stat().st_size > 0:
                continue
            tmp = target / f".{name}.part"
            try:
                with self._open(url, _TIMEOUT_SEC) as resp, open(tmp, "wb") as f:  # type: ignore[attr-defined]
                    while True:
                        block = resp.read(_CHUNK)
                        if not block:
                            break
                        f.write(block)
                if tmp.stat().st_size == 0:
                    raise OSError("取得したファイルが空です")
                os.replace(tmp, dest)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                return DownloadResult(False, f"{name} を取得できませんでした: {exc}")
        return DownloadResult(True, "", target)
