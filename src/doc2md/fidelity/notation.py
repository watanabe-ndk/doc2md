"""Converter_Notation とエスケープ規則(要件16.3, 16.4, 16.5, 16.7, 16.20)。

本モジュールでは本文文字列に対して文字を変える処理(strip / lower / upper /
unicodedata.normalize / 全角半角変換)を一切呼び出さない。
"""

from __future__ import annotations

import html
import re

# 適用順に並べる。バックスラッシュを最初にエスケープする。
# "<br>" 原文は "\<br>" にして、改行由来の "<br>" と区別できるようにする。
ESCAPE_RULES: list[tuple[str, str]] = [
    ("\\", "\\\\"),
    ("|", "\\|"),
    ("<br>", "\\<br>"),
    ("\n", "<br>"),
]

_BR = "<br>"

# Grid_Sheet のラベル値連結に使う区切り(Converter_Notation)。
GRID_LABEL_SEPARATOR = ": "


def escape_for_table_cell(text: str) -> str:
    """ESCAPE_RULES を順に適用する。"""
    for src, dst in ESCAPE_RULES:
        text = text.replace(src, dst)
    return text


def unescape_from_table_cell(escaped: str) -> str:
    """escape_for_table_cell の逆変換。

    置換の逆順適用では原文由来の "<br>" や "\\|" と区別できないため、
    左から右への1パス走査で復元する。
    ``\\`` に続く1文字はその文字そのもの、エスケープされていない "<br>" は改行。
    """
    out: list[str] = []
    i = 0
    n = len(escaped)
    while i < n:
        ch = escaped[i]
        if ch == "\\" and i + 1 < n:
            out.append(escaped[i + 1])
            i += 2
        elif escaped.startswith(_BR, i):
            out.append("\n")
            i += len(_BR)
        else:
            out.append(ch)
            i += 1
    return "".join(out)


# --- Converter_Notation の認識パターン -------------------------------------

_COMMENT_LINE = re.compile(r"^<!--.*-->$")
_PLACEHOLDER_LINE = re.compile(r"^> \[(?:Figure抽出失敗|テキスト出力不可|出力不可|図形の関係)[:：].*\]$")
_IMAGE_REF = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_TABLE_SEPARATOR = re.compile(r"^\|(?: ?:?-{3,}:? ?\|)+$")
_HEADING_PREFIX = re.compile(r"^#{1,6} ")
_LIST_MARKER = re.compile(r"^[ \t]*(?:[-*+]|\d+\.) ")
_SHAPE_COMMENT = re.compile(r"^<!-- shape: .*-->$")


def _split_table_row(line: str) -> list[str]:
    """``| a | b |`` 形式の行をセル(エスケープ済み)に分割する。

    エスケープされていない "|" のみを区切りとし、各セル前後の
    書式用空白1個を除去する(スライスのみ。本文の空白は変更しない)。
    """
    body = line[1:-1] if line.endswith("|") and not _ends_with_escaped_pipe(line) else line[1:]
    cells: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            buf.append(body[i : i + 2])
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf))
    result = []
    for cell in cells:
        if cell.startswith(" "):
            cell = cell[1:]
        if cell.endswith(" "):
            cell = cell[:-1]
        result.append(cell)
    return result


def _ends_with_escaped_pipe(line: str) -> bool:
    """行末の "|" が直前のバックスラッシュ列でエスケープされているか。"""
    count = 0
    i = len(line) - 2
    while i >= 0 and line[i] == "\\":
        count += 1
        i -= 1
    return count % 2 == 1


def _is_table_row(line: str) -> bool:
    return len(line) >= 2 and line.startswith("|") and line.endswith("|")


def _drop_front_matter(lines: list[str]) -> list[str]:
    if lines and lines[0] == "---":
        for idx in range(1, len(lines)):
            if lines[idx] == "---":
                return lines[idx + 1 :]
    return lines


# --- レンダラのインライン記法(strip_inline_markup=True のときのみ除去) --------

