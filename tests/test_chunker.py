from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml

from doc2md.chunk.chunker import chunk, split_and_write, write_chunk_files
from doc2md.config import Config
from doc2md.errors import ChunkSizeInvalidError, ChunkWriteError
from doc2md.model import DocumentMetadata, DocumentModel, FigurePosition, ImageRef, Section


def _model(fmt="docx", name="設計書.docx", sections=None):
    meta = DocumentMetadata(
        source_filename=name,
        source_format=fmt,
        converted_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
        tool_version="0.1.0",
    )
    return DocumentModel(Path(name), fmt, meta, sections=sections or [])


def _cfg(size, unit="chars"):
    return Config(chunk_size=size, chunk_unit=unit)


def _join(chunks):
    return "".join(c.body for c in chunks)


@pytest.mark.parametrize("bad", [None, 0, -1, 2.5, "10", True])
def test_invalid_size_raises_and_returns_nothing(bad):
    with pytest.raises(ChunkSizeInvalidError):
        chunk("# A\n\ntext\n", _model(), _cfg(bad))


def test_lossless_and_size_limit_with_sentence_split():
    body = "# 見出し\n\n" + "これは文です。" * 30 + "\n\n" + "x" * 50 + "\n"
    chunks = chunk(body, _model(), _cfg(40))
    assert _join(chunks) == body
    assert all(len(c.body) <= 40 for c in chunks)
    # sentence-aware: the first piece after the heading ends right after a "。"
    assert any(c.body.rstrip("\n").endswith("。") for c in chunks[:-1])


def test_section_that_fits_is_not_split():
    body = "# A\n\n" + "a" * 20 + "\n\n# B\n\n" + "b" * 20 + "\n"
    chunks = chunk(body, _model(), _cfg(30))
    assert [c.body for c in chunks] == ["# A\n\n" + "a" * 20 + "\n\n", "# B\n\n" + "b" * 20 + "\n"]


def test_large_section_splits_at_paragraph_boundary():
    body = "# A\n\n" + "a" * 20 + "\n\n" + "b" * 20 + "\n\n" + "c" * 20 + "\n"
    chunks = chunk(body, _model(), _cfg(30))
    assert _join(chunks) == body
    assert all(len(c.body) <= 30 for c in chunks)
    assert all(c.body.endswith("\n\n") or c is chunks[-1] for c in chunks)


def test_table_split_on_row_boundaries_with_header_copy():
    rows = "".join(f"| r{i} | v{i} |\n" for i in range(6))
    header = "| h1 | h2 |\n| --- | --- |\n"
    body = header + rows
    chunks = chunk(body, _model(), _cfg(len(header) + 2 * len("| r0 | v0 |\n")))
    assert len(chunks) == 3
    for c in chunks:
        assert c.body.startswith(header)
        assert all(line.startswith("|") for line in c.body.splitlines())
    stripped = chunks[0].body + "".join(c.body[len(header) :] for c in chunks[1:])
    assert stripped == body


def test_figure_unit_stays_together_and_warns_when_oversize():
    ref = ImageRef(
        figure_id="p1-001",
        alt_text="",
        relative_path="assets/p1-001.png",
        caption="図1 キャプション",
        context_before="前",
        context_after="後",
        position=FigurePosition("page-1", 1),
    )
    model = _model(sections=[Section("page 1", [ref])])
    figure = (
        '<!-- figure-id: "p1-001" -->\n'
        '<!-- figure-position: {"container": "page-1", "order": 1} -->\n'
        "![図1 キャプション](assets/p1-001.png)\n\n図1 キャプション"
    )
    body = "前文\n\n" + figure + "\n\n後文\n"
    chunks = chunk(body, model, _cfg(10))
    assert _join(chunks) == body
    holder = [c for c in chunks if "![" in c.body]
    assert len(holder) == 1 and "図1 キャプション" in holder[0].body.split("](")[1]
    assert any("p1-001" in w.message for w in model.warnings)
    # image path is the same relative path in every chunk that references it
    assert "(assets/p1-001.png)" in holder[0].body


def test_front_matter_filename_and_positions():
    body = "".join(f"<!-- page: {n} -->\n\n{'p' * 10}\n\n" for n in range(1, 13))
    model = _model(fmt="pdf", name="spec.pdf")
    chunks = chunk(body, model, _cfg(30))
    total = len(chunks)
    assert total >= 10
    width = len(str(total))
    for i, c in enumerate(chunks, start=1):
        assert c.filename == f"spec-{i:0{width}d}.md"
        assert c.content.startswith("---\n")
        fm = yaml.safe_load(c.content.split("---\n")[1])
        assert fm["source_filename"] == "spec.pdf"
        assert fm["chunk_index"] == i and fm["chunk_total"] == total
        assert fm["chunk_position"]["page_start"] <= fm["chunk_position"]["page_end"]
    assert _join(chunks) == body


def test_original_front_matter_is_replaced_not_duplicated():
    model = _model()
    from doc2md.render import front_matter

    md = front_matter.build(model.metadata) + "\n# A\n\ntext\n"
    chunks = chunk(md, model, _cfg(1000))
    assert len(chunks) == 1
    assert chunks[0].body == "# A\n\ntext\n"
    assert chunks[0].content.count("source_filename") == 1


def test_tokens_unit_respects_limit():
    body = "word " * 40 + "\n"
    chunks = chunk(body, _model(), _cfg(10, "tokens"))
    assert _join(chunks) == body
    assert len(chunks) >= 4


def test_deterministic():
    body = "# A\n\n" + "文。" * 100 + "\n"
    a = chunk(body, _model(), _cfg(25))
    b = chunk(body, _model(), _cfg(25))
    assert a == b


def test_write_failure_removes_generated_chunks(tmp_path):
    chunks = chunk("a\n\nb\n\nc\n", _model(), _cfg(3))
    assert len(chunks) >= 3
    calls = {"n": 0}

    def writer(path, content):
        calls["n"] += 1
        Path(path).write_text(content, encoding="utf-8")
        if calls["n"] == 2:
            raise OSError("disk full")

    with pytest.raises(ChunkWriteError):
        write_chunk_files(chunks, tmp_path, writer)
    assert list(tmp_path.iterdir()) == []


def test_no_split_setting_writes_single_file(tmp_path):
    md = "# A\n\ntext\n"
    paths = split_and_write(md, _model(), Config(), tmp_path)
    assert [p.name for p in paths] == ["設計書.md"]
    assert paths[0].read_bytes() == md.encode("utf-8")
