"""Real tests for pdfs_to_epub.settings (validation / load / save / cli json)."""

import yaml

from pdfs_to_epub.settings import (
    DEFAULTS,
    cli_settings_json,
    default_settings,
    load_settings,
    save_settings,
    validate_settings,
)


def test_default_settings_shape():
    """Tests default settings shape."""
    d = default_settings()
    for key in ("running_hours_enabled", "start_hour", "stop_hour", "parallel",
                "jobs", "dpi", "output_dir", "save_logs",
                "log_file", "keep_markdown", "theme", "font_sans", "font_mono",
                "max_hours", "min_pages", "max_pages", "max_size"):
        assert key in d
    assert d["theme"] == "dark"
    assert d["keep_markdown"] is True
    # Roadmap 96: the cap defaults — the wall-time cap matches the always-on
    # CLI cap; the band/size caps start off.
    assert d["max_hours"] == 3.0
    assert d["min_pages"] is None
    assert d["max_pages"] is None
    assert d["max_size"] is None
    # Roadmap 118: the cross-PDF jobs default — serial (CLI parity).
    assert d["jobs"] == 1


def test_validate_settings_coerces_bool_strings():
    """Tests validate settings coerces bool strings."""
    assert validate_settings({"keep_markdown": "no"})["keep_markdown"] is False
    assert validate_settings({"keep_markdown": "yes"})["keep_markdown"] is True
    assert validate_settings({"running_hours_enabled": "0"})["running_hours_enabled"] is False


def test_validate_settings_out_of_range_falls_back_to_default():
    # Out-of-range values are replaced by the (auto-detected) default, not clamped
    """Tests validate settings out of range falls back to default."""
    assert validate_settings({"parallel": 999})["parallel"] == default_settings()["parallel"]
    assert validate_settings({"dpi": 5})["dpi"] == default_settings()["dpi"]
    assert validate_settings({"start_hour": 99})["start_hour"] == 0
    assert validate_settings({"parallel": 2})["parallel"] == 2  # in-range kept


def test_validate_settings_theme_whitelist():
    """Tests validate settings theme whitelist."""
    assert validate_settings({"theme": "light"})["theme"] == "light"
    assert validate_settings({"theme": "neon"})["theme"] == "dark"


def test_validate_settings_font_strings_kept():
    """Tests validate settings font strings kept."""
    assert validate_settings({"font_sans": "  Sora  "})["font_sans"] == "Sora"
    assert validate_settings({"font_sans": 42})["font_sans"] == ""


def test_validate_settings_non_dict_returns_defaults():
    """Tests validate settings non dict returns defaults."""
    assert validate_settings([1, 2, 3]) == default_settings()


def test_save_and_load_round_trip(tmp_path):
    """Tests save and load round trip."""
    f = tmp_path / "settings.yml"
    save_settings({"parallel": 8, "dpi": 150, "keep_markdown": False,
                   "theme": "light", "font_sans": "Sora", "run": 1},
                  settings_file=f)
    loaded = load_settings(f)
    assert loaded["parallel"] == 8
    assert loaded["dpi"] == 150
    assert loaded["keep_markdown"] is False
    assert loaded["theme"] == "light"
    assert loaded["font_sans"] == "Sora"


def test_save_settings_carries_internal_keys_over(tmp_path):
    """Roadmap 134: the stamp-only _version key is carried over on save —
    the settings dict is the schema view (validate_settings returns no
    internal keys), so without the carry-over every save erases the stamp
    from files that carry it. Carry-over, not stamping: a file without the
    stamp gains none (migrate_settings owns stamping)."""
    f = tmp_path / "settings.yml"
    f.write_text("_version: 1\nparallel: 2\n", encoding="utf-8")
    save_settings({"parallel": 2, "dpi": 96}, settings_file=f)
    raw = yaml.safe_load(f.read_text(encoding="utf-8"))
    assert raw["_version"] == 1  # the stamp is preserved
    assert raw["parallel"] == 2  # schema values still save
    assert load_settings(f)["parallel"] == 2
    # A file without the stamp gains none — carry-over only.
    g = tmp_path / "fresh.yml"
    save_settings({"parallel": 2}, settings_file=g)
    assert "_version" not in yaml.safe_load(g.read_text(encoding="utf-8"))