_VISION_START = re.compile(r"^<!-- auto-generated: ")
_VISION_END = re.compile(r"^<!-- auto-generated-end: ")
_HTML_STRUCT_LINE = re.compile(r"^</?(?:table|tr)>$")
_HTML_CELL_LINE = re.compile(r'^<(th|td)(?: colspan="\d+")?(?: rowspan="\d+")?>(.*)</\1>$')
_FOOTNOTE_LINE = re.compile(r"^\[\^[^\]]*\]: ")
_LINK = re.compile(r"\[([^\[\]]*)\]\([^()\s]*\)")
_EMPHASIS_3 = re.compile(r"\*\*\*(\S(?:[^*]*\S)?)\*\*\*")
_EMPHASIS_2 = re.compile(r"\*\*(\S(?:[^*]*\S)?)\*\*")
_EMPHASIS_1 = re.compile(r"\*(\S(?:[^*]*\S)?)\*")


def _strip_inline(line: str) -> str:
    """リンク `[t](url)` と強調 `***t***` / `**t**` / `*t*` の記号を除去する。"""
    line = _LINK.sub(r"\1", line)
    line = _EMPHASIS_3.sub(r"\1", line)
    line = _EMPHASIS_2.sub(r"\1", line)
    return _EMPHASIS_1.sub(r"\1", line)


def strip_converter_notation(
    markdown: str,
    *,
    strip_grid_label_separator: bool = False,
    strip_inline_markup: bool = False,
) -> str:
    """Markdown 全文から Converter_Notation を除去し、復元テキストを返す。

    除去対象: Front_Matter、HTMLコメント行(ページ区切り・メタデータブロック・
    見出しレベル記録)、プレースホルダ行、画像参照、表の罫線(区切り行・外枠・
    セル区切り。セルは1セル1行で出力しReversible_Escapeを復元)、見出し `#`、
    リストマーカー、Grid_Sheet のラベル値区切り「: 」。

    Grid_Sheet の「: 」は通常文中の「: 」と構文上区別できないため、
    ``strip_grid_label_separator=True`` のとき各行の最初の「: 」のみ除去する。
    ただし ``<!-- shape: ... -->`` の次の行から次の空行までは図形テキストなので除去しない。
    図形の関係行(``> [図形の関係: A → B]``)は全体を除去する。

    ``strip_inline_markup=True`` のとき、レンダラが付与する次の記法も除去する
    (本文中の同形の文字列と構文上区別できないため既定は無効)。
    強調 `*` / `**` / `***`、リンク `[t](url)`、脚注行 `[^id]: ...`(独立抽出の対象外)、
    HTML表(`<table>` `<tr>` と `<th>`/`<td>` のタグ。セル本文はHTMLエスケープと `<br>` を復元)、
    視覚モデルの自動生成ブロック(`auto-generated` コメント間の引用行。原文に存在しない)。
    """
    lines = _drop_front_matter(markdown.split("\n"))
    out: list[str] = []
    in_vision = False
    in_shape = False  # 位置コメントの次の行から次の空行まで(図形テキスト)
    for line in lines:
        if line == "":
            in_shape = False
        elif _SHAPE_COMMENT.match(line):
            in_shape = True
        if strip_inline_markup:
            if _VISION_START.match(line):
                in_vision = True
                continue
            if _VISION_END.match(line):
                in_vision = False
                continue
            if in_vision:
                continue
            if _HTML_STRUCT_LINE.match(line) or _FOOTNOTE_LINE.match(line):
                continue
            cell_match = _HTML_CELL_LINE.match(line)
            if cell_match:
                out.append(html.unescape(cell_match.group(2).replace("<br>", "\n")))
                continue
        if _COMMENT_LINE.match(line) or _PLACEHOLDER_LINE.match(line):
            continue
        if _TABLE_SEPARATOR.match(line):
            continue
        if _is_table_row(line):
            for cell in _split_table_row(line):
                out.append(unescape_from_table_cell(cell))
            continue
        line = _IMAGE_REF.sub("", line)
        line, n_heading = _HEADING_PREFIX.subn("", line, count=1)
        if not n_heading:
            # 見出し本文の「1. 」は原文の採番なので除かない。
            line = _LIST_MARKER.sub("", line, count=1)
        if strip_inline_markup:
            line = _strip_inline(line)
        if strip_grid_label_separator and not in_shape:
            line = line.replace(GRID_LABEL_SEPARATOR, "", 1)
        out.append(line)
    return "\n".join(out)
