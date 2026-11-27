"""Network guards: loopback-only endpoint check and no-download-during-convert."""

from __future__ import annotations

import contextlib
import contextvars
from typing import Any, Callable, Iterator
from urllib.parse import urlsplit

from doc2md.errors import LoopbackViolationError, NetworkDuringConvertError

__all__ = [
    "ALLOWED_HOSTS",
    "LoopbackGuard",
    "LoopbackViolationError",
    "NetworkDuringConvertError",
    "convert_context",
    "forbid_network_during_convert",
    "is_convert_active",
]

ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class LoopbackGuard:
    """Allows only loopback hosts. Never resolves DNS."""

    @staticmethod
    def check(endpoint: str) -> None:
        """Raise LoopbackViolationError unless the endpoint host is an allowed loopback host.

        Only the host part is lower-cased; it is then compared by exact match.
        """
        try:
            host = urlsplit(endpoint).hostname  # lower-cased, brackets removed
        except ValueError as exc:
            raise LoopbackViolationError(
                f"エンドポイントを解析できません: {endpoint!r}"
            ) from exc
        if host is None or host not in ALLOWED_HOSTS:
            raise LoopbackViolationError(
                f"ループバック以外のホストへは接続できません: {endpoint!r} "
                "(許可: localhost, 127.0.0.1, ::1)"
            )


_convert_active: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "doc2md_convert_active", default=False
)


@contextlib.contextmanager
def convert_context() -> Iterator[None]:
    """Mark the enclosed block as a convert run; downloaders are blocked inside it."""
    token = _convert_active.set(True)
    try:
        yield
    finally:
        _convert_active.reset(token)


def is_convert_active() -> bool:
    return _convert_active.get()


def forbid_network_during_convert(downloader_call: Callable[[], Any]) -> Any:
    """Run ``downloader_call`` unless a convert run is active.

    During convert, raise NetworkDuringConvertError without invoking the call.
    """
    if _convert_active.get():
        raise NetworkDuringConvertError(
            "convert 実行中はモデルの取得(ネットワークアクセス)を行えません。"
            "`doc2md setup-ocr` を実行してください。"
        )
    return downloader_call()
