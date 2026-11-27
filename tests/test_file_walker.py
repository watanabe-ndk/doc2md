import pytest

from doc2md.file_walker import collect_source_documents


def _make_tree(tmp_path):
    (tmp_path / "a.docx").write_bytes(b"")
    (tmp_path / "b.TXT").write_bytes(b"")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.pdf").write_bytes(b"")
    (sub / "d.md").write_bytes(b"")
    return tmp_path


def test_single_supported_file(tmp_path):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"")
    docs, skipped = collect_source_documents(f, False)
    assert docs == [f] and skipped == []


def test_single_unsupported_file_is_skipped(tmp_path):
    f = tmp_path / "x.txt"
    f.write_bytes(b"")
    docs, skipped = collect_source_documents(f, False)
    assert docs == [] and [s.path for s in skipped] == [f]


def test_directory_non_recursive(tmp_path):
    root = _make_tree(tmp_path)
    docs, skipped = collect_source_documents(root, False)
    assert docs == [root / "a.docx"]
    assert [s.path for s in skipped] == [root / "b.TXT"]


def test_directory_recursive(tmp_path):
    root = _make_tree(tmp_path)
    docs, skipped = collect_source_documents(root, True)
    assert docs == [root / "a.docx", root / "sub" / "c.pdf"]
    assert {s.path for s in skipped} == {root / "b.TXT", root / "sub" / "d.md"}


def test_missing_path_raises(tmp_path):
    missing = tmp_path / "nope"
    with pytest.raises(FileNotFoundError, match="nope"):
        collect_source_documents(missing, False)
