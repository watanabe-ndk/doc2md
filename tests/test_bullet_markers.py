import pytest

from doc2md.parsers.bullet_markers import MARKER_CHARS, is_marker_only, split_leading_marker


@pytest.mark.parametrize("ch", list("•・●○■◆▪◦‣–—-−"))
def test_each_marker_is_marker_only(ch):
    assert ch in MARKER_CHARS
    assert is_marker_only(ch)
    assert split_leading_marker(f"{ch} 本文") == (ch, "本文")


@pytest.mark.parametrize("text", [" • ", "\t・\n", "  ●"])
def test_marker_only_ignores_surrounding_whitespace(text):
    assert is_marker_only(text)


@pytest.mark.parametrize("text", ["", "   ", "•a", "a•", "••", "• 本文", "-5", "a"])
def test_marker_only_false(text):
    assert not is_marker_only(text)


def test_split_tab_and_space_separators():
    assert split_leading_marker("•\t本文") == ("•", "本文")
    assert split_leading_marker("・ 本文") == ("・", "本文")
    assert split_leading_marker("  •  \t 本文  ") == ("•", "本文")


@pytest.mark.parametrize("text", ["", "•", "• ", "•\t", "-5", "–5", "•本文", "本文", "a • b"])
def test_split_returns_none(text):
    assert split_leading_marker(text) is None
