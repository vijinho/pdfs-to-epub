"""Real tests for pdfs_to_epub.settings (validation / load / save / cli json)."""

from pathlib import Path

import yaml

import pdfs_to_epub.settings as settings_mod
from pdfs_to_epub.settings import (
    DEFAULTS,
    cli_settings_json,
    default_settings,
    explicit_parallel,
    load_settings,
    migrate_settings,
    resolve_context,
    save_settings,
    validate_settings,
)


def test_default_settings_shape():
    """Tests default settings shape."""
    d = default_settings()
    for key in ("running_hours_enabled", "start_hour", "stop_hour", "parallel",
                "jobs", "dpi", "output_dir", "save_logs",
                "log_file", "keep_markdown", "theme", "font_sans", "font_mono",
                "max_hours", "min_pages", "max_pages", "max_size",
                "health_load_window_seconds",
                "copy_back_output", "copy_back_library",
                "copy_back_resolver", "copy_back_layout"):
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
    # Roadmap 152: the health load window defaults to the B113 window.
    from pdfs_to_epub.server_health import LOAD_WINDOW_SECONDS
    assert d["health_load_window_seconds"] == LOAD_WINDOW_SECONDS
    # Roadmap 159: the copy-back defaults — empty strings (unset); the CLI
    # built-ins ("path" / "foldered") apply when unset.
    assert d["copy_back_output"] == ""
    assert d["copy_back_library"] == ""
    assert d["copy_back_resolver"] == ""
    assert d["copy_back_layout"] == ""


def test_copy_back_settings_choices_and_round_trip(tmp_path):
    """Roadmap 159: the copy-back keys — the resolver/layout are closed
    choices (invalid -> unset ""), the roots are stripped strings
    (non-strings -> unset ""), and valid values round-trip through
    save/load."""
    # Closed choices kept verbatim.
    assert validate_settings({"copy_back_resolver": "match"})["copy_back_resolver"] == "match"
    assert validate_settings({"copy_back_layout": "flat"})["copy_back_layout"] == "flat"
    # Invalid choices fall back to unset (the CLI built-ins then apply).
    assert validate_settings({"copy_back_resolver": "bogus"})["copy_back_resolver"] == ""
    assert validate_settings({"copy_back_layout": 42})["copy_back_layout"] == ""
    assert validate_settings({"copy_back_resolver": None})["copy_back_resolver"] == ""
    # Roots: stripped strings; non-strings fall back to unset.
    assert validate_settings({"copy_back_output": "  /srv/out  "})["copy_back_output"] == "/srv/out"
    assert validate_settings({"copy_back_library": 7})["copy_back_library"] == ""
    # Round-trip through save/load.
    f = tmp_path / "settings.yml"
    save_settings({"copy_back_output": "/srv/out", "copy_back_library": "/srv/lib",
                   "copy_back_resolver": "match", "copy_back_layout": "flat"},
                  settings_file=f)
    loaded = load_settings(f)
    assert loaded["copy_back_output"] == "/srv/out"
    assert loaded["copy_back_library"] == "/srv/lib"
    assert loaded["copy_back_resolver"] == "match"
    assert loaded["copy_back_layout"] == "flat"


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


def test_health_load_window_key_defaults_and_validates():
    """Roadmap 152: health_load_window_seconds defaults to the B113 window
    (LOAD_WINDOW_SECONDS, 300 s) and validates like max_hours — any
    non-negative number is kept (0 disables the tolerance, the pre-B113
    strict behaviour); negative or unparseable values fall back to the
    default (the schema convention: invalid → default, never clamped)."""
    from pdfs_to_epub.server_health import LOAD_WINDOW_SECONDS
    assert validate_settings({})["health_load_window_seconds"] == LOAD_WINDOW_SECONDS
    assert validate_settings({"health_load_window_seconds": 600})["health_load_window_seconds"] == 600.0
    assert validate_settings({"health_load_window_seconds": 0})["health_load_window_seconds"] == 0.0
    assert validate_settings({"health_load_window_seconds": 45.5})["health_load_window_seconds"] == 45.5
    assert validate_settings({"health_load_window_seconds": -1})["health_load_window_seconds"] == LOAD_WINDOW_SECONDS
    assert validate_settings({"health_load_window_seconds": "abc"})["health_load_window_seconds"] == LOAD_WINDOW_SECONDS
    assert validate_settings({"health_load_window_seconds": None})["health_load_window_seconds"] == LOAD_WINDOW_SECONDS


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


# ── Coverage pins (roadmap 149) — the path resolution, best-effort seams,
#    and the migration facade ─────────────────────────────────────────────────

def test_default_settings_file_repo_fallback(tmp_path, monkeypatch):
    """_default_settings_file dev fallback: with no user-installed settings.yml
    a repo checkout (settings.yml + pyproject.toml beside the package) wins;
    a stray settings.yml WITHOUT pyproject.toml falls through to the user path
    (the stray-file guard)."""
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    user_path = fake_home / ".config" / "pdfs-to-epub" / "settings.yml"

    # A repo checkout: settings.yml + pyproject.toml beside the package.
    repo = tmp_path / "repo"
    pkg = repo / "pdfs_to_epub"
    pkg.mkdir(parents=True)
    (repo / "settings.yml").write_text("dpi: 96\n")
    (repo / "pyproject.toml").write_text("[project]\n")
    fake_file = pkg / "settings.py"
    monkeypatch.setattr(settings_mod, "__file__", str(fake_file))
    assert settings_mod._default_settings_file() == \
        fake_file.resolve().parent.parent / "settings.yml"

    # A stray settings.yml without pyproject.toml — the guard holds.
    stray = tmp_path / "stray"
    pkg2 = stray / "pdfs_to_epub"
    pkg2.mkdir(parents=True)
    (stray / "settings.yml").write_text("dpi: 96\n")
    monkeypatch.setattr(settings_mod, "__file__", str(pkg2 / "settings.py"))
    assert settings_mod._default_settings_file() == user_path


