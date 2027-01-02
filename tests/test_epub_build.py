"""Hermetic tests for the pandoc build seam and the epub CLI entry (roadmap 149).

No real pandoc run: ``run_text`` is patched at the seam the build resolves
(the epub module's own namespace for direct calls; the shared subprocess_utils
module for the runpy-executed ``__main__`` block, which re-binds the import at
execution time). These pin the retry loop's deterministic/transient
classification, the timeout / missing-pandoc / generic-error failure shapes,
the strict-epub epubcheck gate, and the CLI entry block (validation error,
success, and build-failure exits).
"""

import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import pdfs_to_epub.epub as epub_mod
import pdfs_to_epub.subprocess_utils as su


class FakeResult:
    """run_text stand-in: scripted stdout/stderr/returncode."""

    def __init__(self, stdout: str = "", stderr: str = "", returncode: int = 0):
        """Attach the scripted outcome."""
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def _md(tmp_path, stem: str = "book") -> Path:
    """Test helper: _md — a non-empty source Markdown for the build."""
    md = tmp_path / f"{stem}.md"
    md.write_text(f"# {stem.title()}\n\nBody text.\n")
    return md


def _no_epubcheck(monkeypatch):
    """Patch the build-time probe out (epubcheck absent — the probe skips)."""
    monkeypatch.setattr(epub_mod, "run_epubcheck", lambda *a, **k: (False, [], []))


def test_pandoc_deterministic_failure_reports_without_retry(tmp_path, monkeypatch):
    """A deterministic pandoc failure (invalid-input class) is reported once
    and never retried — the build fails with the output text in messages."""
    md = _md(tmp_path)
    epub = tmp_path / "book.epub"
    calls: list = []

    def fake_run_text(cmd, timeout):
        """Test helper: fake_run_text — record the argv, fail deterministically."""
        calls.append(list(cmd))
        return FakeResult(stdout="pandoc: input invalid\n", returncode=1)

    monkeypatch.setattr(epub_mod, "run_text", fake_run_text)
    ok, messages = epub_mod.make_epub(md, epub)
    assert ok is False
    assert len(calls) == 1                    # no retry — the failure is deterministic
    assert any("invalid" in m for m in messages)   # the output text is surfaced


def test_pandoc_transient_failure_retries_then_succeeds(tmp_path, monkeypatch):
    """A transient failure (resource-exhaustion class) retries with linear
    backoff; the second attempt succeeds and the build completes."""
    md = _md(tmp_path)
    epub = tmp_path / "book.epub"
    calls: list = []
    sleeps: list = []

    def fake_run_text(cmd, timeout):
        """Test helper: fake_run_text — fail transiently once, then succeed."""
        calls.append(list(cmd))
        if len(calls) == 1:
            return FakeResult(stdout="disk resource temporarily unavailable\n",
                              returncode=1)
        epub.write_bytes(b"PK\x03\x04")       # the build produced the EPUB
        return FakeResult(stdout="", returncode=0)

    monkeypatch.setattr(epub_mod, "run_text", fake_run_text)
    monkeypatch.setattr(time, "sleep", lambda s: sleeps.append(s))
    _no_epubcheck(monkeypatch)
    ok, _messages = epub_mod.make_epub(md, epub)
    assert ok is True
    assert len(calls) == 2                    # retried once
    assert sleeps == [5]                      # the first backoff step (linear, from 5s)


def test_pandoc_timeout_missing_and_error_paths(tmp_path, monkeypatch):
    """The three non-retryable failure shapes, each with its own message:
    the timeout cap, pandoc absent from PATH, and any other spawn error."""
    md = _md(tmp_path)

    # Timeout: the wall cap expired — fails, logged only (no message line).
    def timeout_run(cmd, timeout):
        """Test helper: timeout_run — raise the timeout shape."""
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(epub_mod, "run_text", timeout_run)
    ok, messages = epub_mod.make_epub(md, tmp_path / "t.epub")
    assert ok is False and messages == []

    # Missing: pandoc not on PATH — a named message line.
    def missing(cmd, timeout):
        """Test helper: missing — raise the not-found shape."""
        raise FileNotFoundError("pandoc")

    monkeypatch.setattr(epub_mod, "run_text", missing)
    ok, messages = epub_mod.make_epub(md, tmp_path / "m.epub")
    assert ok is False
    assert any("pandoc not found in PATH" in m for m in messages)

    # Generic: any other spawn error — surfaced with its text.
    def boom(cmd, timeout):
        """Test helper: boom — raise a generic spawn failure."""
        raise OSError("fork failed")

    monkeypatch.setattr(epub_mod, "run_text", boom)
    ok, messages = epub_mod.make_epub(md, tmp_path / "e.epub")
    assert ok is False
    assert any("pandoc error" in m and "fork failed" in m for m in messages)


