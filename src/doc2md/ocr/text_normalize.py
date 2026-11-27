"""Normalization of OCR line text (spec ocr-output-fixes, fix 2).

Tesseract returns Japanese as short word fragments joined by spaces. This
removes whitespace runs (line breaks excluded) that sit between
(Japanese, Japanese), (Japanese, ASCII alnum) or (ASCII alnum, Japanese).
Everything else is left unchanged.
"""

from __future__ import annotations

import re

# Japanese characters: hiragana, katakana (incl. U+30FC, U+30FB), half-width
# katakana, CJK ideographs (extensions/compatibility), U+3005, CJK symbols and
# punctuation (U+3001-303F; U+3000 ideographic space excluded), full-width forms.
_J = (
    "\u3001-\u303f"
    "\u3040-\u309f"
    "\u30a0-\u30ff"
    "\u3400-\u4dbf"
    "\u4e00-\u9fff"
    "\uf900-\ufaff"
    "\uff01-\uff60"
    "\uff66-\uff9f"
    "\uffe0-\uffe6"
    "\U00020000-\U0002fa1f"
)
_A = "A-Za-z0-9"
_WS = r"[^\S\r\n]+"

_RE_JJ_JA = re.compile(rf"(?<=[{_J}]){_WS}(?=[{_J}{_A}])")
_RE_AJ = re.compile(rf"(?<=[{_A}]){_WS}(?=[{_J}])")


def normalize_ocr_line(text: str) -> str:
    """Remove spaces between Japanese characters and next to ASCII alphanumerics."""
    text = _RE_JJ_JA.sub("", text)
    return _RE_AJ.sub("", text)


__all__ = ["normalize_ocr_line"]
