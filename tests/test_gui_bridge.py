"""Hermetic tests for the CLI-args → settings.yml bridge (roadmap 23).

The bridge runs wherever the GUI launches with CLI args (launch-gui.sh →
pdfs_to_epub/gui_bridge.py). These tests pin the mapping (mappable flags →
settings keys, merge-write preserving fonts/theme), the one-shot warning for
unmappable/invalid items, the --settings file selector, and main()'s
never-raise contract. Shell wiring (launch-gui.sh invoking the bridge before
the GUI exec) is pinned in tests/test_setup_scripts_isolated.py.
"""

import yaml

from pdfs_to_epub.gui_bridge import bridge, main, map_cli_args

# A pre-existing settings.yml with GUI-only keys — the bridge must preserve
# them while writing the mapped CLI flags beside them.
_BASE = "theme: light\nfont_sans: Inter\nfont_mono: Mono\nocr_backend: surya\n"


def _load(path):
    """Read a YAML file as a dict (test convenience)."""
    return yaml.safe_load(path.read_text()) or {}


def test_map_all_mappable_flags(tmp_path):
    """Every mappable flag lands on its settings key; fonts/theme survive."""
    overrides, settings_file, ignored = map_cli_args(
        ["--dpi", "300", "--parallel", "4", "--ocr-backend", "llamacpp",
         "--lang", "fr", "--calibre", "--strict-epub", "--allow-mount-output",
         "--window", "default", "src", "out"])
    assert settings_file is None
    # The only ignored item is the source positional (no settings key).
    assert len(ignored) == 1 and "src" in ignored[0]
    assert overrides["dpi"] == 300
    assert overrides["parallel"] == 4
    assert overrides["ocr_backend"] == "llamacpp"
    assert overrides["lang"] == "fr"
    assert overrides["calibre"] is True
    assert overrides["strict_epub"] is True
    assert overrides["allow_mount_output"] is True  # roadmap 133: /mnt opt-in rides its key
    assert overrides["running_hours_enabled"] is True
    assert overrides["start_hour"] == 0
    assert overrides["stop_hour"] == 7
    # The output-dir positional is resolved to an absolute path.
    assert overrides["output_dir"].endswith("out") and overrides["output_dir"].startswith("/")

    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--dpi", "300", "--calibre"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["dpi"] == 300
    assert saved["calibre"] is True
    # Untouched keys preserved verbatim.
    assert saved["theme"] == "light"
    assert saved["font_sans"] == "Inter"
    assert saved["font_mono"] == "Mono"
    assert saved["ocr_backend"] == "surya"


def test_backend_alias_flag(tmp_path):
    """--backend is accepted as an alias of --ocr-backend."""
    overrides, _, _ = map_cli_args(["--backend", "llamacpp"])
    assert overrides["ocr_backend"] == "llamacpp"


def test_jobs_flag_maps_to_settings_key(tmp_path):
    """Roadmap 118: --jobs left CLI_ONLY_FLAGS — it maps onto the `jobs`
    settings key (the same [1, 64] bound check_parallel validates into),
    merge-written into settings.yml beside the untouched GUI-only keys."""
    overrides, _, ignored = map_cli_args(["--jobs", "4"])
    assert overrides["jobs"] == 4
    assert not any("jobs" in item for item in ignored)

    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--jobs", "4"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["jobs"] == 4
    assert saved["theme"] == "light"           # untouched keys survive


def test_jobs_flag_invalid_value_warns_and_skips_own_key(tmp_path):
    """An out-of-range --jobs warns once (the error names the key) and
    skips only its own key — the remaining flags still bridge."""
    overrides, _, ignored = map_cli_args(["--jobs", "99", "--dpi", "300"])
    assert overrides["dpi"] == 300             # the other flag still maps
    assert "jobs" not in overrides
    jobs_note = next(item for item in ignored if "--jobs" in item)
    assert "99" in jobs_note and "jobs" in jobs_note


def test_window_off_disables_running_hours(tmp_path):
    """--window off writes running_hours_enabled false; start/stop untouched."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--window", "off"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["running_hours_enabled"] is False
    assert "start_hour" not in saved
    assert "stop_hour" not in saved


def test_unknown_window_ignored_with_warning(tmp_path):
    """An unknown --window value warns and writes nothing."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--window", "weird"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)


def test_invalid_values_skipped_valid_ones_written(tmp_path, capsys):
    """A bad --dpi/--parallel/--lang skips only its own key; the rest bridge."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--dpi", "2000", "--parallel", "999", "--lang", "!!", "--calibre"],
           settings_file=str(cfg))
    saved = _load(cfg)
    # The valid boolean still lands; each invalid value is skipped, not written.
    assert saved["calibre"] is True
    assert "dpi" not in saved
    assert "parallel" not in saved
    assert "lang" not in saved
    err = capsys.readouterr().err
    assert err.count("Warning:") == 1
    assert "--dpi 2000" in err and "--parallel 999" in err and "--lang !!" in err


def test_unmappable_flags_warn_once_and_write_nothing(tmp_path, capsys):
    """CLI-only and unknown flags warn once; the file is not touched."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--json", "--pages", "1-10", "--force-ocr", "--benchmark", "h.jsonl", "--bogus"],
           settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)
    err = capsys.readouterr().err
    assert err.count("Warning:") == 1
    for flag in ("--json", "--pages", "--force-ocr", "--benchmark", "--bogus"):
        assert flag in err


