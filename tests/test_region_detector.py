from doc2md.parsers.region_detector import detect_regions


def test_single_region_no_exclusions():
    res = detect_regions([["a", "b"], ["c", "d"]], "S")
    assert len(res.regions) == 1
    assert res.exclusions == []


def test_split_by_empty_row_and_column_order():
    grid = [
        ["a", None, "b"],
        [None, None, None],
        ["c", "", "d"],
    ]
    res = detect_regions(grid, "S")
    assert [(r.top, r.left) for r in res.regions] == [(0, 0), (0, 2), (2, 0), (2, 2)]
    cats = [(e.category, e.location, e.excerpt) for e in res.exclusions]
    assert cats == [("empty_row", "S!行2", None), ("empty_column", "S!列2", None)]


def test_whitespace_cell_is_not_empty():
    res = detect_regions([[" "]], "S")
    assert len(res.regions) == 1 and res.exclusions == []


def test_empty_sheet():
    res = detect_regions([[None, None]], "S")
    assert res.regions == []
    assert len(res.exclusions) == 3
