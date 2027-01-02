"""Real tests for the inbox watcher mode (roadmap 38).

Module-level: the pure policies (size-stability guard, quarantine record,
re-drop policy, report shape, observation window). CLI-level: --inbox end to
end with the OCR subprocess monkeypatched out (the established harness:
no_conda / fake_hw / no_epubs / fake process_pdf).
"""

import json
import threading
import time
from pathlib import Path

from helpers import count_driven_size, fake_hw, no_conda, no_epubs, touch_pdf

import pdfs_to_epub.inbox as inbox
import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.cli import main
from pdfs_to_epub.inbox import (
    apply_inbox_policy,
    content_changed,
    content_fingerprint,
    format_quarantine_report,
    load_record,
    observe_arrivals,
    quarantine_dir,
    quarantine_pdf,
    save_record,
    stable_pdfs,
)

# --- partial-file guard ---------------------------------------------------

def test_stable_pdfs_splits_stable_from_growing(monkeypatch, tmp_path):
    """Size-stability is count-driven (B68): the scripted _size sequence decides
    stable/growing/raced across polls — no sleep side effect drives the verdict."""
    stable_file = touch_pdf(tmp_path / "stable.pdf")
    growing_file = touch_pdf(tmp_path / "growing.pdf")
    raced_file = touch_pdf(tmp_path / "raced.pdf")

    # Per-poll size scripts: stable = equal sizes; growing = a size change;
    # raced = None at the later polls (file gone). polls=3 pins the count
    # parameter — the verdict follows the sequence at every poll.
    count_driven_size(monkeypatch, inbox, {
        stable_file: [5, 5, 5],
        growing_file: [5, 6],
        raced_file: [5, None],
    })
    # Keep the wall clock out of the decision: zero spacing (verdict is the
    # sequence, B68) — real sleeps would only add latency, not meaning.
    monkeypatch.setattr(inbox, "_STABILITY_POLL_S", 0.0)
    stable, unstable = stable_pdfs([stable_file, growing_file, raced_file], polls=3)
    assert stable == [stable_file]
    assert sorted(p.name for p in unstable) == ["growing.pdf", "raced.pdf"]


def test_stable_pdfs_empty(monkeypatch):
    """Empty inbox scan returns (empty, empty) without sleeping."""
    assert stable_pdfs([], poll_s=0) == ([], [])


# --- quarantine record ----------------------------------------------------

def test_record_round_trip_and_corruption(tmp_path):
    """Record survives a save/load round trip; a corrupt record degrades to {}."""
    qdir = tmp_path / "quarantine"
    save_record(qdir, {"a.pdf": {"size": 1, "mtime": 2.0, "sha256": "x", "reason": "boom"}})
    assert load_record(qdir)["a.pdf"]["reason"] == "boom"
    (qdir / inbox.QUARANTINE_RECORD).write_text("{not json", encoding="utf-8")
    assert load_record(qdir) == {}


def test_content_changed_identity_is_size_plus_hash(tmp_path):
    """Content identity is size+sha256 — a re-drop copy with a fresh mtime is unchanged."""
    a = touch_pdf(tmp_path / "a.pdf")
    fp = content_fingerprint(a)
    assert content_changed(a, fp) is False
    # Simulate a re-drop copy: same content, newer mtime.
    copy = tmp_path / "copy.pdf"
    copy.write_bytes(a.read_bytes())
    import os
    os.utime(copy, (fp["mtime"] + 100, fp["mtime"] + 100))
    assert content_changed(copy, fp) is False
    # Different content, same size — the hash decides.
    b = tmp_path / "b.pdf"
    b.write_bytes(a.read_bytes()[:-1] + b"Z")
    assert content_changed(b, fp) is True
    assert content_changed(b, {"size": fp["size"], "sha256": "different"}) is True
    # Empty record counts as changed.
    assert content_changed(a, {}) is True


def test_quarantine_pdf_moves_and_records(tmp_path):
    """quarantine_pdf moves the file under <source>/quarantine and records a fingerprint."""
    source = tmp_path / "inbox"
    source.mkdir()
    pdf = touch_pdf(source / "sub" / "book.pdf")
    entry = quarantine_pdf(pdf, source, "OCR exploded")
    dest = quarantine_dir(source) / "sub" / "book.pdf"
    assert dest.is_file() and not pdf.exists()
    assert entry["rel"] == "sub/book.pdf" and entry["action"] == "quarantined"
    rec = load_record(quarantine_dir(source))
    assert rec["sub/book.pdf"]["sha256"] == content_fingerprint(dest)["sha256"]
    assert rec["sub/book.pdf"]["reason"] == "OCR exploded"


