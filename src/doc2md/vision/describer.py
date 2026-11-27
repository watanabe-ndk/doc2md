"""Optional local vision model client (Ollama-compatible API, loopback only)."""

from __future__ import annotations

import base64
import importlib.util
import math
import sys
from typing import Any, TextIO

from doc2md.config import Config
from doc2md.errors import (
    ConfigValidationError,
    LoopbackViolationError,
    MissingOptionalDependencyError,
    VisionConnectionError,
    VisionTimeoutError,
)
from doc2md.model import ReportEntry, VisionDescription
from doc2md.net_guard import LoopbackGuard

__all__ = [
    "VISION_INSTALL",
    "VisionDescriber",
    "VisionRun",
    "build_vision_describer",
    "validate_timeout",
]

VISION_INSTALL = 'pip install "doc2md[vision]"'
MIN_TIMEOUT_SEC = 1
MAX_TIMEOUT_SEC = 600
DEFAULT_PROMPT = (
    "この図の内容を日本語で簡潔に説明してください。"
    "図に含まれる文字は、読み取れる範囲でそのまま記載してください。"
)


def validate_timeout(value: Any) -> float:
    """Return the timeout if it is a number within 1-600 seconds, else raise (Req 10.9, 10.11)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigValidationError(
            f"vision_timeout_sec は数値で指定してください: {value!r}"
        )
    if math.isnan(value) or not (MIN_TIMEOUT_SEC <= value <= MAX_TIMEOUT_SEC):
        raise ConfigValidationError(
            f"vision_timeout_sec は {MIN_TIMEOUT_SEC}〜{MAX_TIMEOUT_SEC} 秒の範囲で指定してください: {value!r}"
        )
    return value


def _require_httpx() -> Any:
    try:
        found = importlib.util.find_spec("httpx") is not None
    except (ImportError, ValueError):
        found = False
    if not found:
        raise MissingOptionalDependencyError(
            "視覚モデルに必要なパッケージ httpx がインストールされていません。"
            f"次のコマンドで導入してください: {VISION_INSTALL}"
        )
    import httpx

    return httpx


class VisionDescriber:
    """Calls the local vision model once per figure.

    The endpoint is checked with LoopbackGuard before any connection is made.
    """

    def __init__(
        self,
        endpoint: str,
        model: str,
        timeout_sec: float,
        guard: type[LoopbackGuard] | LoopbackGuard = LoopbackGuard,
        *,
        client: Any = None,
        prompt: str = DEFAULT_PROMPT,
    ) -> None:
        self._httpx = _require_httpx()
        self.timeout_sec = validate_timeout(timeout_sec)
        guard.check(endpoint)  # raises LoopbackViolationError before any I/O
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self._guard = guard
        self._prompt = prompt
        self._client = client
        self.call_count = 0

    def describe(self, image_bytes: bytes) -> str:
        """Return the generated description for one figure (one HTTP call)."""
        httpx = self._httpx
        self._guard.check(self.endpoint)  # always re-checked immediately before connecting
        payload = {
            "model": self.model,
            "prompt": self._prompt,
            "images": [base64.b64encode(image_bytes).decode("ascii")],
            "stream": False,
        }
        url = f"{self.endpoint}/api/generate"
        self.call_count += 1
        try:
            if self._client is not None:
                response = self._client.post(url, json=payload, timeout=self.timeout_sec)
            else:
                with httpx.Client(timeout=self.timeout_sec) as client:
                    response = client.post(url, json=payload)
            response.raise_for_status()
            data = response.json()
        except httpx.ConnectTimeout as exc:
            raise VisionConnectionError(f"視覚モデルに接続できません: {self.endpoint}") from exc
        except httpx.TimeoutException as exc:
            raise VisionTimeoutError(
                f"視覚モデルの応答が {self.timeout_sec} 秒以内に得られませんでした"
            ) from exc
        except (httpx.TransportError, httpx.HTTPStatusError, ValueError) as exc:
            raise VisionConnectionError(
                f"視覚モデルの呼び出しに失敗しました: {self.endpoint} ({exc})"
            ) from exc
        text = data.get("response") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise VisionConnectionError("視覚モデルの応答形式が不正です")
        return text


class VisionRun:
    """Per-document driver: one call per figure, warnings collected, failures isolated."""

    def __init__(
        self,
        describer: VisionDescriber,
        *,
        stderr: TextIO | None = None,
    ) -> None:
        self.describer = describer
        self.warnings: list[ReportEntry] = []
        self.model_used: str | None = None  # for DocumentMetadata.vision_model
        self._stderr = stderr
        self._connection_warned = False
        self._connection_failed = False

    def describe_figure(
        self, figure_id: str, image_bytes: bytes, *, page_number: int | None = None,
        sheet_name: str | None = None,
    ) -> VisionDescription | None:
        """Describe one figure; return None (continuing the conversion) on any failure."""
        if self._connection_failed:
            return None  # the single connection warning was already emitted (Req 10.7)
        try:
            text = self.describer.describe(image_bytes)
        except VisionTimeoutError:
            self._record(
                f"Figure {figure_id}: 視覚モデルの説明文生成がタイムアウトしたため説明文を省略しました"
                f"({self.describer.timeout_sec}秒)",
                page_number,
                sheet_name,
            )
            return None
        except VisionConnectionError as exc:
            self._connection_failed = True
            if not self._connection_warned:
                self._connection_warned = True
                message = f"視覚モデルへの接続に失敗しました。説明文なしで続行します: {exc}"
                print(f"警告: {message}", file=self._stderr or sys.stderr)
                self._record(message, page_number, sheet_name)
            return None
        self.model_used = self.describer.model
        return VisionDescription(figure_id=figure_id, text=text, model=self.describer.model)

    def _record(self, message: str, page_number: int | None, sheet_name: str | None) -> None:
        self.warnings.append(
            ReportEntry(message=message, sheet_name=sheet_name, page_number=page_number)
        )


def build_vision_describer(
    config: Config, *, stderr: TextIO | None = None
) -> VisionDescriber | None:
    """Create a describer from Config, or None when disabled or rejected.

    A rejected endpoint or timeout prints an error and returns None so the conversion
    continues without the vision model (Req 1.6, 10.8, 10.11). Missing httpx raises
    MissingOptionalDependencyError so the CLI can stop before converting (Req 1.9).
    """
    if not config.vision_enabled:
        return None
    err = stderr or sys.stderr
    _require_httpx()
    try:
        return VisionDescriber(
            config.vision_endpoint, config.vision_model, config.vision_timeout_sec
        )
    except LoopbackViolationError as exc:
        print(
            f"エラー: 視覚モデルのエンドポイントはローカルホストではないため使用しません: {exc}",
            file=err,
        )
    except ConfigValidationError as exc:
        print(f"エラー: 視覚モデルの設定値が不正なため使用しません: {exc}", file=err)
    return None
