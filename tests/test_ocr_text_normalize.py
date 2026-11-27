from hypothesis import given, settings
from hypothesis import strategies as st

from doc2md.ocr.text_normalize import normalize_ocr_line as n


def test_japanese_between_japanese_removed():
    assert n("な ぜ AI の 仕組 み を") == "なぜAIの仕組みを"
    assert n("使え る 二 使い こなす") == "使える二使いこなす"


def test_japanese_ascii_boundaries():
    assert n("セク ショ ン 2 : Al を 理解 する") == "セクション2 : Alを理解する"


def test_ascii_only_kept():
    assert n("Operation Only") == "Operation Only"
    assert n("(Optimization & Troubleshooting)") == "(Optimization & Troubleshooting)"


def test_ascii_symbol_adjacent_kept():
    assert n("を (Operation") == "を (Operation"
    assert n("A & あ") == "A & あ"


def test_leading_trailing_kept():
    assert n("  あ い  ") == "  あい  "


def test_fullwidth_space_and_tab_removed():
    assert n("あ\u3000い\tう") == "あいう"


def test_char_class_boundaries():
    assert n("ー ・") == "ー・"
    assert n("、 。") == "、。"
    assert n("（ あ ）") == "（あ）"
    assert n("ｱ ｲ") == "ｱｲ"
    assert n("\U00020000 あ") == "\U00020000あ"


def test_empty():
    assert n("") == ""


@settings(max_examples=100, deadline=None)
@given(st.text())
def test_idempotent_and_non_space_preserved(s):
    once = n(s)
    assert n(once) == once
    assert "".join(once.split()) == "".join(s.split())


@settings(max_examples=100, deadline=None)
@given(st.text(alphabet=st.characters(min_codepoint=32, max_codepoint=126)))
def test_ascii_unchanged(s):
    assert n(s) == s
