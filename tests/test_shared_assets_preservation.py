"""保存(Preservation)のプロパティテスト(shared-assets-overwrite-fix タスク2)。

画像分離以外の動作 (単一文書、スキップ、ロールバック、別々の出力先、エンコーディング) を固定する。
修正前のコードで成功し、修正後も成功し続けるべきテストである。

修正前後で画像の置き場所 (``assets/<name>`` と ``assets/<stem>/<name>``) が異なるため、
Markdown の画像参照は ``assets/<stem>/`` を ``assets/`` に正規化して比較し、画像ファイルは
どちらの配置でも見つかるように探す。

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.10**
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from unittest import mock
from urllib.parse import unquote

import pytest
from hypothesis import given, settings, strategies as st

import doc2md.output_writer as ow
from doc2md.errors import OutputWriteError
from doc2md.output_writer import write_document_output
from doc2md.render.markdown_renderer import _url

_SETTINGS = settings(max_examples=40, deadline=None)

_IMG_RE = re.compile(r"!\[[^\]]*\]\(([^)]*)\)")

# --- strategies ---------------------------------------------------------------

_STEM_CHARS = list("abcXYZ019_-") + list("日本語資料設計") + [" ", "(", ")"]
stems = (
    st.text(alphabet=st.sampled_from(_STEM_CHARS), min_size=1, max_size=10)
    .map(lambda s: s.strip())
    .filter(lambda s: s != "")
)

image_names = st.one_of(
    st.from_regex(r"p00[1-9]-00[1-9]\.png", fullmatch=True),
    st.from_regex(r"p00[1-9]-scan\.png", fullmatch=True),
    st.from_regex(r"[a-z]{1,6}-00[1-9]\.png", fullmatch=True),
)
image_sets = st.lists(image_names, min_size=0, max_size=4, unique=True)
nonempty_image_sets = st.lists(image_names, min_size=1, max_size=4, unique=True)
bodies = st.text(
    alphabet=st.sampled_from(list("abc def。、日本語#*-") + ["\n"]), max_size=30
)


# --- helpers ------------------------------------------------------------------


def _img_bytes(tag: str, name: str) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + f"{tag}:{name}".encode("utf-8")


def _assets(tag: str, names: list[str]) -> dict[str, bytes]:
    return {n: _img_bytes(tag, n) for n in names}


def _markdown(stem: str, names: list[str], body: str = "", eol: str = "\n") -> str:
    lines = [f"# {stem}"] + [f"![fig]({_url('assets/' + n)})" for n in names] + [body]
    return eol.join(lines) + eol


def _normalize(md: str, stem: str) -> str:
    """画像参照の ``assets/<stem>/`` を ``assets/`` に正規化する。"""
    return md.replace(f"assets/{_url(stem)}/", "assets/")


def _find_asset(md_dir: Path, stem: str, name: str) -> Path | None:
    for cand in (md_dir / "assets" / name, md_dir / "assets" / stem / name):
        if cand.is_file():
            return cand
    return None


def _snapshot(root: Path) -> dict[str, bytes | None]:
    """ディレクトリ全体のスナップショット (ファイルは内容、ディレクトリは None)。"""
    snap: dict[str, bytes | None] = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        snap[rel] = p.read_bytes() if p.is_file() else None
    return snap


def _tmp_leftovers(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.name.startswith(".doc2md-tmp-")]


# --- 3.1 / 3.2: 単一文書の出力 ------------------------------------------------


@_SETTINGS
@given(stem=stems, names=image_sets, body=bodies)
def test_single_document_output_is_preserved(stem, names, body):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        md_path = out / f"{stem}.md"
        md = _markdown(stem, names, body)
        assets = _assets("doc", names)

        res = write_document_output(md, assets, md_path)

        assert res.status == "written"
        assert res.warning is None
        assert res.markdown_path == md_path
        written = md_path.read_bytes().decode("utf-8")
        assert _normalize(written, stem) == _normalize(md, stem)
        # 全画像参照が解決でき、内容が一致する
        refs = [unquote(r) for r in _IMG_RE.findall(_normalize(written, stem))]
        assert len(refs) == len(names)
        for ref in refs:
            assert ref.startswith("assets/")
            name = ref[len("assets/"):]
            found = _find_asset(out, stem, name)
            assert found is not None
            assert found.read_bytes() == assets[name]
        # 余計なファイルを作らない
        assert not _tmp_leftovers(out)
        md_files = [p for p in out.iterdir() if p.is_file()]
        assert md_files == [md_path]


# --- 3.4: スキップ -----------------------------------------------------------------


@_SETTINGS
@given(stem=stems, names=image_sets, other=image_sets, body=bodies)
def test_skip_without_overwrite_changes_nothing(stem, names, other, body):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        md_path = out / f"{stem}.md"
        write_document_output(_markdown(stem, names, "first"), _assets("old", names), md_path)
        before = _snapshot(out)

        res = write_document_output(
            _markdown(stem, other, body + "second"), _assets("new", other), md_path
        )

        assert res.status == "skipped"
        assert res.warning
        assert res.markdown_path == md_path
        assert _snapshot(out) == before


# --- 3.5 / 3.7: ロールバック --------------------------------------------------------


@_SETTINGS
@given(
    stem=stems,
    old_names=nonempty_image_sets,
    new_names=nonempty_image_sets,
    fail_at=st.integers(1, 4),
)
def test_rollback_when_os_replace_fails(stem, old_names, new_names, fail_at):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        md_path = out / f"{stem}.md"
        write_document_output(_markdown(stem, old_names, "old"), _assets("old", old_names), md_path)
        before = _snapshot(out)

        real_replace = os.replace
        calls = {"n": 0}

        def flaky(src, dst):
            calls["n"] += 1
            if calls["n"] == fail_at:
                raise OSError("injected failure")
            return real_replace(src, dst)

        with mock.patch.object(ow.os, "replace", flaky):
            with pytest.raises(OutputWriteError):
                write_document_output(
                    _markdown(stem, new_names, "new"),
                    _assets("new", new_names),
                    md_path,
                    overwrite=True,
                )

        assert calls["n"] >= fail_at
        assert _snapshot(out) == before
        assert not _tmp_leftovers(out)


@_SETTINGS
@given(
    stem=stems,
    prior=st.booleans(),
    old_names=nonempty_image_sets,
    good=image_sets,
    bad=st.sampled_from(["../x.png", "a/b.png", "..\\x.png", "sub/p001-001.png"]),
    bad_first=st.booleans(),
)
def test_invalid_image_name_is_rejected_and_state_restored(
    stem, prior, old_names, good, bad, bad_first
):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        md_path = out / f"{stem}.md"
        if prior:
            write_document_output(
                _markdown(stem, old_names, "old"), _assets("old", old_names), md_path
            )
        else:
            out.mkdir(parents=True)
        before = _snapshot(out)

        assets = _assets("new", good)
        assets = {bad: b"evil", **assets} if bad_first else {**assets, bad: b"evil"}
        with pytest.raises(OutputWriteError):
            write_document_output(
                _markdown(stem, good, "new"), assets, md_path, overwrite=True
            )

        assert _snapshot(out) == before
        assert not _tmp_leftovers(out)
        # 親ディレクトリの外へ何も書かれていない
        assert not (Path(td) / "x.png").exists()
        assert not (out.parent / "x.png").exists()


# --- 3.3: 別々の出力先 ---------------------------------------------------------------


@_SETTINGS
@given(
    docs=st.lists(st.tuples(stems, image_sets), min_size=1, max_size=3),
    overwrite=st.booleans(),
)
def test_separate_output_dirs_have_no_broken_refs(docs, overwrite):
    with tempfile.TemporaryDirectory() as td:
        for i, (stem, names) in enumerate(docs):
            out = Path(td) / f"out{i}"
            md_path = out / f"{stem}.md"
            assets = _assets(f"doc{i}", names)
            res = write_document_output(
                _markdown(stem, names), assets, md_path, overwrite=overwrite
            )
            assert res.status == "written"
            md = _normalize(md_path.read_text(encoding="utf-8"), stem)
            broken = 0
            for ref in _IMG_RE.findall(md):
                name = unquote(ref)[len("assets/"):]
                found = _find_asset(out, stem, name)
                if found is None or found.read_bytes() != assets[name]:
                    broken += 1
            assert broken == 0


# --- 3.8 / 3.10: エンコーディング ---------------------------------------------------


@_SETTINGS
@given(
    stem=stems,
    names=image_sets,
    body=bodies,
    eol=st.sampled_from(["\n", "\r\n"]),
)
def test_utf8_without_bom_and_line_endings_preserved(stem, names, body, eol):
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "out"
        md_path = out / f"{stem}.md"
        md = _markdown(stem, names, "日本語の本文" + body.replace("\n", " "), eol=eol)

        write_document_output(md, _assets("doc", names), md_path)

        raw = md_path.read_bytes()
        assert raw == md.encode("utf-8")
        assert not raw.startswith(b"\xef\xbb\xbf")
        if eol == "\r\n":
            assert raw.count(b"\n") == raw.count(b"\r\n") > 0
        else:
            assert b"\r" not in raw
