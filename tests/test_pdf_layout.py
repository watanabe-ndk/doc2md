from doc2md.parsers.pdf_layout import (
    LineItem,
    TextItem,
    detect_headers_footers,
    normalize_table_rows,
    quantize_heading_levels,
    sort_reading_order,
    sort_with_columns,
)


def T(text, x0, top, x1=None, size=10.0):
    return TextItem(text, x0, x1 if x1 is not None else x0 + 40, top, top + 10, size)


def test_reading_order_rows_then_left_to_right():
    items = [T("c", 100, 50), T("b", 50, 20.5), T("a", 0, 20), T("d", 0, 50)]
    assert [i.text for i in sort_reading_order(items)] == ["a", "b", "d", "c"]


def test_two_columns_left_first_with_full_width_title():
    items = [
        T("title", 0, 0, x1=300),
        T("R1", 200, 20), T("R2", 200, 40),
        T("L1", 0, 20), T("L2", 0, 40),
    ]
    out = [i.text for i in sort_with_columns(items)]
    assert out == ["title", "L1", "L2", "R1", "R2"]


def test_heading_quantization_max_six():
    sizes = [(10.0, 1000)] + [(10.0 + k, 1) for k in range(1, 9)]
    levels = quantize_heading_levels(sizes)
    assert set(levels.values()) == {1, 2, 3, 4, 5, 6}
    assert levels[18.0] == 1 and 10.0 not in levels
    assert quantize_heading_levels([(10.0, 5), (14.0, 1)]) == {14.0: 1}


def test_header_footer_threshold():
    def page(n):
        return [LineItem("HDR", 10, 20), LineItem(f"body{n}", 100, 110), LineItem("FTR", 780, 790)]

    res = detect_headers_footers([page(i) for i in range(5)], [800] * 5)
    assert res.excluded[0] == {0, 2}
    assert {r.category for r in res.records} == {"header", "footer"}
    assert detect_headers_footers([page(i) for i in range(2)], [800] * 2).excluded == {}
    # 5ページ中3ページ(60%)では除外しない
    mixed = [page(0), page(1), page(2), [LineItem("x", 100, 110)], [LineItem("y", 100, 110)]]
    assert detect_headers_footers(mixed, [800] * 5).excluded == {}


def test_table_merged_cells_keep_shape_and_text():
    t = normalize_table_rows([[" A ", None, "C"], ["x", "y"]])
    assert [len(r) for r in t] == [3, 3]
    assert [c.text for c in t[0]] == [" A ", "", "C"]
    assert t[0][1].is_merge_origin is False


# ---------------------------------------------------------------- 段落行の連結

from hypothesis import given, settings, strategies as st  # noqa: E402

from doc2md.parsers.pdf_layout import (  # noqa: E402
    ParaLine,
    join_line_texts,
    join_paragraph_lines,
)


def P(text, top, x0=50.0, x1=500.0, size=10.0, h=10.0):
    return ParaLine(text, x0, x1, top, top + h, size)


def test_join_wrapped_lines_in_one_group():
    lines = [P("aaa", 0), P("bbb", 11), P("ccc", 22, x1=200)]
    assert join_paragraph_lines(lines) == [[0, 1, 2]]


def test_join_splits_on_large_gap():
    assert join_paragraph_lines([P("a", 0), P("b", 20)]) == [[0], [1]]


def test_join_splits_on_size_change():
    assert join_paragraph_lines([P("a", 0), P("b", 11, size=12.0)]) == [[0], [1]]


def test_join_splits_on_x0_shift_and_top_going_back():
    assert join_paragraph_lines([P("a", 0), P("b", 11, x0=200.0)]) == [[0], [1]]
    assert join_paragraph_lines([P("a", 100), P("b", 0)]) == [[0], [1]]


def test_join_splits_after_short_line():
    lines = [P("a", 0, x1=100), P("b", 11), P("c", 22)]
    assert join_paragraph_lines(lines) == [[0], [1, 2]]


def test_join_splits_around_list_lines():
    lines = [P("text", 0), P("• item", 11), P("1.1 head", 22), P("tail", 33)]
    assert join_paragraph_lines(lines) == [[0], [1], [2], [3]]


def test_join_text_japanese_no_space_otherwise_one_space():
    assert join_line_texts(["日本語の", "段落です"]) == "日本語の段落です"
    assert join_line_texts(["abc", "def"]) == "abc def"
    assert join_line_texts(["日本語", "ABC"]) == "日本語 ABC"
    assert join_line_texts(["abc ", "def"]) == "abc def"


_texts = st.text(alphabet="abあ漢1 -•.", min_size=1, max_size=6)
_line = st.builds(
    ParaLine,
    _texts,
    st.sampled_from([50.0, 60.0, 200.0]),
    st.sampled_from([100.0, 500.0]),
    st.floats(0, 100),
    st.floats(100, 120),
    st.sampled_from([10.0, 12.0]),
)


@settings(max_examples=50, deadline=None)
@given(st.lists(_line, max_size=8))
def test_join_groups_partition_and_text_preserved(lines):
    groups = join_paragraph_lines(lines)
    assert [i for g in groups for i in g] == list(range(len(lines)))
    for g in groups:
        joined = join_line_texts([lines[i].text for i in g])
        assert joined.replace(" ", "") == "".join(lines[i].text for i in g).replace(" ", "")
        for a, b in zip(g, g[1:]):
            p, n = lines[a], lines[b]
            assert n.top >= p.bottom
            assert round(p.size, 1) == round(n.size, 1)
            assert abs(n.x0 - p.x0) <= p.size
            assert not p.text.lstrip().startswith(("•", "-"))
            assert not n.text.lstrip().startswith(("•", "-"))