def test_jobs_key_serial_default_bounds_and_round_trip(tmp_path):
    """Roadmap 118: the `jobs` key defaults to 1 (serial, CLI parity),
    bounds like parallel ([1, 64] — the check_parallel space), and
    round-trips through save/load. Static default: _strip_auto_derived
    never touches it, so the value is persisted verbatim."""
    assert DEFAULTS["jobs"] == 1
    assert validate_settings({"jobs": 4})["jobs"] == 4        # in-range kept
    assert validate_settings({"jobs": 0})["jobs"] == 1        # out-of-range -> default
    assert validate_settings({"jobs": 65})["jobs"] == 1
    assert validate_settings({"jobs": "bogus"})["jobs"] == 1  # unparseable -> default
    f = tmp_path / "settings.yml"
    save_settings({"jobs": 3}, settings_file=f)
    assert load_settings(f)["jobs"] == 3                      # round-trip


def test_allow_mount_output_key_default_bool_and_round_trip(tmp_path):
    """Roadmap 133: the `allow_mount_output` key defaults to False (the
    system-path refusal unchanged without it), parses as a bool (truthy/
    falsy tokens; unparseable falls back), and round-trips through
    save/load. Static default: _strip_auto_derived never touches it, so
    the value is persisted verbatim."""
    assert DEFAULTS["allow_mount_output"] is False
    assert validate_settings({"allow_mount_output": True})["allow_mount_output"] is True
    assert validate_settings({"allow_mount_output": "true"})["allow_mount_output"] is True
    assert validate_settings({"allow_mount_output": "false"})["allow_mount_output"] is False
    assert validate_settings({"allow_mount_output": "bogus"})["allow_mount_output"] is False
    f = tmp_path / "settings.yml"
    save_settings({"allow_mount_output": True}, settings_file=f)
    assert load_settings(f)["allow_mount_output"] is True      # round-trip


def test_cli_settings_json_omits_invalid(tmp_path):
    """Tests cli settings json omits invalid."""
    f = tmp_path / "s.yaml"
    f.write_text("parallel: not-a-number\nkeep_markdown: false\noutput_dir: /x\n")
    j = cli_settings_json(f)
    assert j["parallel"] is None
    assert j["keep_markdown"] is False
    assert j["output_dir"] == "/x"


def test_cli_settings_json_defaults_when_file_missing(tmp_path):
    """Tests cli settings json defaults when file missing."""
    j = cli_settings_json(tmp_path / "missing.yaml")
    assert j["parallel"] is None
    assert j["keep_markdown"] is True


def test_benchmark_key_is_opt_in(tmp_path):
    """Item 26: the `benchmark` settings key defaults to False and round-trips.

    validate_settings coerces it through _parse_bool like every other boolean
    key; DEFAULTS carries False so an unset file keeps GUI benchmarking off.
    """
    assert default_settings()["benchmark"] is False
    assert validate_settings({"benchmark": True})["benchmark"] is True
    assert validate_settings({"benchmark": "true"})["benchmark"] is True
    assert validate_settings({"benchmark": "bogus"})["benchmark"] is False
    assert validate_settings({})["benchmark"] is False
    f = tmp_path / "s.yaml"
    save_settings({"parallel": 1, "dpi": 96, "benchmark": True}, settings_file=f)
    assert load_settings(f)["benchmark"] is True


