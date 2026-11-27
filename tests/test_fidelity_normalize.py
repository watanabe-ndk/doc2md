from hypothesis import given, settings, strategies as st

from doc2md.fidelity.checker import check, check_segments, normalize_for_fidelity

_CHARS = st.sampled_from(list("abcxyzあいう漢字売上"))
_TEXT = st.text(alphabet=_CHARS, min_size=1, max_size=30)


def test_normalize_removes_markers_and_whitespace():
    assert normalize_for_fidelity("1. 概要\n 1.2 手順\n• 項目\u3000A B") == "概要手順項目AB"
    assert normalize_for_fidelity("1.2.3. 本文") == "本文"


def test_normalize_keeps_plain_number_without_dot():
    assert normalize_for_fidelity("2024 年") == "2024年"


def test_heading_number_matches_independent_text():
    res = check("1. 概要\n本文です", "# 1. 概要\n\n本文です")
    assert res.diffs == []


def test_real_loss_and_extra_detected():
    assert check_segments([("p", "売上高")], [("p", "売高")]).diffs
    assert check_segments([("p", "売上")], [("p", "売上高")]).diffs


@settings(max_examples=50, deadline=None)
@given(_TEXT, st.data())
def test_whitespace_and_marker_insensitive(t, data):
    """**Validates: Requirements 2.5**"""
    out = []
    for ch in t:
        out.append(ch)
        out.append(data.draw(st.sampled_from(["", " ", "\n", "\u3000", "\t"])))
    t2 = "1.2. " + "".join(out)
    assert check_segments([("d", t)], [("d", t2)]).diffs == []


@settings(max_examples=50, deadline=None)
@given(_TEXT, st.data(), st.sampled_from(list("abcあ")))
def test_char_loss_or_addition_detected(t, data, extra):
    """**Validates: Requirements 3.7**"""
    i = data.draw(st.integers(0, len(t) - 1))
    deleted = t[:i] + t[i + 1 :]
    assert check_segments([("d", t)], [("d", deleted)]).diffs
    added = t[:i] + extra + t[i:]
    assert check_segments([("d", t)], [("d", added)]).diffs
