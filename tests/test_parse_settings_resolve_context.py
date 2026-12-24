"""D10 + D11 — parse_settings (defaults <- yaml <- CLI overrides) and resolve_context
(the shared option-resolution facade)."""

import pytest

from pdfs_to_epub.settings import (
    default_settings,
    parse_settings,
    resolve_context,
)


@pytest.fixture
def settings_file(tmp_path):
    f = tmp_path / "settings.yaml"
    f.write_text("parallel: 1\ndpi: 96\ndetector_batch_size: 1\nkeep_markdown: true\n")
    return f


# ── parse_settings ────────────────────────────────────────────────────────────

def test_parse_settings_file_values(settings_file):
    s = parse_settings(settings_file)
    assert s["parallel"] == 1
    assert s["detector_batch_size"] == 1
    assert s["keep_markdown"] is True


def test_parse_settings_overrides_win_over_file(settings_file):
    s = parse_settings(settings_file, {"parallel": 4, "dpi": 120})
    assert s["parallel"] == 4
    assert s["dpi"] == 120


def test_parse_settings_skips_none_and_unknown_keys(settings_file):
    s = parse_settings(settings_file, {"parallel": None, "bogus_key": 1})
    assert s["parallel"] == 1          # None skipped → file value preserved
    assert "bogus_key" not in s


def test_parse_settings_invalid_override_falls_back_to_default(settings_file):
    d = default_settings()
    s = parse_settings(settings_file, {"parallel": 999})
    assert s["parallel"] == d["parallel"]


def test_parse_settings_backend_override_preserved_verbatim(settings_file):
    # Unknown backend must NOT be silently replaced with the default —
    # get_backend() raises on it and the CLI maps that to exit code 2.
    s = parse_settings(settings_file, {"ocr_backend": "bogus"})
    assert s["ocr_backend"] == "bogus"


def test_parse_settings_missing_file_uses_defaults(tmp_path):
    s = parse_settings(tmp_path / "missing.yaml")
    assert s["parallel"] == default_settings()["parallel"]


# ── resolve_context ────────────────────────────────────────────────────────────

def test_resolve_context_shape_and_defaults(tmp_path, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: {
        "cores": 4, "model": "test cpu", "ram_mb": 16384, "vram_mb": 8192,
        "gpu_name": "test gpu", "gpu_vendor": "NVIDIA",
        "parallel": 2, "detector_batch_size": 32,
    })
    src = tmp_path / "src"
    src.mkdir()
    pre = {"output_dir": "", "ocr_backend": "marker", "parallel": 1, "dpi": 96,
           "detector_batch_size": 1, "keep_markdown": True, "strict_epub": False}
    ctx = resolve_context(src, None, settings=pre)
    assert ctx["output_dir"] == src / "output"
    assert ctx["explicit_output"] is False
    assert ctx["backend_name"] == "marker"
    assert ctx["backend"].name == "marker"
    assert ctx["cores"] == 4
    assert ctx["ram_mb"] == 16384
    assert ctx["vram_mb"] == 8192
    assert ctx["gpu_name"] == "test gpu"
    assert ctx["parallel"] == 1
    assert ctx["dpi"] == 96


def test_resolve_context_explicit_output(tmp_path, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: {
        "cores": 4, "model": "cpu", "ram_mb": 1024, "vram_mb": 1024,
        "gpu_name": "gpu", "gpu_vendor": "NVIDIA",
        "parallel": 1, "detector_batch_size": 1,
    })
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    pre = {"output_dir": "", "ocr_backend": "marker", "parallel": 1, "dpi": 96,
           "detector_batch_size": 1, "keep_markdown": True, "strict_epub": False}
    ctx = resolve_context(src, out, settings=pre)
    assert ctx["output_dir"] == out
    assert ctx["explicit_output"] is True


def test_resolve_context_refuses_system_path(tmp_path, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: {
        "cores": 4, "model": "cpu", "ram_mb": 1024, "vram_mb": 1024,
        "gpu_name": "gpu", "gpu_vendor": "NVIDIA",
        "parallel": 1, "detector_batch_size": 1,
    })
    src = tmp_path / "src"
    src.mkdir()
    pre = {"output_dir": "", "ocr_backend": "marker", "parallel": 1, "dpi": 96,
           "detector_batch_size": 1, "keep_markdown": True, "strict_epub": False}
    with pytest.raises(ValueError):
        resolve_context(src, "/etc/evil", explicit_output=True, settings=pre)


def test_resolve_context_unknown_backend_raises(tmp_path, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: {
        "cores": 4, "model": "cpu", "ram_mb": 1024, "vram_mb": 1024,
        "gpu_name": "gpu", "gpu_vendor": "NVIDIA",
        "parallel": 1, "detector_batch_size": 1,
    })
    src = tmp_path / "src"
    src.mkdir()
    pre = {"output_dir": "", "ocr_backend": "marker", "parallel": 1, "dpi": 96,
           "detector_batch_size": 1, "keep_markdown": True, "strict_epub": False}
    with pytest.raises(ValueError, match="backend"):
        resolve_context(src, None, overrides={"ocr_backend": "bogus"}, settings=pre)


def test_resolve_context_settings_preloaded(tmp_path, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "hardware_json", lambda: {
        "cores": 4, "model": "cpu", "ram_mb": 16384, "vram_mb": 8192,
        "gpu_name": "gpu", "gpu_vendor": "NVIDIA",
        "parallel": 2, "detector_batch_size": 32,
    })
    src = tmp_path / "src"
    src.mkdir()
    pre = {"parallel": 3, "dpi": 120, "detector_batch_size": 5, "output_dir": "",
           "keep_markdown": True, "strict_epub": False, "ocr_backend": "marker"}
    ctx = resolve_context(src, None, settings=pre)
    assert ctx["parallel"] == 3
    assert ctx["dpi"] == 120
    assert ctx["detector_batch_size"] == 5
    assert ctx["keep_markdown"] is True
    assert ctx["explicit_output"] is False