def test_strict_epub_gate_fails_build_on_error_lines(tmp_path, monkeypatch):
    """The epubcheck gate (roadmap 77 + B82 stance): ERROR/FATAL lines fail a
    strict build loudly; the same lines are warnings-only otherwise; a probe
    that raises never fails the build (best-effort validation)."""
    md = _md(tmp_path)
    epub = tmp_path / "book.epub"

    def fake_run_text(cmd, timeout):
        """Test helper: fake_run_text — succeed and produce the EPUB."""
        epub.write_bytes(b"PK\x03\x04")
        return FakeResult(stdout="", returncode=0)

    monkeypatch.setattr(epub_mod, "run_text", fake_run_text)

    # strict_epub + bad lines — the build fails with the lines in messages.
    monkeypatch.setattr(epub_mod, "run_epubcheck",
                        lambda *a, **k: (True, ["ERROR: bad item"], ["ERROR: bad item"]))
    ok, messages = epub_mod.make_epub(md, epub, strict_epub=True, force=True)
    assert ok is False
    assert any("epubcheck: ERROR: bad item" in m for m in messages)

    # Non-strict — the same findings are warnings only; the build passes.
    ok, messages = epub_mod.make_epub(md, epub, strict_epub=False, force=True)
    assert ok is True

    # The probe raising — best-effort: logged, the build still passes.
    def raising(*a, **k):
        """Test helper: raising — the probe itself fails."""
        raise OSError("epubcheck broken")

    monkeypatch.setattr(epub_mod, "run_epubcheck", raising)
    ok, _messages = epub_mod.make_epub(md, epub, force=True)
    assert ok is True


# ── The __main__ CLI entry block (runpy re-executes the module under __main__)
# The block re-binds run_text from subprocess_utils at execution time, so the
# patch rides the shared module; the epubcheck probe is gated via shutil.which.

def test_epub_main_cli_validation_error(tmp_path, monkeypatch, capsys):
    """The CLI entry: an out-of-range --toc-depth is a usage error (exit 2,
    message on stderr) before any build runs."""
    md = _md(tmp_path)
    monkeypatch.setattr(sys, "argv", ["epub", str(md), "--toc-depth", "10"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("pdfs_to_epub.epub", run_name="__main__")
    assert exc.value.code == 2
    assert "toc-depth" in capsys.readouterr().err


def test_epub_main_cli_success_with_explicit_output(tmp_path, monkeypatch):
    """The CLI entry end-to-end: an explicit --output and an existing --cover
    ride through validation into the build; the EPUB lands at the requested
    path and the CLI exits 0."""
    md = _md(tmp_path)
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG")
    out_epub = tmp_path / "custom.epub"

    def fake_run_text(cmd, timeout):
        """Test helper: fake_run_text — write the EPUB at the --output path."""
        out = Path(cmd[cmd.index("--output") + 1])
        out.write_bytes(b"PK\x03\x04")
        return FakeResult(stdout="", returncode=0)

    monkeypatch.setattr(su, "run_text", fake_run_text)
    monkeypatch.setattr(shutil, "which", lambda name: None)   # epubcheck absent
    monkeypatch.setattr(sys, "argv",
                        ["epub", str(md), "--output", str(out_epub),
                         "--cover", str(cover)])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("pdfs_to_epub.epub", run_name="__main__")
    assert exc.value.code == 0
    assert out_epub.exists()                 # the build landed at the requested path


def test_epub_main_cli_failure_exits_1(tmp_path, monkeypatch, capsys):
    """The CLI entry failure path: a deterministic build failure exits 1 and
    the output text is printed (the user sees why the EPUB is missing)."""
    md = _md(tmp_path)

    def fake_run_text(cmd, timeout):
        """Test helper: fake_run_text — fail deterministically."""
        return FakeResult(stdout="pandoc: input invalid\n", returncode=1)

    monkeypatch.setattr(su, "run_text", fake_run_text)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "argv", ["epub", str(md)])       # no --output: the sibling default
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("pdfs_to_epub.epub", run_name="__main__")
    assert exc.value.code == 1
    assert "invalid" in capsys.readouterr().out
    assert not (tmp_path / "book.epub").exists()              # no EPUB was produced