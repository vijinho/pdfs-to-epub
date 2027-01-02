"""D10 + D11 — parse_settings (defaults <- yaml <- CLI overrides) and resolve_context
(the shared option-resolution facade)."""

import pytest
from helpers import fake_hw as _fake_hw

from pdfs_to_epub.settings import (
    default_settings,
    parse_settings,
    resolve_context,
)


@pytest.fixture
def ctx_env(tmp_path, monkeypatch):
    """Shared hardware_json monkeypatch + source dir + pre-dict."""
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: _fake_hw(model="cpu", gpu_name="gpu"))
    src = tmp_path / "src"
    src.mkdir()
    pre = {"output_dir": "", "ocr_backend": "surya", "parallel": 1, "dpi": 96,
           "keep_markdown": True, "strict_epub": False}
    return src, pre


# ── parse_settings ────────────────────────────────────────────────────────────

def test_parse_settings_file_values(settings_file):
    """Tests parse settings file values."""
    s = parse_settings(settings_file)
    assert s["parallel"] == 1
    assert s["keep_markdown"] is True


def test_parse_settings_overrides_win_over_file(settings_file):
    """Tests parse settings overrides win over file."""
    s = parse_settings(settings_file, {"parallel": 4, "dpi": 120})
    assert s["parallel"] == 4
    assert s["dpi"] == 120


def test_parse_settings_skips_none_and_unknown_keys(settings_file):
    """Tests parse settings skips none and unknown keys."""
    s = parse_settings(settings_file, {"parallel": None, "bogus_key": 1})
    assert s["parallel"] == 1          # None skipped → file value preserved
    assert "bogus_key" not in s


def test_parse_settings_invalid_override_falls_back_to_default(settings_file):
    """Tests parse settings invalid override falls back to default."""
    d = default_settings()
    s = parse_settings(settings_file, {"parallel": 999})
    assert s["parallel"] == d["parallel"]


def test_parse_settings_backend_override_preserved_verbatim(settings_file):
    # Unknown backend must NOT be silently replaced with the default —
    # get_backend() raises on it and the CLI maps that to exit code 2.
    """Tests parse settings backend override preserved verbatim."""
    s = parse_settings(settings_file, {"ocr_backend": "bogus"})
    assert s["ocr_backend"] == "bogus"


def test_parse_settings_missing_file_uses_defaults(tmp_path):
    """Tests parse settings missing file uses defaults."""
    s = parse_settings(tmp_path / "missing.yaml")
    assert s["parallel"] == default_settings()["parallel"]


# ── resolve_context ────────────────────────────────────────────────────────────

def test_resolve_context_shape_and_defaults(ctx_env):
    """Tests resolve context shape and defaults."""
    src, pre = ctx_env
    ctx = resolve_context(src, None, settings=pre)
    assert ctx["output_dir"] == src / "output"
    assert ctx["explicit_output"] is False
    assert ctx["backend_name"] == "surya"
    assert ctx["backend"].name == "surya"
    assert ctx["cores"] == 4
    assert ctx["ram_mb"] == 16384
    assert ctx["vram_mb"] == 8192
    assert ctx["gpu_name"] == "gpu"
    assert ctx["parallel"] == 1
    assert ctx["dpi"] == 96


def test_resolve_context_explicit_output(tmp_path, ctx_env):
    """Tests resolve context explicit output."""
    src, pre = ctx_env
    out = tmp_path / "out"
    ctx = resolve_context(src, out, settings=pre)
    assert ctx["output_dir"] == out
    assert ctx["explicit_output"] is True


def test_resolve_context_applies_load_window(ctx_env, monkeypatch):
    """Roadmap 152: resolve_context applies the settings key's load window to
    the health monitor — the single run-context owner both frontends pass
    through, so one key covers CLI + GUI. An absent key carries the default
    (validate_settings fills it)."""
    from pdfs_to_epub import server_health
    monkeypatch.setattr(server_health, "_load_window_override", None)
    src, pre = ctx_env
    resolve_context(src, None, settings={**pre, "health_load_window_seconds": 120.0})
    assert server_health.load_window_seconds() == 120.0
    # Absent key → validate_settings fills the default (LOAD_WINDOW_SECONDS).
    resolve_context(src, None, settings=dict(pre))
    assert server_health.load_window_seconds() == server_health.LOAD_WINDOW_SECONDS


def test_resolve_context_refuses_system_path(ctx_env):
    """Tests resolve context refuses system path."""
    src, pre = ctx_env
    with pytest.raises(ValueError):
        resolve_context(src, "/etc/evil", explicit_output=True, settings=pre)


def test_resolve_context_unknown_backend_raises(ctx_env):
    """Tests resolve context unknown backend raises."""
    src, pre = ctx_env
    with pytest.raises(ValueError, match="backend"):
        resolve_context(src, None, overrides={"ocr_backend": "bogus"}, settings=pre)


def test_resolve_context_settings_preloaded(ctx_env):
    """Tests resolve context settings preloaded."""
    src, _ = ctx_env
    pre = {"parallel": 3, "dpi": 120, "output_dir": "",
           "keep_markdown": True, "strict_epub": False, "ocr_backend": "surya"}
    ctx = resolve_context(src, None, settings=pre)
    assert ctx["parallel"] == 3
    assert ctx["dpi"] == 120
    assert ctx["keep_markdown"] is True
    assert ctx["explicit_output"] is False