def test_lazy_settings_file_protocol(tmp_path, monkeypatch):
    """_LazySettingsFile resolves the path on every access (import order /
    cwd changes never bake a stale path): __str__/__repr__/exists/read_text/
    parent/__eq__/__hash__ all track the resolved default."""
    fake_home = tmp_path / "home"
    cfg = fake_home / ".config" / "pdfs-to-epub"
    cfg.mkdir(parents=True)
    (cfg / "settings.yml").write_text("dpi: 150\n")
    monkeypatch.setattr(Path, "home", lambda: fake_home)
    lazy = settings_mod._LazySettingsFile()
    assert str(lazy) == str(cfg / "settings.yml")           # __str__
    assert repr(lazy) == f"_LazySettingsFile({str(cfg / 'settings.yml')!r})"
    assert lazy.exists()                                     # exists
    assert lazy.read_text() == "dpi: 150\n"                  # read_text
    assert lazy.parent == cfg                                # parent
    assert lazy == str(cfg / "settings.yml")                 # __eq__ vs a str
    assert (lazy == 42) is False                             # __eq__ non-path -> False
    assert hash(lazy) == hash(str(cfg / "settings.yml"))     # __hash__


def test_load_settings_corrupt_file_uses_defaults(tmp_path):
    """load_settings is non-fatal on a corrupt file — the parse failure is
    logged and the defaults are returned (missing/unreadable/corrupt alike)."""
    bad = tmp_path / "settings.yml"
    bad.write_text("dpi: [unclosed\n")
    assert load_settings(settings_file=bad) == default_settings()


def test_save_settings_failure_is_swallowed(tmp_path):
    """save_settings persistence is best-effort — a target that cannot be
    written (a directory in the file's place) is logged, never raised."""
    blocker = tmp_path / "blocker"
    blocker.mkdir()                       # open(path, "w") raises IsADirectoryError
    save_settings({"dpi": 150}, settings_file=blocker)   # never raises


def test_explicit_parallel_non_dict_returns_none(tmp_path):
    """explicit_parallel: a non-dict YAML file (a list) carries no pin —
    None, never a crash."""
    f = tmp_path / "settings.yml"
    f.write_text("- a\n- b\n")
    assert explicit_parallel(settings_file=f) is None


def test_resolve_context_falls_back_to_settings_output_dir(tmp_path):
    """resolve_context: the CLI output unset — the output_dir saved in the
    settings is used (the fallback line); the resolved context carries it."""
    settings = {"output_dir": str(tmp_path / "out")}
    ctx = resolve_context(tmp_path, None, settings=settings)
    assert ctx["output_dir"] == (tmp_path / "out").resolve()
    assert ctx["explicit_output"] is True      # the settings dir counts as explicit


def test_cli_settings_json_corrupt_file_defaults(tmp_path):
    """cli_settings_json on a corrupt file: the parse failure yields empty
    raw, so the CLI falls back to its own defaults (None keys, no crash)."""
    bad = tmp_path / "settings.yml"
    bad.write_text("dpi: [unclosed\n")
    j = cli_settings_json(settings_file=bad)
    assert j["parallel"] is None
    assert j["dpi"] is None


def test_read_raw_corrupt_file_empty(tmp_path):
    """_read_raw: a corrupt file reads as empty (the migration/persist
    callers treat it as "no existing keys")."""
    bad = tmp_path / "settings.yml"
    bad.write_text("dpi: [unclosed\n")
    assert settings_mod._read_raw(bad) == {}


def test_write_raw_failure_is_swallowed(tmp_path, monkeypatch):
    """_write_raw never raises — an atomic-replace failure (disk gone) is
    logged, the caller keeps running."""
    def boom(tmp, path, text, *, mkdir=False):
        """Test helper: boom — raise so the swallow path runs."""
        raise OSError("disk gone")

    monkeypatch.setattr(settings_mod, "atomic_replace", boom)
    settings_mod._write_raw(tmp_path / "settings.yml", {"dpi": 150})  # never raises


def test_migrate_settings_drops_unknown_and_stamps_version(tmp_path):
    """migrate_settings (item 11): drops unknown keys, fills missing ones
    with defaults, stamps the schema version, and is idempotent — a second
    pass yields the same result and the file carries the stamp."""
    f = tmp_path / "settings.yml"
    f.write_text("dpi: 137\nunknown_key: x\n")
    result = migrate_settings(settings_file=f)
    assert result["dpi"] == 137                    # the known key survives
    assert "unknown_key" not in result             # the unknown key is dropped
    assert "_version" not in result                # the return is the schema view (no internal keys)
    # idempotent — a second pass yields the same result
    assert migrate_settings(settings_file=f) == result
    # the FILE carries the stamp (the internal key is persisted, not returned)
    stamped = yaml.safe_load(f.read_text())
    assert stamped["_version"] == settings_mod.SCHEMA_VERSION
    assert stamped["dpi"] == 137
