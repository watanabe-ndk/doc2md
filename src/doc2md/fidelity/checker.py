"""FidelityChecker: 独立抽出テキストと、記法除去後の復元テキストを比較する(要件16.8〜16.11、16.19)。

位置(シート名またはページ番号)単位に ``difflib.SequenceMatcher`` で文字単位の差分を取り、
``missing`` / ``extra`` / ``mismatch`` に分類する。比較対象の文字列には strip・正規化・
大文字小文字変換などを一切行わない。``autojunk=False`` と入力順の保持により結果は決定的。
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from doc2md.fidelity.notation import strip_converter_notation
from doc2md.model import FidelityDiff

OCR_TEXT_NAME = "OCR_Text"

# 抜粋の最大文字数。超える場合は先頭のみを切り出す(レポートの肥大化防止)。
_MAX_EXCERPT = 200


@dataclass
class FidelityResult:
    diffs: list[FidelityDiff] = field(default_factory=list)
    excluded_ranges: list[str] = field(default_factory=list)  # 検証対象外の名称と範囲


def format_excluded_range(location: str, name: str = OCR_TEXT_NAME) -> str:
    """検証対象外の記録文字列("OCR_Text: page 3" 形式)を作る。"""
    return f"{name}: {location}"


def _excerpt(text: str) -> str:
    return text if len(text) <= _MAX_EXCERPT else text[:_MAX_EXCERPT]


_LEADING_MARKER = re.compile(
    r"^[^\S\n]*(?:[•・●○■◆]|\d{1,3}(?:\.\d{1,3})*\.|\d{1,3}(?:\.\d{1,3})+)\s"
)


def normalize_for_fidelity(text: str) -> str:
    """Fidelity 比較用に、行頭の自動採番マーカーとすべての空白を除く。

    マーカーは箇条書き記号、または「1.」「1.2」「1.2.」形式の後に空白が続くもの。
    ドットを含まない数字(「2024 年」など)は除かない。
    """
    lines = [_LEADING_MARKER.sub("", line, count=1) for line in text.split("\n")]
    return "".join(ch for ch in "".join(lines) if not ch.isspace())


def _diff_texts(location: str, expected: str, actual: str) -> list[FidelityDiff]:
    """1つの位置について expected(独立抽出)と actual(復元)を比較する。

    比較前に両側へ ``normalize_for_fidelity`` を適用する。
    """
    expected = normalize_for_fidelity(expected)
    actual = normalize_for_fidelity(actual)
    if expected == actual:
        return []
    matcher = difflib.SequenceMatcher(None, expected, actual, autojunk=False)
    diffs: list[FidelityDiff] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        kind = {"delete": "missing", "insert": "extra", "replace": "mismatch"}[tag]
        diffs.append(
            FidelityDiff(
                kind=kind,  # type: ignore[arg-type]
                location=location,
                expected_excerpt=_excerpt(expected[i1:i2]),
                actual_excerpt=_excerpt(actual[j1:j2]),
            )
        )
    return diffs


def check_segments(
    independent_segments: Sequence[tuple[str, str]],
    restored_segments: Sequence[tuple[str, str]],
    *,
    excluded_locations: Iterable[str] = (),
    excluded_name: str = OCR_TEXT_NAME,
) -> FidelityResult:
    """位置単位の (位置名, テキスト) 列同士を比較する。差異0件でも結果を返す。

    ``excluded_locations`` に含まれる位置(OCR_Text が出力されたページ等)は比較せず、
    ``excluded_ranges`` に名称と範囲を1位置1要素で記録する(重複位置は1回のみ)。
    片側にしか存在しない位置は、全文を missing(独立側のみ)または extra(復元側のみ)とする。
    同名の位置が複数ある場合は出現順に連結して比較する。
    """
    excluded_order: list[str] = []
    for loc in excluded_locations:
        if loc not in excluded_order:
            excluded_order.append(loc)
    excluded_set = set(excluded_order)

    def collect(segments: Sequence[tuple[str, str]]) -> dict[str, str]:
        merged: dict[str, str] = {}
        for loc, text in segments:
            if loc in excluded_set:
                continue
            merged[loc] = merged[loc] + "\n" + text if loc in merged else text
        return merged

    expected_map = collect(independent_segments)
    actual_map = collect(restored_segments)

    diffs: list[FidelityDiff] = []
    for loc, expected in expected_map.items():
        if loc in actual_map:
            diffs.extend(_diff_texts(loc, expected, actual_map[loc]))
        elif expected != "":
            diffs.append(FidelityDiff("missing", loc, _excerpt(expected), ""))
    for loc, actual in actual_map.items():
        if loc not in expected_map and actual != "":
            diffs.append(FidelityDiff("extra", loc, "", _excerpt(actual)))

    return FidelityResult(
        diffs=diffs,
        excluded_ranges=[format_excluded_range(loc, excluded_name) for loc in excluded_order],
    )


def check(
    independent_text: str,
    rendered_markdown: str,
    excluded_ranges: list[str] | None = None,
    *,
    location: str = "document",
    strip_grid_label_separator: bool = False,
) -> FidelityResult:
    """独立抽出テキスト全体と ``strip_converter_notation(rendered_markdown)`` を比較する。

    位置分割が不要な場合の簡易 API。``excluded_ranges`` は検証対象外の名称と範囲を
    そのまま結果へ記録する。
    """
    restored = strip_converter_notation(
        rendered_markdown, strip_grid_label_separator=strip_grid_label_separator
    )
    return FidelityResult(
        diffs=_diff_texts(location, independent_text, restored),
        excluded_ranges=list(excluded_ranges or []),
    )


def is_strict_failure(result: FidelityResult, strict: bool) -> bool:
    """差異が1件以上かつ strict の場合のみ True(変換失敗扱い。要件16.10)。"""
    return strict and len(result.diffs) >= 1