def test_cli_settings_json_keep_markdown_matches_validate_settings(tmp_path):
    """B29: both settings views coerce keep_markdown with the same rule.

    cli_settings_json used an inline falsy-token rule that disagreed with
    validate_settings (check_bool) on unparseable strings; both now go
    through _parse_bool — one owner, one answer.
    """
    f = tmp_path / "s.yaml"
    # Unparseable string: both views say False (check_bool truthy set).
    f.write_text("keep_markdown: bogus\n")
    assert cli_settings_json(f)["keep_markdown"] is False
    assert validate_settings({"keep_markdown": "bogus"})["keep_markdown"] is False
    # Falsy tokens agree in both views (YAML parses false/no/off as bool False).
    for token in ("false", "no", "off"):
        f.write_text(f"keep_markdown: {token}\n")
        assert cli_settings_json(f)["keep_markdown"] is False
    # Truthy tokens agree in both views.
    for token in ("true", "yes", "1", "on"):
        f.write_text(f"keep_markdown: {token}\n")
        assert cli_settings_json(f)["keep_markdown"] is True
    # YAML int 0 is neither str nor bool → check_bool falls to the default
    # (True) in BOTH views — the pre-fix JSON view said False for 0; the
    # canonical owner (validate_settings/check_bool) wins, per B29's decision.
    f.write_text("keep_markdown: 0\n")
    assert cli_settings_json(f)["keep_markdown"] is True
    assert validate_settings({"keep_markdown": 0})["keep_markdown"] is True
    # Missing key defaults True in both views.
    f.write_text("parallel: 4\n")
    assert cli_settings_json(f)["keep_markdown"] is True
    assert validate_settings({})["keep_markdown"] is True


def test_preserve_folders_defaults_true():
    """Tests preserve folders defaults to True (preserved layout)."""
    assert default_settings()["preserve_folders"] is True


def test_preserve_folders_validated():
    """Tests preserve folders validated."""
    assert validate_settings({"preserve_folders": "yes"})["preserve_folders"] is True
    assert validate_settings({"preserve_folders": "bogus"})["preserve_folders"] is False  # unparseable string → False
    assert validate_settings({"preserve_folders": "no"})["preserve_folders"] is False
    assert validate_settings({"preserve_folders": True})["preserve_folders"] is True


def test_max_hours_key_defaults_and_validates():
    """Roadmap 96: max_hours defaults to the always-on cap (3.0) and
    validates like the CLI flag — any non-negative number is kept (0
    disables the cap); negative or unparseable values fall back to the
    default (the schema convention: invalid → default, never clamped)."""
    from pdfs_to_epub.walltime_policy import DEFAULT_MAX_HOURS
    assert validate_settings({})["max_hours"] == DEFAULT_MAX_HOURS
    assert validate_settings({"max_hours": 6})["max_hours"] == 6.0
    assert validate_settings({"max_hours": 0})["max_hours"] == 0.0  # disabled
    assert validate_settings({"max_hours": 1.5})["max_hours"] == 1.5
    assert validate_settings({"max_hours": -1})["max_hours"] == DEFAULT_MAX_HOURS
    assert validate_settings({"max_hours": "abc"})["max_hours"] == DEFAULT_MAX_HOURS
    assert validate_settings({"max_hours": None})["max_hours"] == DEFAULT_MAX_HOURS


def test_page_band_keys_validate():
    """Roadmap 96: the min/max page bounds default off (None) and coerce
    non-negative ints; invalid values fall back to off (the bound's
    default) so a corrupt file never silently narrows the band."""
    assert validate_settings({})["min_pages"] is None
    assert validate_settings({"min_pages": 100})["min_pages"] == 100
    assert validate_settings({"max_pages": 500})["max_pages"] == 500
    assert validate_settings({"min_pages": 0})["min_pages"] == 0
    assert validate_settings({"min_pages": -5})["min_pages"] is None
    assert validate_settings({"min_pages": "abc"})["min_pages"] is None
    assert validate_settings({"max_pages": None})["max_pages"] is None


def test_max_size_key_validates():
    """Roadmap 96: max_size defaults off (None); 'auto' and non-negative
    whole-MB ints are kept (0 = no filter); anything else falls back to
    off — the CLI's value space (roadmap 91)."""
    assert validate_settings({})["max_size"] is None
    assert validate_settings({"max_size": "auto"})["max_size"] == "auto"
    assert validate_settings({"max_size": 2048})["max_size"] == 2048
    assert validate_settings({"max_size": 0})["max_size"] == 0  # no filter
    assert validate_settings({"max_size": "big"})["max_size"] is None
    assert validate_settings({"max_size": -1})["max_size"] is None
    assert validate_settings({"max_size": None})["max_size"] is None