def test_quarantine_pdf_supersedes_existing(tmp_path):
    """A re-failed name supersedes the older quarantined copy (newer wins)."""
    source = tmp_path / "inbox"
    source.mkdir()
    first = touch_pdf(source / "book.pdf")
    first.write_bytes(b"first")
    quarantine_pdf(first, source, "first failure")
    second = touch_pdf(source / "book.pdf")
    second.write_bytes(b"second-content")
    entry = quarantine_pdf(second, source, "second failure")
    rec = load_record(quarantine_dir(source))
    assert rec["book.pdf"]["reason"] == "second failure"
    assert entry["reason"] == "second failure"
    assert (quarantine_dir(source) / "book.pdf").read_bytes() == b"second-content"


# --- re-drop policy -------------------------------------------------------

def test_apply_inbox_policy_excludes_quarantine_and_skips_unstable(tmp_path, monkeypatch):
    """Quarantined files are not re-scanned; unstable files are skipped with a
    note. Stability is count-driven (B68): the scripted _size sequence marks
    the growing file — no sleep side effect."""
    source = tmp_path / "inbox"
    source.mkdir()
    qpdf = touch_pdf(quarantine_dir(source) / "q.pdf")
    in_pdf = touch_pdf(source / "in.pdf")
    unstable = touch_pdf(source / "up.pdf")

    # Count-driven stability (B68): up.pdf's scripted size grows between the
    # two polls; in.pdf/q.pdf read real sizes. Zero spacing for speed — the
    # verdict comes from the sequence, not the timing.
    count_driven_size(monkeypatch, inbox, {unstable: [7, 8]})
    monkeypatch.setattr(inbox, "_STABILITY_POLL_S", 0.0)
    convert, notes = apply_inbox_policy([qpdf, in_pdf, unstable], source)
    assert convert == [in_pdf]
    assert any(n["rel"] == "up.pdf" and n["reason"] == "partial file" for n in notes)


def test_apply_inbox_policy_unchanged_redrop_removed_changed_converts(tmp_path):
    """Unchanged re-drop: removed from the inbox (quarantined copy stands); changed: converts."""
    source = tmp_path / "inbox"
    source.mkdir()
    original = touch_pdf(source / "book.pdf")
    original.write_bytes(b"same-content")
    quarantine_pdf(original, source, "boom")
    # Re-drop an identical copy (fresh mtime, same content).
    redrop_same = touch_pdf(source / "book.pdf")
    redrop_same.write_bytes(b"same-content")
    # A changed re-drop under another name converts.
    redrop_diff = touch_pdf(source / "other.pdf")
    redrop_diff.write_bytes(b"different")
    convert, notes = apply_inbox_policy([redrop_same, redrop_diff], source)
    assert convert == [redrop_diff]
    assert not redrop_same.exists()  # removed — the quarantined copy stands
    assert any("unchanged re-drop" in n["note"] and n["rel"] == "book.pdf" for n in notes)


# --- observation window ---------------------------------------------------

def test_observe_arrivals_zero_wait_returns_immediately(tmp_path):
    """wait_s=0 exits without waiting (pure one-shot path)."""
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    t0 = time.monotonic()
    seen = observe_arrivals(inbox_dir, 0)
    assert seen == 0
    assert time.monotonic() - t0 < 1.0


def test_observe_arrivals_watchdog_counts_arrivals(tmp_path):
    """The watchdog Observer counts PDF arrivals inside the window.

    B110: the drop repeats through the window — `observer.start()`
    establishes the inotify watch asynchronously, so a single drop can land
    before the watch exists and its event is lost (under CI load the
    counter read 0). Repeated drops give every establishment chance to
    catch one; the assertion stays `seen >= 1` (at least one arrival).
    """
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()

    def _drop():
        """Test helper: _drop — deliver the PDF repeatedly mid-window."""
        for _ in range(5):
            time.sleep(0.25)
            touch_pdf(inbox_dir / "arrived.pdf")

    threading.Thread(target=_drop, daemon=True).start()
    seen = observe_arrivals(inbox_dir, 1.5)
    assert seen >= 1


