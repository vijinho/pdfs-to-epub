"""Tests for the report-only settings.yml nudges (stale parallel pin + unknown keys).

settings.yml wins over auto-detection; an explicit parallel pin is deliberate
intent (auto-derived values are stripped on save — settings._strip_auto_derived),
but it can go stale after a hardware change. cli._stale_parallel_warning nudges
when the hardware suggests at least twice the pinned value (report-only, never
blocks). settings.explicit_parallel reads only the file's own key.

Unknown keys are dropped on load and erased on the next save;
settings.unknown_keys names them and cli._unknown_keys_warning nudges before
any work starts (roadmap 114 — report-only, never blocks).
"""

import pdfs_to_epub.hardware as hw_mod
from pdfs_to_epub.cli import _stale_parallel_warning, _unknown_keys_warning, main
from pdfs_to_epub.settings import unknown_keys


def _write(tmp_path, content):
    """Write a settings.yml under tmp_path; return its path."""
    f = tmp_path / "settings.yml"
    f.write_text(content, encoding="utf-8")
    return f


def _patch(monkeypatch, suggestion):
    """Patch the hardware-suggested parallel (cli imports it at call time)."""
    monkeypatch.setattr(hw_mod, "parallel_default", lambda: suggestion)


def test_nudge_when_pin_below_half_suggestion(monkeypatch, tmp_path):
    """Pin 2 vs suggested 6 → nudge naming both values and the fix."""
    _patch(monkeypatch, 6)
    f = _write(tmp_path, "parallel: 2\nkeep_markdown: true\n")
    warn = _stale_parallel_warning(f)
    assert warn is not None
    assert "pins parallel=2" in warn
    assert "suggests 6" in warn
    assert "remove the 'parallel' key" in warn


def test_silent_when_pin_close_to_suggestion(monkeypatch, tmp_path):
    """Pin 5 vs suggested 8 (ratio < 2) → left alone."""
    _patch(monkeypatch, 8)
    f = _write(tmp_path, "parallel: 5\n")
    assert _stale_parallel_warning(f) is None


def test_silent_when_pin_above_suggestion(monkeypatch, tmp_path):
    """Pin 8 vs suggested 6 → the pin exceeds the suggestion; not stale-low."""
    _patch(monkeypatch, 6)
    f = _write(tmp_path, "parallel: 8\n")
    assert _stale_parallel_warning(f) is None


def test_silent_when_no_parallel_key(monkeypatch, tmp_path):
    """File without a parallel key → auto tracks hardware, nothing to nudge."""
    _patch(monkeypatch, 8)
    f = _write(tmp_path, "keep_markdown: true\ndpi: 96\n")
    assert _stale_parallel_warning(f) is None


def test_silent_when_file_missing(monkeypatch, tmp_path):
    """Missing settings file → no pin, no nudge."""
    _patch(monkeypatch, 8)
    assert _stale_parallel_warning(tmp_path / "missing.yml") is None


def test_silent_on_invalid_pins(monkeypatch, tmp_path):
    """Non-int / out-of-range / bool pins are not pins (range mirrors validation)."""
    _patch(monkeypatch, 8)
    for bad in ("parallel: abc\n", "parallel: 0\n", "parallel: 65\n", "parallel: true\n"):
        assert _stale_parallel_warning(_write(tmp_path, bad)) is None, bad


def _patch_main(monkeypatch):
    """Patch detection for the main() integration (GPU enabled, linux)."""
    monkeypatch.setattr(hw_mod, "detect_hardware", lambda: {
        "cores": 8, "model": "test cpu", "ram_mb": 16384,
        "vram_mb": 24576, "gpu_name": "test gpu", "gpu_vendor": "NVIDIA",
        "npu": None, "mlx": False,
    })
    monkeypatch.setattr(hw_mod, "gpu_enabled", lambda: True)
    monkeypatch.setattr(hw_mod, "parallel_default", lambda: 6)


