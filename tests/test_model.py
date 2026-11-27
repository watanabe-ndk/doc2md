"""Unit tests for shape-related blocks in the intermediate model."""

from __future__ import annotations

from doc2md.model import Section, ShapeRelation, ShapeText


def test_shape_text_defaults_range_to_none():
    block = ShapeText(name="図形 1", paragraphs=["AA", "BB"])
    assert block.name == "図形 1"
    assert block.paragraphs == ["AA", "BB"]
    assert block.range is None


def test_shape_text_with_range():
    block = ShapeText(name="", paragraphs=["AA"], range="A12:B21")
    assert block.range == "A12:B21"


def test_shape_relation_unknown_sides_are_none():
    rel = ShapeRelation(source=None, target="BB", direction="→")
    assert rel.source is None
    assert rel.target == "BB"
    assert rel.direction == "→"


def test_shape_relation_bidirectional():
    rel = ShapeRelation(source="AA", target="BB", direction="↔")
    assert rel.direction == "↔"


def test_blocks_can_be_placed_in_section():
    section = Section(
        position_label="s",
        blocks=[ShapeText("n", ["x"]), ShapeRelation("a", "b", "→")],
    )
    assert len(section.blocks) == 2