def test_observe_polling_fallback_counts_arrivals(tmp_path):
    """The polling fallback (watchdog absent) has the same contract.

    B110: the drop repeats through the window (same shape and root cause as
    the watchdog test — a single drop landing late under load reads 0);
    polling diffs directory contents, so the repeated touch counts once.
    """
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()

    def _drop():
        """Test helper: _drop — deliver the PDF repeatedly mid-window."""
        for _ in range(5):
            time.sleep(0.25)
            touch_pdf(inbox_dir / "arrived.pdf")

    threading.Thread(target=_drop, daemon=True).start()
    seen = inbox._observe_polling(inbox_dir, 1.5, on_arrival=None)
    assert seen >= 1


# --- report shape ---------------------------------------------------------

def test_format_quarantine_report_shape():
    """The pinned report shape: header + one '<rel> — <detail>' line per entry."""
    text = format_quarantine_report([
        {"rel": "a.pdf", "reason": "OCR failed"},
        {"rel": "b.pdf", "note": "unchanged re-drop — stays quarantined"},
    ])
    assert text.splitlines() == [
        "Quarantined 2 file(s):",
        "  a.pdf — OCR failed",
        "  b.pdf — unchanged re-drop — stays quarantined",
    ]
    assert format_quarantine_report([]) == ""


# --- CLI integration ------------------------------------------------------


def test_cli_inbox_quarantines_failures_and_skips_unchanged_redrop(
        monkeypatch, settings_file, tmp_path, capsys):
    """--inbox end to end: a failure quarantines out; an unchanged re-drop skips."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    touch_pdf(inbox_dir / "broken.pdf")

    def fake_fail(pdf, source, output, *a, **k):
        """Test helper: fake_fail — every conversion fails."""
        return {"status": "failed", "rel_path": "broken.pdf", "stem": "broken",
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "OCR exploded"}

    monkeypatch.setattr(pipeline, "process_pdf", fake_fail)
    rc = main(["--inbox", str(inbox_dir), "--settings", str(settings_file)])
    out = capsys.readouterr().out
    assert rc == 1  # the run failed (the PDF was quarantined, not converted)
    # The failed PDF moved out of the watched folder with a fingerprint record.
    assert not (inbox_dir / "broken.pdf").exists()
    assert (quarantine_dir(inbox_dir) / "broken.pdf").is_file()
    assert "Quarantined 1 file(s):" in out
    rec = load_record(quarantine_dir(inbox_dir))
    assert rec["broken.pdf"]["reason"] == "OCR exploded"

    # Re-drop the identical content (fresh mtime, same bytes) — unchanged,
    # so it must not convert again; the quarantined copy stands.
    original_bytes = (quarantine_dir(inbox_dir) / "broken.pdf").read_bytes()
    touch_pdf(inbox_dir / "broken.pdf").write_bytes(original_bytes)
    rc = main(["--inbox", str(inbox_dir), "--settings", str(settings_file)])
    out = capsys.readouterr().out
    assert rc == 0
    assert "unchanged re-drop" in out
    assert not (inbox_dir / "broken.pdf").exists()  # removed — quarantined copy stands


def test_cli_inbox_validation(monkeypatch, settings_file, tmp_path):
    """--inbox misuse fails fast: missing dir, conflicting source, wait without inbox."""
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    other = tmp_path / "other"
    other.mkdir()

    rc = main(["--inbox", str(tmp_path / "missing"), "--settings", str(settings_file)])
    assert rc == 2
    rc = main(["--inbox", str(inbox_dir), "--settings", str(settings_file), str(other)])
    assert rc == 2
    rc = main(["--inbox-wait", "5", "--settings", str(settings_file), str(inbox_dir)])
    assert rc == 2


def test_cli_inbox_json_summary_has_quarantined(monkeypatch, settings_file, tmp_path, capsys):
    """The --json summary carries the quarantine record (empty outside --inbox)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    inbox_dir = tmp_path / "inbox"
    inbox_dir.mkdir()
    touch_pdf(inbox_dir / "ok.pdf")

    def fake_ok(pdf, source, output, *a, **k):
        """Test helper: fake_ok — every conversion succeeds."""
        md = Path(output) / "ok" / "ok.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": "ok.pdf", "stem": "ok",
                "md_file": str(md), "epub_file": str(tmp_path / "ok.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_ok)
    rc = main(["--inbox", str(inbox_dir), "--json", "--settings", str(settings_file)])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["converted"] == 1
    assert data["summary"]["quarantined"] == []