"""Unit tests for select_raster_figures (background / underlay rules)."""
from doc2md.parsers.pdf_parser import select_raster_figures

PAGE = (1000.0, 1000.0)
SMALL = (100.0, 100.0, 200.0, 200.0)


def test_background_on_page_below_threshold():
    huge = (-5000.0, -5000.0, 5000.0, 5000.0)
    assert select_raster_figures([huge, SMALL], PAGE, []) == [(0, "background_on_page")]


def test_on_page_ratio_exactly_half_is_kept():
    half = (500.0, 0.0, 1500.0, 1000.0)  # exactly 50% on page, 50% coverage
    assert select_raster_figures([half], PAGE, []) == []


def test_coverage_background_needs_other_content():
    full = (0.0, 0.0, 1000.0, 1000.0)
    assert select_raster_figures([full], PAGE, []) == []
    assert select_raster_figures([full, SMALL], PAGE, []) == [(0, "background_coverage")]
    assert select_raster_figures([full], PAGE, [(0.0, 0.0, 50.0, 50.0)]) == [(0, "background_coverage")]


def test_coverage_exactly_threshold_is_background():
    img = (0.0, 0.0, 900.0, 1000.0)  # 90%
    assert select_raster_figures([img, SMALL], PAGE, []) == [(0, "background_coverage")]
    img = (0.0, 0.0, 899.0, 1000.0)
    assert select_raster_figures([img, SMALL], PAGE, []) == []


def test_underlay_excluded_only_when_drawn_before():
    x = (0.0, 0.0, 400.0, 300.0)
    y = (10.0, 10.0, 346.0, 260.0)  # contained, 70% of x's area
    assert select_raster_figures([x, y], PAGE, []) == [(0, "underlay")]
    assert select_raster_figures([y, x], PAGE, []) == []


def test_underlay_boundaries():
    x = (0.0, 0.0, 100.0, 100.0)
    # inner area exactly 50% -> underlay; just under -> kept (small logo)
    assert select_raster_figures([x, (0.0, 0.0, 50.0, 100.0)], PAGE, []) == [(0, "underlay")]
    assert select_raster_figures([x, (0.0, 0.0, 49.0, 100.0)], PAGE, []) == []


def test_underlay_containment_threshold():
    y = (0.0, 0.0, 100.0, 100.0)
    x_cover90 = (0.0, 0.0, 200.0, 200.0)
    assert select_raster_figures([x_cover90, y], PAGE, []) == []  # inner 25% of x
    x = (0.0, 0.0, 150.0, 100.0)  # covers y fully, y is 66% of x
    assert select_raster_figures([x, y], PAGE, []) == [(0, "underlay")]
    x_shift = (10.0, 0.0, 160.0, 100.0)  # covers 90% of y exactly
    assert select_raster_figures([x_shift, y], PAGE, []) == [(0, "underlay")]
    x_shift = (11.0, 0.0, 161.0, 100.0)  # 89%
    assert select_raster_figures([x_shift, y], PAGE, []) == []


def test_zero_area_and_zero_page_do_not_raise_or_exclude():
    zero = (10.0, 10.0, 10.0, 50.0)
    assert select_raster_figures([zero, SMALL], PAGE, []) == []
    assert select_raster_figures([(0.0, 0.0, 0.0, 0.0)], (0.0, 0.0), []) == []
    # zero page area: coverage rule is skipped without dividing by zero
    assert select_raster_figures([SMALL], (0.0, 0.0), [SMALL]) == [(0, "background_on_page")]


def test_background_images_do_not_act_as_underlay():
    huge = (-5000.0, -5000.0, 5000.0, 5000.0)
    inner = (0.0, 0.0, 1000.0, 1000.0)  # contained in huge, but huge is already background
    result = select_raster_figures([huge, inner], PAGE, [])
    assert result == [(0, "background_on_page")]
