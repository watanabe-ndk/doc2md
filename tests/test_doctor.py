import io

from doc2md.cli import doctor
from doc2md.config import Config


def _patch_ok(monkeypatch):
    monkeypatch.setattr(doctor, "_module_installed", lambda m: True)
    monkeypatch.setattr(doctor, "models_available", lambda e: True)


def test_all_available_exit_zero(monkeypatch):
    _patch_ok(monkeypatch)
    out = io.StringIO()
    code = doctor.doctor_main(Config(), out, prober=lambda e, t: True)
    assert code == 0
    assert "利用可能" in out.getvalue()
    assert "不足している項目" not in out.getvalue()


def test_missing_ocr_deps_nonzero_with_commands(monkeypatch):
    monkeypatch.setattr(doctor, "_module_installed", lambda m: False)
    monkeypatch.setattr(doctor, "models_available", lambda e: False)
    out = io.StringIO()
    code = doctor.doctor_main(Config(), out, prober=lambda e, t: True)
    text = out.getvalue()
    assert code != 0
    assert 'pip install "doc2md[ocr]"' in text
    assert "doc2md setup-ocr" in text


def test_vision_absent_by_default_is_optional_with_guidance(monkeypatch):
    _patch_ok(monkeypatch)
    out = io.StringIO()
    code = doctor.doctor_main(Config(), out, prober=lambda e, t: False)
    text = out.getvalue()
    assert code == 0
    assert "任意機能" in text and "既定で無効" in text
    assert "ollama" in text.lower()


def test_vision_absent_when_enabled_is_missing(monkeypatch):
    _patch_ok(monkeypatch)
    code = doctor.doctor_main(Config(vision_enabled=True), io.StringIO(), prober=lambda e, t: False)
    assert code != 0


def test_non_loopback_endpoint_never_probed(monkeypatch):
    _patch_ok(monkeypatch)
    calls = []
    results = doctor.run_doctor(
        Config(vision_endpoint="http://example.com:11434"),
        prober=lambda e, t: calls.append(e) or True,
    )
    assert calls == []
    assert not results[3].available


def test_old_python_is_missing(monkeypatch):
    _patch_ok(monkeypatch)
    monkeypatch.setattr(doctor.sys, "version_info", (3, 9, 0, "final", 0))
    assert not doctor.run_doctor(Config(), prober=lambda e, t: True)[0].available