def test_files_from_cli_only_ignored(tmp_path, capsys):
    """Roadmap 54: --files-from is CLI-only — the GUI bridge reports it
    ignored and writes nothing (the GUI picks its source folder in the app)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--files-from", "/tmp/list.txt"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)      # settings untouched
    assert "--files-from" in capsys.readouterr().err


def test_fresh_cli_only_ignored(tmp_path, capsys):
    """Roadmap 122: --fresh is CLI-only — the GUI bridge reports it ignored
    and writes nothing (the GUI keeps automatic resume)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--fresh"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)      # settings untouched
    assert "--fresh" in capsys.readouterr().err


def test_order_cli_only_ignored(tmp_path, capsys):
    """Roadmap 68: --order is CLI-only — the GUI bridge reports it ignored
    and writes nothing (the GUI converts in discovery order)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--order", "size"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)      # settings untouched
    assert "--order" in capsys.readouterr().err


def test_retries_cli_only_ignored(tmp_path, capsys):
    """Roadmap 88: --retries is CLI-only — the GUI bridge reports it ignored
    and writes nothing (the GUI surface comes later)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--retries", "3"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)      # settings untouched
    assert "--retries" in capsys.readouterr().err


def test_max_hours_maps_to_settings_key(tmp_path, capsys):
    """Roadmap 96: --max-hours maps onto the max_hours settings key (the GUI
    surface landed — the bridge writes it persistently); an invalid value
    warns and skips only its own key, the remaining flags still bridge."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--max-hours", "6"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["max_hours"] == 6.0
    assert saved["theme"] == "light"  # fonts/theme survive the merge-write
    # Invalid value: warn-and-skip its own key.
    cfg.write_text(_BASE)
    bridge(["--max-hours", "lots", "--parallel", "4"], settings_file=str(cfg))
    saved = _load(cfg)
    assert "max_hours" not in saved
    assert saved["parallel"] == 4
    assert "--max-hours lots" in capsys.readouterr().err


def test_page_band_maps_to_settings_keys(tmp_path, capsys):
    """Roadmap 96: --min-pages/--max-pages map onto their settings keys
    (non-negative ints); negative bounds warn-and-skip."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--min-pages", "100", "--max-pages", "500"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["min_pages"] == 100
    assert saved["max_pages"] == 500
    # Negative bound: invalid — warn-and-skip.
    cfg.write_text(_BASE)
    bridge(["--min-pages", "-5"], settings_file=str(cfg))
    saved = _load(cfg)
    assert "min_pages" not in saved
    assert "--min-pages -5" in capsys.readouterr().err


def test_max_size_maps_to_settings_key(tmp_path, capsys):
    """Roadmap 96: --max-size maps onto the max_size settings key —
    'auto' verbatim, whole-MB ints as ints; garbage warns-and-skips."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--max-size", "auto"], settings_file=str(cfg))
    assert _load(cfg)["max_size"] == "auto"
    cfg.write_text(_BASE)
    bridge(["--max-size", "2048"], settings_file=str(cfg))
    assert _load(cfg)["max_size"] == 2048
    # Garbage: warn-and-skip.
    cfg.write_text(_BASE)
    bridge(["--max-size", "huge"], settings_file=str(cfg))
    assert "max_size" not in _load(cfg)
    assert "--max-size huge" in capsys.readouterr().err


def test_reconvert_reason_cli_only_ignored(tmp_path, capsys):
    """Roadmap 95: --reconvert-reason is CLI-only — the GUI bridge reports it
    ignored and writes nothing (the GUI surface comes later)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["--reconvert-reason", "ocr-failed"], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)      # settings untouched
    assert "--reconvert-reason" in capsys.readouterr().err


def test_source_positional_ignored_output_mapped(tmp_path, capsys):
    """First positional (source) has no settings key; second maps to output_dir."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge(["srcdir", "outdir"], settings_file=str(cfg))
    saved = _load(cfg)
    assert saved["output_dir"].endswith("outdir")
    assert "srcdir" not in saved  # the source folder never becomes a settings key
    assert "srcdir" in capsys.readouterr().err  # ... but the user is told it was ignored


def test_settings_flag_selects_target_file(tmp_path):
    """--settings picks which settings.yml receives the merge-write."""
    target = tmp_path / "custom.yml"
    target.write_text(_BASE)
    bridge(["--settings", str(target), "--dpi", "150"], settings_file=None)
    saved = _load(target)
    assert saved["dpi"] == 150
    assert saved["theme"] == "light"


def test_main_never_raises_on_garbage(capsys):
    """main() exits 0 and warns even when the bridge cannot complete."""
    assert main(["--totally-unknown-flag", "--gui"]) == 0
    assert "Warning:" in capsys.readouterr().err


def test_no_args_writes_nothing(tmp_path):
    """A bare GUI launch (no CLI args) leaves settings.yml untouched."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text(_BASE)
    bridge([], settings_file=str(cfg))
    assert _load(cfg) == yaml.safe_load(_BASE)