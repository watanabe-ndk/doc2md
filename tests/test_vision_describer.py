"""Unit tests for VisionDescriber (Req 1.5, 1.6, 1.9, 10.1-10.11)."""

from __future__ import annotations

import io

import pytest

httpx = pytest.importorskip("httpx")

from doc2md.config import Config
from doc2md.errors import (
    ConfigValidationError,
    LoopbackViolationError,
    MissingOptionalDependencyError,
    VisionConnectionError,
    VisionTimeoutError,
)
from doc2md.vision import describer as mod
from doc2md.vision.describer import (
    VisionDescriber,
    VisionRun,
    build_vision_describer,
    validate_timeout,
)

ENDPOINT = "http://127.0.0.1:11434"


def _describer(handler, endpoint=ENDPOINT, timeout=60):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return VisionDescriber(endpoint, "qwen2.5-vl", timeout, client=client)


def _ok(request):
    return httpx.Response(200, json={"response": "説明文"})


def test_describe_returns_text_and_calls_once():
    seen = []

    def handler(request):
        seen.append(request)
        return _ok(request)

    d = _describer(handler)
    assert d.describe(b"img") == "説明文"
    assert len(seen) == 1
    assert seen[0].url.path == "/api/generate"


def test_disabled_by_default():
    assert Config().vision_enabled is False
    assert build_vision_describer(Config()) is None


def test_non_loopback_endpoint_never_connects():
    called = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: called.append(r) or _ok(r)))
    with pytest.raises(LoopbackViolationError):
        VisionDescriber("http://example.com:11434", "m", 60, client=client)
    assert called == []


def test_build_rejects_non_loopback_and_continues():
    err = io.StringIO()
    cfg = Config(vision_enabled=True, vision_endpoint="http://192.168.0.5:11434")
    assert build_vision_describer(cfg, stderr=err) is None
    assert "ローカルホスト" in err.getvalue()


@pytest.mark.parametrize("bad", [0, 601, -1, "60", None, True, float("nan")])
def test_invalid_timeout_rejected(bad):
    with pytest.raises(ConfigValidationError):
        validate_timeout(bad)


@pytest.mark.parametrize("ok", [1, 60, 600])
def test_valid_timeout_boundaries(ok):
    assert validate_timeout(ok) == ok


def test_build_rejects_invalid_timeout_and_continues():
    err = io.StringIO()
    cfg = Config(vision_enabled=True, vision_timeout_sec=0)
    assert build_vision_describer(cfg, stderr=err) is None
    assert "不正" in err.getvalue()


def test_missing_httpx_message(monkeypatch):
    monkeypatch.setattr(mod.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(MissingOptionalDependencyError) as info:
        VisionDescriber(ENDPOINT, "m", 60)
    assert 'pip install "doc2md[vision]"' in str(info.value)


def test_connection_failure_warns_once_and_continues():
    def handler(request):
        raise httpx.ConnectError("refused")

    err = io.StringIO()
    run = VisionRun(_describer(handler), stderr=err)
    assert run.describe_figure("fig-1", b"a") is None
    assert run.describe_figure("fig-2", b"b") is None
    assert err.getvalue().count("警告") == 1
    assert len(run.warnings) == 1
    assert run.model_used is None


def test_timeout_omits_only_that_figure_with_identifier():
    def handler(request):
        if request.content.count(b"YQ=="):  # base64 of b"a"
            raise httpx.ReadTimeout("slow")
        return _ok(request)

    run = VisionRun(_describer(handler), stderr=io.StringIO())
    assert run.describe_figure("fig-1", b"a") is None
    result = run.describe_figure("fig-2", b"b")
    assert result is not None and result.text == "説明文"
    assert len(run.warnings) == 1
    assert "fig-1" in run.warnings[0].message and "タイムアウト" in run.warnings[0].message
    assert run.model_used == "qwen2.5-vl"
    assert result.model == "qwen2.5-vl"


def test_describe_raises_typed_errors():
    def timeout(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(VisionTimeoutError):
        _describer(timeout).describe(b"x")

    def bad(request):
        return httpx.Response(500)

    with pytest.raises(VisionConnectionError):
        _describer(bad).describe(b"x")
