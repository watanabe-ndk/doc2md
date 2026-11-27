"""Unit tests for ``_subtract_caption`` (addendum 2, task 6.11).

Integration coverage (docx/pdf, missing paragraph, body loss + --strict) lives in
``test_figure_failure_hidden_exploration.py``.
"""

from __future__ import annotations

from doc2md.orchestrator import _subtract_caption

CAP = "図1 四半期別売上推移"


def test_removes_whole_line_match_once():
    assert _subtract_caption(f"前\n{CAP}\n後", CAP, 0) == "前\n\n後"


def test_occurrence_selects_first_or_second_of_duplicates():
    text = f"{CAP}\nA\n{CAP}\nB"
    assert _subtract_caption(text, CAP, 0) == f"\nA\n{CAP}\nB"
    assert _subtract_caption(text, CAP, 1) == f"{CAP}\nA\n\nB"


def test_longer_paragraph_containing_caption_is_kept():
    text = f"{CAP}について説明する\n{CAP}"
    assert _subtract_caption(text, CAP, 0) == f"{CAP}について説明する\n"


def test_matches_with_different_wrapping_and_spaces():
    assert _subtract_caption("x\n図1 四半期別\n売上推移\ny", CAP, 0) == "x\n\ny"


def test_fallback_when_no_whole_line_match():
    assert _subtract_caption(f"前文 {CAP} 後文", CAP, 0) == "前文  後文"


def test_no_match_removes_nothing():
    assert _subtract_caption("無関係", CAP, 0) == "無関係"


def test_occurrence_beyond_candidates_removes_last():
    text = f"{CAP}\nA\n{CAP}"
    assert _subtract_caption(text, CAP, 5) == f"{CAP}\nA\n"
