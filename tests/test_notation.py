from hypothesis import given, strategies as st

from doc2md.fidelity.notation import (
    escape_for_table_cell,
    strip_converter_notation,
    unescape_from_table_cell,
)


@given(st.text(alphabet=st.sampled_from(list("\\|\n<br>ab \t\r")), max_size=40))
def test_escape_roundtrip(x):
    """Feature: document-to-markdown-converter, Property 72. **Validates: Requirements 16.5**"""
    assert unescape_from_table_cell(escape_for_table_cell(x)) == x


@given(st.text(max_size=40))
def test_escape_roundtrip_any_text(x):
    """**Validates: Requirements 16.5**"""
    assert unescape_from_table_cell(escape_for_table_cell(x)) == x


def test_escape_examples():
    assert escape_for_table_cell("a|b") == "a\\|b"
    assert escape_for_table_cell("a\\|b") == "a\\\\\\|b"
    assert escape_for_table_cell("a\nb") == "a<br>b"
    assert unescape_from_table_cell(escape_for_table_cell("<br>")) == "<br>"


def test_strip_notation():
    md = "\n".join(
        [
            "---",
            "source: a.xlsx",
            "---",
            "<!-- page: 1 -->",
            "# 見出し",
            "- 項目",
            "1. 番号",
            "![fig](assets/p001-001.png)",
            "> [Figure抽出失敗: 理由]",
            "| a | b\\|c |",
            "| --- | --- |",
            "| x<br>y |  z |",
        ]
    )
    assert strip_converter_notation(md) == "\n".join(
        ["見出し", "項目", "番号", "", "a", "b|c", "x\ny", " z"]
    )


def test_strip_grid_label_separator():
    assert strip_converter_notation("氏名: 山田", strip_grid_label_separator=True) == "氏名山田"
    assert strip_converter_notation("氏名: 山田") == "氏名: 山田"


def test_strip_shape_relation_line():
    md = "本文\n\n> [図形の関係: AA → BB]\n\n> [図形の関係: 不明 ↔ BB]\n"
    out = strip_converter_notation(md)
    assert "→" not in out and "↔" not in out and "AA" not in out and "BB" not in out
    assert out.startswith("本文")


def test_strip_shape_position_comment():
    md = '<!-- shape: {"range": "A12:B21", "name": "正方形"} -->\nAA'
    assert strip_converter_notation(md) == "AA"


def test_shape_text_keeps_colon_in_grid_sheet():
    md = (
        "氏名: 山田\n\n"
        '<!-- shape: {"range": "A1", "name": "x"} -->\n'
        "注意: 確認\n"
        "備考: 2行目\n\n"
        "住所: 東京"
    )
    out = strip_converter_notation(md, strip_grid_label_separator=True)
    assert out.split("\n") == ["氏名山田", "", "注意: 確認", "備考: 2行目", "", "住所東京"]


def test_heading_keeps_numbering_but_list_marker_removed():
    assert strip_converter_notation("# 1. 概要") == "1. 概要"
    assert strip_converter_notation("1. 項目") == "項目"
    assert strip_converter_notation("- 項目") == "項目"
