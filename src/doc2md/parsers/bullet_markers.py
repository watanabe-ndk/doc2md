"""箇条書きマーカー(「•」など)の共有ヘルパー。他のモジュールに依存しない。"""

from __future__ import annotations

MARKER_CHARS = frozenset("•・●○■◆▪◦‣–—-−")

_SEPARATORS = " \t"


def is_marker_only(text: str) -> bool:
    """空白を除くと箇条書き記号1文字だけなら真。"""
    stripped = text.strip()
    return len(stripped) == 1 and stripped in MARKER_CHARS


def split_leading_marker(text: str) -> tuple[str, str] | None:
    """`記号 + 空白/タブ + 本文` を (記号, 本文) に分ける。該当しなければ None。

    区切りのない `-5` や、本文が空の `• ` は対象にしない。
    """
    stripped = text.strip()
    if len(stripped) < 2 or stripped[0] not in MARKER_CHARS:
        return None
    if stripped[1] not in _SEPARATORS:
        return None
    body = stripped[1:].strip()
    if not body:
        return None
    return stripped[0], body
