import argparse
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings, strategies as st

from doc2md.config import Config, ConfigLoader
from doc2md.errors import ConfigValidationError

loader = ConfigLoader()


def ns(**kw):
    return argparse.Namespace(**kw)


def test_defaults():
    cfg = loader.load(ns())
    assert cfg == Config()
    assert cfg.fidelity_confidence_threshold == 0.80


def test_cli_overrides_file(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("jobs: 4\nstrict: true\nocr:\n  engine: tesseract\n", encoding="utf-8")
    cfg = loader.load(ns(config=f, jobs=8, ocr=None, timeout=30))
    assert cfg.jobs == 8
    assert cfg.strict is True
    assert cfg.ocr_engine == "tesseract"
    assert cfg.per_file_timeout_sec == 30


def test_toml_file(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text('jobs = 3\n[vision]\nenabled = true\ntimeout_sec = 10\n', encoding="utf-8")
    d = loader.from_file(f)
    assert d == {"jobs": 3, "vision_enabled": True, "vision_timeout_sec": 10}


def test_missing_file(tmp_path):
    with pytest.raises(ConfigValidationError) as e:
        loader.from_file(tmp_path / "nope.yaml")
    assert "nope.yaml" in str(e.value)


def test_unreadable_path_is_directory(tmp_path):
    d = tmp_path / "dir.yaml"
    d.mkdir()
    with pytest.raises(ConfigValidationError):
        loader.from_file(d)


def test_malformed_yaml_has_line(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("jobs: 1\nocr: [unclosed\nstrict: true\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as e:
        loader.from_file(f)
    assert "行目" in str(e.value)


def test_malformed_toml_has_line(tmp_path):
    f = tmp_path / "c.toml"
    f.write_text("jobs = 1\nstrict = = true\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as e:
        loader.from_file(f)
    assert "line 2" in str(e.value)


def test_invalid_value_reports_key_and_line(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("recursive: false\njobs: 99\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as e:
        loader.from_file(f)
    msg = str(e.value)
    assert "jobs" in msg and "2行目" in msg


def test_unknown_key(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("bogus: 1\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as e:
        loader.from_file(f)
    assert "bogus" in str(e.value)


@pytest.mark.parametrize(
    "key,bad,good",
    [
        ("jobs", (0, 33, True, "2"), (1, 32)),
        ("per_file_timeout_sec", (0, 86401), (1, 86400)),
        ("vision_timeout_sec", (0, 601), (1, 600)),
        ("chunk_size", (0, -1, 1.5), (1, 1000)),
        ("fidelity_confidence_threshold", (-0.01, 1.01, float("nan")), (0, 1, 0.5)),
    ],
)
def test_range_validation(key, bad, good):
    for b in bad:
        with pytest.raises(ConfigValidationError) as e:
            loader.load({key: b})
        assert key in str(e.value)
    for g in good:
        assert getattr(loader.load({key: g}), key) == g


def test_roundtrip_default_yaml(tmp_path):
    cfg = Config(chunk_size=500, jobs=4, output_dir=Path("a/b"))
    f = tmp_path / "c.yml"
    f.write_text(yaml.safe_dump(loader.to_file_dict(cfg)), encoding="utf-8")
    assert Config(**loader.from_file(f)) == cfg


@settings(deadline=None)
@given(
    jobs=st.integers(1, 32),
    timeout=st.integers(1, 86400),
    vt=st.integers(1, 600),
    chunk=st.one_of(st.none(), st.integers(1, 10**6)),
    thr=st.floats(0, 1, allow_nan=False),
    engine=st.sampled_from(["rapidocr", "tesseract"]),
    mode=st.sampled_from(["auto", "force", "off"]),
    flag=st.booleans(),
    lang=st.text(alphabet=st.characters(whitelist_categories=("L", "N")), min_size=1, max_size=10),
)
def test_roundtrip_property(jobs, timeout, vt, chunk, thr, engine, mode, flag, lang):
    cfg = Config(
        jobs=jobs, per_file_timeout_sec=timeout, vision_timeout_sec=vt, chunk_size=chunk,
        fidelity_confidence_threshold=thr, ocr_engine=engine, grid_sheet_mode=mode,
        strict=flag, recursive=flag, ocr_lang=lang,
    )
    text = yaml.safe_dump(loader.to_file_dict(cfg), allow_unicode=True)
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "c.yaml"
        f.write_text(text, encoding="utf-8")
        assert Config(**loader.from_file(f)) == cfg
