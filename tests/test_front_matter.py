from datetime import datetime, timedelta, timezone

import yaml
from hypothesis import given, strategies as st

from doc2md.model import DocumentMetadata
from doc2md.render import front_matter

JST = timezone(timedelta(hours=9))


def _meta(**kw):
    base = dict(
        source_filename="設計書.xlsx",
        source_format="xlsx",
        converted_at=datetime(2024, 5, 1, 12, 30, 0, tzinfo=JST),
        tool_version="0.1.0",
    )
    base.update(kw)
    return DocumentMetadata(**base)


def test_required_keys_order_and_delimiters():
    text = front_matter.build(_meta())
    assert text.startswith("---\n") and text.endswith("\n---\n")
    assert "設計書.xlsx" in text  # allow_unicode
    keys = list(yaml.safe_load(text.split("---\n")[1]).keys())
    assert keys == ["source_filename", "source_format", "converted_at", "tool_version"]
    assert "converted_at: '2024-05-01T12:30:00+09:00'" in text


def test_conditional_keys_omitted_when_absent():
    data = yaml.safe_load(front_matter.build(_meta()).split("---\n")[1])
    for k in ("sheet_names", "total_pages", "title", "author", "modified_at",
              "ocr_used", "ocr_fidelity_disclaimer", "vision_model"):
        assert k not in data


def test_conditional_keys_present():
    m = _meta(
        source_format="pdf", total_pages=3, title="T", ocr_used=True,
        ocr_languages=["jpn", "eng"], ocr_fidelity_disclaimer=True, vision_model="qwen2.5-vl",
    )
    data = yaml.safe_load(front_matter.build(m).split("---\n")[1])
    assert data["total_pages"] == 3 and data["ocr_languages"] == ["jpn", "eng"]
    assert data["ocr_fidelity_disclaimer"] is True and data["vision_model"] == "qwen2.5-vl"
    assert front_matter.parse(front_matter.build(m)) == m


def test_special_characters_roundtrip():
    m = _meta(sheet_names=["a: b", "#c", "x\ny", "'q\"", "2024-01-01", "true", ""],
              title="a: #b\n\"c\"")
    assert front_matter.parse(front_matter.build(m)) == m


_text = st.text(
    alphabet=st.characters(blacklist_categories=("Cs", "Cc"), blacklist_characters="\ufeff\x85\u2028\u2029"),
    max_size=20,
) | st.sampled_from(["a\nb", "\t", ": ", "#", "'", '"'])


@given(
    name=_text, sheets=st.lists(_text, max_size=4) | st.none(),
    title=_text | st.none(), pages=st.integers(1, 10000) | st.none(),
)
def test_roundtrip_property(name, sheets, title, pages):
    """**Validates: Requirements 11.11, 11.12**"""
    m = _meta(source_filename=name, sheet_names=sheets, title=title, total_pages=pages)
    text = front_matter.build(m)
    parsed = front_matter.parse(text)
    assert parsed == m
    assert front_matter.build(parsed) == text
