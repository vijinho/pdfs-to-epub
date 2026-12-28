"""Tests for the post-conversion completion hook (roadmap item 41).

The user script receives the output file paths as pass-through arguments
(argv-list, no shell) after each EPUB build completes; warn-only on any
failure, never blocks the run. Covers epub_jobs.run_completion_hook (the
shared runner), the settings key round-trip, the gui_bridge mapping, and the
CLI wiring end-to-end with the OCR/EPUB spawns monkeypatched out.
"""

from helpers import fake_hw, no_conda, no_epubs, touch_pdf
from helpers import settings_file as mk_settings_file

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.cli import main
from pdfs_to_epub.epub_jobs import run_completion_hook
from pdfs_to_epub.gui_bridge import map_cli_args
from pdfs_to_epub.settings import DEFAULTS, load_settings, save_settings


def _hook_script(tmp_path, body=None, log_name="hook-args.txt"):
    """Write an executable on-complete script that logs its argv; return its path."""
    script = tmp_path / "hook.sh"
    if body is None:
        body = f'printf \'%s\\n\' "$@" > "{tmp_path / log_name}"\n'
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(0o755)
    return script


def _read_log(tmp_path, log_name="hook-args.txt"):
    """Read the hook's recorded argv lines."""
    return (tmp_path / log_name).read_text().splitlines()


# ── run_completion_hook (shared runner) ─────────────────────────────────────


def test_hook_passes_paths_as_argv(tmp_path):
    """A successful hook receives [epub, md, source] as arguments and returns None."""
    script = _hook_script(tmp_path)
    epub, md, src = tmp_path / "b.epub", tmp_path / "b.md", tmp_path / "b.pdf"
    warn = run_completion_hook(script, epub, md, src)
    assert warn is None
    assert _read_log(tmp_path) == [str(epub), str(md), str(src)]


def test_hook_omits_missing_paths(tmp_path):
    """None inputs are omitted — the script never sees an empty argument."""
    script = _hook_script(tmp_path)
    epub, src = tmp_path / "b.epub", tmp_path / "b.pdf"
    warn = run_completion_hook(script, epub, None, src)
    assert warn is None
    assert _read_log(tmp_path) == [str(epub), str(src)]


def test_hook_nonzero_exit_warns(tmp_path):
    """A non-zero exit warns with the script's own error text; never raises."""
    script = _hook_script(tmp_path, body='echo boom >&2\nexit 3\n')
    warn = run_completion_hook(script, tmp_path / "b.epub")
    assert warn is not None
    assert "exited 3" in warn
    assert "boom" in warn


def test_hook_missing_script_warns(tmp_path):
    """A missing script warns 'not found' (warn-only)."""
    warn = run_completion_hook(tmp_path / "nope.sh", tmp_path / "b.epub")
    assert warn is not None and "not found" in warn


def test_hook_not_executable_warns(tmp_path):
    """A non-executable script warns 'not executable' (warn-only)."""
    script = tmp_path / "hook.sh"
    script.write_text("#!/bin/sh\nexit 0\n")
    script.chmod(0o644)
    warn = run_completion_hook(script, tmp_path / "b.epub")
    assert warn is not None and "not executable" in warn


def test_hook_timeout_warns(tmp_path):
    """A hung script is abandoned after the timeout and warned about."""
    script = _hook_script(tmp_path, body="sleep 30\n")
    warn = run_completion_hook(script, tmp_path / "b.epub", timeout=0.2)
    assert warn is not None and "timed out" in warn


def test_hook_disabled_returns_none(tmp_path):
    """An empty script path disables the hook — nothing runs, no warning."""
    assert run_completion_hook("", tmp_path / "b.epub") is None
    assert run_completion_hook(None) is None


# ── settings key ────────────────────────────────────────────────────────────


def test_settings_on_complete_roundtrip(tmp_path):
    """on_complete survives load → save → load (the round-trip invariant)."""
    assert DEFAULTS["on_complete"] == ""  # disabled by default
    f = mk_settings_file(tmp_path, 'parallel: 1\ndpi: 96\non_complete: /tmp/hook.sh\n')
    loaded = load_settings(settings_file=f)
    assert loaded["on_complete"] == "/tmp/hook.sh"
    save_settings(loaded, settings_file=f)
    assert load_settings(settings_file=f)["on_complete"] == "/tmp/hook.sh"


def test_settings_on_complete_invalid_coerced(tmp_path):
    """A non-string on_complete falls back to the empty default."""
    f = tmp_path / "s.yml"
    f.write_text("on_complete: 123\n")
    assert load_settings(settings_file=f)["on_complete"] == ""


# ── gui_bridge mapping ──────────────────────────────────────────────────────


def test_bridge_maps_on_complete():
    """--on-complete bridges to the on_complete settings key (verbatim path)."""
    overrides, _settings, ignored = map_cli_args(["--on-complete", "/tmp/hook.sh"])
    assert overrides["on_complete"] == "/tmp/hook.sh"
    assert not [i for i in ignored if "on-complete" in i]


# ── CLI wiring (end-to-end, OCR/EPUB spawns monkeypatched out) ──────────────


def _fake_process_factory(md, tmp_path):
    """Write the intermediary markdown and report a converted result."""
    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": md.parent.name + ".pdf",
                "stem": md.parent.name, "md_file": str(md),
                "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}
    return fake_process


def test_cli_hook_fires_after_epub_build(monkeypatch, tmp_path, capsys):
    """The CLI fires the hook once after the EPUB build completes (rc 0)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)  # fake EPUB job exits 0
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    script = _hook_script(tmp_path)
    monkeypatch.setattr(pipeline, "process_pdf", _fake_process_factory(md, tmp_path))
    sfile = mk_settings_file(
        tmp_path, f"parallel: 1\ndpi: 96\nkeep_markdown: true\non_complete: {script}\n")
    rc = main(["--settings", str(sfile), str(src), str(out_dir)])
    assert rc == 0
    # The hook ran and received the source PDF path.
    log = _read_log(tmp_path)
    assert log, "hook did not run"
    assert str(pdf) in log


def test_cli_hook_failure_does_not_block(monkeypatch, tmp_path, capsys):
    """A failing hook warns but the run still exits 0 (warn-only)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    script = tmp_path / "hook.sh"
    script.write_text("#!/bin/sh\nexit 1\n")
    script.chmod(0o755)
    monkeypatch.setattr(pipeline, "process_pdf", _fake_process_factory(md, tmp_path))
    sfile = mk_settings_file(
        tmp_path, f"parallel: 1\ndpi: 96\nkeep_markdown: true\non_complete: {script}\n")
    rc = main(["--settings", str(sfile), str(src), str(out_dir)])
    captured = capsys.readouterr()
    assert rc == 0
    # The warning rides the human-readable stream (_emit → stdout, the same
    # stream as the [EPUB-RETRY] messages in the drain section).
    assert "on-complete script exited 1" in captured.out
