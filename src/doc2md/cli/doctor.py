"""``doc2md doctor``: diagnose the environment (Python, OCR deps/models, vision endpoint)."""

from __future__ import annotations

import importlib.util
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, TextIO

from doc2md.config import Config
from doc2md.errors import LoopbackViolationError
from doc2md.net_guard import LoopbackGuard
from doc2md.ocr.model_cache import models_available

__all__ = ["DoctorCheckResult", "format_report", "run_doctor", "doctor_main"]

MIN_PYTHON = (3, 10)
CONNECT_TIMEOUT_SEC = 3.0

VISION_INSTALL_STEPS = (
    "Ollama をインストールしてください(https://ollama.com/download)。"
    " 例: `ollama pull {model}` でモデルを取得し、`ollama serve` を起動します。"
    " 追加の Python 依存は `pip install \"doc2md[vision]\"` で導入します。"
)
VISION_OPTIONAL_NOTE = "視覚モデルは任意機能であり、既定で無効です(`--vision` 指定時のみ使用)。"


@dataclass
class DoctorCheckResult:
    name: str
    available: bool
    detail_ja: str
    install_command: str | None = None
    # Optional feature that is not enabled: reported, but not counted as missing.
    optional: bool = False

    @property
    def counts_as_missing(self) -> bool:
        return not self.available and not self.optional


Prober = Callable[[str, float], bool]


def _probe_endpoint(endpoint: str, timeout: float) -> bool:
    """Return True if something answers HTTP at the (already loopback-checked) endpoint."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(endpoint, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True  # the server answered
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _check_python() -> DoctorCheckResult:
    v = sys.version_info
    current = f"{v[0]}.{v[1]}.{v[2]}"
    need = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
    if (v[0], v[1]) >= MIN_PYTHON:
        return DoctorCheckResult("Python バージョン", True, f"Python {current} (要件: {need} 以上)")
    return DoctorCheckResult(
        "Python バージョン",
        False,
        f"Python {current} は要件 {need} 以上を満たしません",
        "uv python install 3.12",
    )


def _module_installed(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _check_ocr_dependency(engine: str) -> DoctorCheckResult:
    if engine == "tesseract":
        label, module, cmd = "pytesseract", "pytesseract", 'pip install "doc2md[ocr-tesseract]"'
    else:
        label, module, cmd = "rapidocr-onnxruntime", "rapidocr_onnxruntime", 'pip install "doc2md[ocr]"'
    name = f"OCR依存({engine})"
    if _module_installed(module):
        return DoctorCheckResult(name, True, f"{label} は導入済みです")
    return DoctorCheckResult(name, False, f"{label} が見つかりません", cmd)


def _check_ocr_models(engine: str) -> DoctorCheckResult:
    name = "OCRモデル"
    if engine == "tesseract":
        return DoctorCheckResult(
            name, True, "Tesseract は独自の言語データを使用するため doc2md 側のモデルは不要です"
        )
    if models_available(engine):
        return DoctorCheckResult(name, True, "OCRモデルが見つかりました")
    return DoctorCheckResult(name, False, "OCRモデルが見つかりません", "doc2md setup-ocr")


def _check_vision(config: Config, prober: Prober) -> DoctorCheckResult:
    name = "視覚モデル接続"
    optional = not config.vision_enabled
    endpoint = config.vision_endpoint
    try:
        LoopbackGuard.check(endpoint)
    except LoopbackViolationError as exc:
        return DoctorCheckResult(
            name, False, f"エンドポイントを確認できません: {exc}", None, optional=optional
        )
    if prober(endpoint, CONNECT_TIMEOUT_SEC):
        return DoctorCheckResult(name, True, f"{endpoint} に接続できました", optional=optional)
    detail = f"{endpoint} に接続できません。{VISION_OPTIONAL_NOTE}"
    steps = VISION_INSTALL_STEPS.format(model=config.vision_model)
    return DoctorCheckResult(name, False, detail, steps, optional=optional)


def run_doctor(config: Config, prober: Prober | None = None) -> list[DoctorCheckResult]:
    """Run all four checks. No network access except the loopback vision endpoint."""
    probe = prober if prober is not None else _probe_endpoint
    return [
        _check_python(),
        _check_ocr_dependency(config.ocr_engine),
        _check_ocr_models(config.ocr_engine),
        _check_vision(config, probe),
    ]


def format_report(results: list[DoctorCheckResult]) -> str:
    lines = ["doc2md 環境診断", ""]
    for r in results:
        if r.available:
            status = "利用可能"
        elif r.optional:
            status = "不足(任意機能)"
        else:
            status = "不足"
        lines.append(f"[{status}] {r.name}: {r.detail_ja}")
    missing = [r for r in results if not r.available and r.install_command]
    if missing:
        lines += ["", "導入コマンド:"]
        for r in missing:
            lines.append(f"  - {r.name}: {r.install_command}")
    n_missing = sum(1 for r in results if r.counts_as_missing)
    lines.append("")
    lines.append(
        f"不足している項目が {n_missing} 件あります。" if n_missing else "必要な環境は揃っています。"
    )
    return "\n".join(lines)


def doctor_main(
    config: Config, out: TextIO | None = None, prober: Prober | None = None
) -> int:
    """Print the report to stdout; return 1 if any required item is missing, else 0."""
    results = run_doctor(config, prober)
    stream = out if out is not None else sys.stdout
    print(format_report(results), file=stream)
    return 1 if any(r.counts_as_missing for r in results) else 0