def test_stale_pin_printed_to_stderr_in_main(monkeypatch, capsys, tmp_path):
    """main() prints the nudge on --dry-run, never blocks the run."""
    _patch_main(monkeypatch)
    from helpers import layout, no_conda, settings_file

    src, out, _pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path, "parallel: 2\nkeep_markdown: true\n")
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "settings.yml pins parallel=2" in captured.err
    assert "suggests 6" in captured.err


def test_stale_pin_silent_when_run_overrides_parallel(monkeypatch, capsys, tmp_path):
    """A --parallel override on the same run silences the nudge (user is managing it)."""
    _patch_main(monkeypatch)
    from helpers import layout, no_conda, settings_file

    src, out, _pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path, "parallel: 2\nkeep_markdown: true\n")
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--parallel", "8", "--settings", str(sfile),
               str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "settings.yml pins parallel" not in captured.err


# --- unknown-keys nudge (roadmap 114) -------------------------------------


def test_unknown_keys_names_only_unrecognized_sorted(tmp_path):
    """Keys outside DEFAULTS are named (sorted); known keys are not."""
    f = _write(tmp_path, "parallelism: 2\nparallel: 2\nbogus_key: true\n")
    assert unknown_keys(f) == ["bogus_key", "parallelism"]


def test_unknown_keys_empty_on_missing_or_non_dict(tmp_path):
    """Missing file / list content -> empty list (best-effort, never raises)."""
    assert unknown_keys(tmp_path / "missing.yml") == []
    assert unknown_keys(_write(tmp_path, "- a\n- b\n")) == []


def test_unknown_keys_recognises_internal_version_key(tmp_path):
    """Roadmap 134: _version is a stamp-only internal key (INTERNAL_KEYS) —
    never named by the nudge (every migrated file carries it; the warning was
    churn on every run), while a genuine typo alongside it is still named."""
    f = _write(tmp_path, "_version: 1\nparallel: 2\nbogus_key: true\n")
    assert unknown_keys(f) == ["bogus_key"]


def test_main_names_typo_but_not_the_version_stamp(monkeypatch, capsys, tmp_path):
    """Roadmap 134 end-to-end: main() --dry-run over a settings file carrying
    the _version stamp + a typo — the nudge names the typo only, never the
    stamp (previously every saved file warned on every run)."""
    _patch_main(monkeypatch)
    from helpers import layout, no_conda, settings_file

    src, out, _pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path, "_version: 1\nbogus_key: true\n")
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    warn_line = next((ln for ln in captured.err.splitlines()
                      if "unrecognized key(s)" in ln), None)
    assert warn_line is not None
    assert "bogus_key" in warn_line
    assert "_version" not in warn_line


def test_unknown_keys_warning_names_keys_and_fix(tmp_path):
    """The nudge names every unrecognized key and points at the fix."""
    f = _write(tmp_path, "parallelism: 2\nbogus_key: true\n")
    warn = _unknown_keys_warning(f)
    assert warn is not None
    assert "parallelism" in warn and "bogus_key" in warn
    assert "docs/user/settings.md" in warn


def test_unknown_keys_warning_silent_when_clean(tmp_path):
    """All-known keys -> left alone."""
    f = _write(tmp_path, "parallel: 2\nkeep_markdown: true\ndpi: 96\n")
    assert _unknown_keys_warning(f) is None


def test_unknown_keys_warning_silent_when_file_missing(tmp_path):
    """No settings file -> nothing to nudge about."""
    assert _unknown_keys_warning(tmp_path / "missing.yml") is None


def test_unknown_key_printed_to_stderr_in_main(monkeypatch, capsys, tmp_path):
    """main() prints the nudge on --dry-run, never blocks the run."""
    _patch_main(monkeypatch)
    from helpers import layout, no_conda, settings_file

    src, out, _pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path, "parallelism: 2\nkeep_markdown: true\n")
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "unrecognized key(s): parallelism" in captured.err
