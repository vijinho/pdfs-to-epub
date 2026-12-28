"""Real tests for pdfs_to_epub.settings (validation / load / save / cli json)."""


from pdfs_to_epub.settings import (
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
                "dpi", "output_dir", "save_logs",
                "log_file", "keep_markdown", "theme", "font_sans", "font_mono"):
        assert key in d
    assert d["theme"] == "dark"
    assert d["keep_markdown"] is True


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
