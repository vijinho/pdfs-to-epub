"""Real tests for pdfs_to_epub.progress (crash-resume status tracking)."""

from helpers import build_epub

import pdfs_to_epub.json_utils as json_utils
from pdfs_to_epub.progress import (
    PROGRESS_FILE,
    VALID_STATUSES,
    load_failures,
    load_progress,
    page_count_for_path,
    save_progress,
    set_epub_done,
    set_status,
)


def test_load_progress_missing_returns_empty(tmp_path):
    """Tests load progress missing returns empty."""
    assert load_progress(tmp_path) == {}


def test_save_and_load_round_trip(tmp_path):
    """Tests save and load round trip."""
    save_progress(tmp_path, {"/abs/a.pdf": "done", "/abs/b.pdf": "failed"})
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done", "/abs/b.pdf": "failed"}


def test_load_progress_filters_invalid_statuses(tmp_path):
    """Tests load progress filters invalid statuses."""
    (tmp_path / PROGRESS_FILE).write_text(
        '{"pdfs": {"/a.pdf": "done", "/b.pdf": "bogus", "/c.pdf": "pending"}}')
    assert load_progress(tmp_path) == {"/a.pdf": "done", "/c.pdf": "pending"}


def test_load_progress_malformed_returns_empty(tmp_path):
    """Tests load progress malformed returns empty."""
    (tmp_path / PROGRESS_FILE).write_text("[not, a, dict]")
    assert load_progress(tmp_path) == {}


def test_set_status_records_and_overwrites(tmp_path):
    """Tests set status records and overwrites."""
    set_status(tmp_path, "/abs/a.pdf", "pending")
    set_status(tmp_path, "/abs/a.pdf", "done")
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done"}


def test_set_status_ignores_invalid_status(tmp_path):
    """Tests set status ignores invalid status."""
    set_status(tmp_path, "/abs/a.pdf", "done")
    set_status(tmp_path, "/abs/a.pdf", "garbage")  # must not raise or overwrite
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done"}


def test_done_mark_writers_fsync_the_commit_points(tmp_path, monkeypatch):
    """Roadmap 121: set_status (the done mark) and set_epub_done (the EPUB
    outcome) opt into crash durability — each fsyncs the file + the parent
    directory; the bulk save_progress family stays off (cheap rewrites)."""
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    set_status(tmp_path, "/abs/a.pdf", "done")
    assert len(calls) == 2  # file fsync + directory fsync
    calls.clear()
    set_epub_done(tmp_path, "/abs/a.pdf", True)
    assert len(calls) == 2
    calls.clear()
    save_progress(tmp_path, {"/abs/b.pdf": "done"})
    assert calls == []  # the bulk writer keeps the default (off)


def test_all_valid_statuses_accepted(tmp_path):
    """Tests all valid statuses accepted."""
    assert VALID_STATUSES == {"pending", "converted", "done", "failed",
                              "retries-exhausted", "abandoned", "deferred"}
    for i, status in enumerate(VALID_STATUSES):
        set_status(tmp_path, f"/p{i}.pdf", status)
    assert set(load_progress(tmp_path).values()) == VALID_STATUSES


def test_converted_status_round_trips(tmp_path):
    """Roadmap 124: the live mid-run status is a valid status — set_status
    records it, load_progress retains it, and the timestamp carries
    converted_at (the OCR-completion stamp) with NO finished_at (the attempt
    has not ended — the drain's 'done' still stamps that)."""
    from pdfs_to_epub.progress import load_timestamps
    set_status(tmp_path, "A/Book (1).pdf", "converted")
    assert load_progress(tmp_path) == {"A/Book (1).pdf": "converted"}
    ts = load_timestamps(tmp_path)
    assert "converted_at" in ts["A/Book (1).pdf"]
    assert "finished_at" not in ts["A/Book (1).pdf"]
    # The drain's done write keeps the converted_at record and adds the
    # terminal stamp (both timestamps coexist — the OCR-completion time is
    # never lost).
    set_status(tmp_path, "A/Book (1).pdf", "done")
    ts = load_timestamps(tmp_path)
    assert "converted_at" in ts["A/Book (1).pdf"]
    assert "finished_at" in ts["A/Book (1).pdf"]


def test_deferred_status_round_trips(tmp_path):
    """Roadmap 98: a deferred status (server-health deferral) is a valid
    status — set_status records it and load_progress retains it."""
    set_status(tmp_path, "/abs/a.pdf", "deferred")
    assert load_progress(tmp_path) == {"/abs/a.pdf": "deferred"}


def test_failed_status_records_reason(tmp_path):
    """Tests failed status records reason."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "OCR boom")
    assert load_failures(tmp_path) == {"/abs/a.pdf": "OCR boom"}


def test_done_status_clears_reason(tmp_path):
    """Tests done status clears reason."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "boom")
    set_status(tmp_path, "/abs/a.pdf", "done")
    assert load_failures(tmp_path) == {}


def test_save_progress_preserves_failures(tmp_path):
    """Tests save progress preserves failures."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "boom")
    save_progress(tmp_path, {"/abs/a.pdf": "done"})  # must not wipe reasons
    assert load_failures(tmp_path) == {"/abs/a.pdf": "boom"}


def test_load_failures_missing_and_malformed_return_empty(tmp_path):
    """Tests load failures missing and malformed return empty."""
    assert load_failures(tmp_path) == {}
    (tmp_path / PROGRESS_FILE).write_text('{"pdfs": {}, "failures": [not, a, dict]}')
    assert load_failures(tmp_path) == {}


def test_set_status_failed_without_reason_records_nothing(tmp_path):
    """Tests set status failed without reason records nothing."""
    set_status(tmp_path, "/abs/a.pdf", "failed")
    assert load_failures(tmp_path) == {}


def test_set_status_stamps_timestamps(tmp_path):
    """pending stamps created_at; done stamps finished_at; re-pending clears finished_at."""
    from pdfs_to_epub.progress import load_timestamps, set_status
    set_status(tmp_path, "k", "pending")
    ts = load_timestamps(tmp_path)
    assert "created_at" in ts["k"] and "finished_at" not in ts["k"]
    set_status(tmp_path, "k", "done")
    ts = load_timestamps(tmp_path)
    assert "finished_at" in ts["k"]
    set_status(tmp_path, "k", "pending")
    ts = load_timestamps(tmp_path)
    assert ts["k"].get("finished_at") is None


def test_stale_done_keys_flags_missing_timestamp(tmp_path):
    """done-marked key without finished_at is stale (treated untracked)."""
    # Simulate a pre-v2 progress file: pdfs but no timestamps.
    import json

    from pdfs_to_epub.progress import stale_done_keys
    (tmp_path / ".progress.json").write_text(json.dumps({"pdfs": {"k1": "done"}, "failures": {}}))
    assert stale_done_keys(tmp_path, {"k1": "done"}) == {"k1"}


def test_stale_done_keys_clean_when_finished_at_present(tmp_path):
    """done-marked with finished_at is not stale."""
    from pdfs_to_epub.progress import set_status, stale_done_keys
    set_status(tmp_path, "k", "pending")
    set_status(tmp_path, "k", "done")
    assert stale_done_keys(tmp_path, {"k": "done"}) == set()


def test_rel_key_under_and_outside_source(tmp_path):
    """rel_key (roadmap 64): source-relative under the source root; the
    absolute path otherwise — a degenerate root degrades the key, never raises."""
    from pdfs_to_epub.progress import rel_key
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "Author" / "book.pdf"
    pdf.parent.mkdir()
    assert rel_key(pdf, src) == "Author/book.pdf"
    outside = tmp_path / "other" / "x.pdf"
    assert rel_key(outside, src) == str(outside)  # not under the root — absolute


def test_map_get_relative_first_absolute_fallback(tmp_path):
    """map_get (roadmap 64): the relative key wins; a legacy absolute key
    still matches on the host that wrote it; a miss reads None."""
    from pdfs_to_epub.progress import map_get
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    mapping = {"book.pdf": "done", str(pdf): "failed"}
    assert map_get(mapping, pdf, src) == "done"          # relative form wins
    assert map_get(mapping, src / "abs.pdf", src) is None  # miss
    assert map_get({str(pdf): "failed"}, pdf, src) == "failed"  # legacy fallback


def test_init_resume_cross_host_resume(tmp_path):
    """Roadmap 64's point: a progress file written with relative keys on one
    host resumes on another — a different source root still matches the done
    mark, and the resume skips the file."""

    from pdfs_to_epub.paths import epub_path_for, md_path_for
    from pdfs_to_epub.progress import init_resume, map_get, resolve_resume, set_status
    # Host B's source root — the file was written on host A under another root.
    src_b = tmp_path / "host-b-library"
    (src_b / "Author").mkdir(parents=True)
    pdf_b = src_b / "Author" / "book.pdf"
    pdf_b.write_bytes(b"x")
    epub_b = epub_path_for(pdf_b, src_b, tmp_path / "out", False, True)
    epub_b.parent.mkdir(parents=True, exist_ok=True)
    build_epub(epub_b)  # real zip — the roadmap-123 integrity check passes
    out = tmp_path / "out"
    out.mkdir()
    md_b = md_path_for(out, src_b, pdf_b, True)
    md_b.parent.mkdir(parents=True, exist_ok=True)
    md_b.write_text("# t")
    # Host A wrote the done mark under the source-relative key.
    set_status(out, "Author/book.pdf", "done")

    res = init_resume(out, src_b)
    assert res["progress"] == {"Author/book.pdf": "done"}  # rel key survives
    status = map_get(res["progress"], pdf_b, src_b)
    assert status == "done"  # the different root still matches
    resume = resolve_resume(out, src_b, pdf_b, status=status, epub_done=True)
    assert resume["done_skip"] is True  # deliverables present → true skip


def test_normalize_keeps_outside_keys_and_prefers_relative(tmp_path):
    """Normalization (roadmap 64): absolute keys outside the source root are
    untouched (no safe rewrite); when both forms name the same file the
    relative form wins over the legacy absolute duplicate."""
    import json

    from pdfs_to_epub.progress import init_resume
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (out / ".progress.json").write_text(json.dumps({
        "pdfs": {"/elsewhere/book.pdf": "done",     # outside the root — untouched
                 str(src / "book.pdf"): "failed",   # legacy absolute under the root
                 "book.pdf": "done"},               # new relative form — wins
        "failures": {}, "timestamps": {}, "epub_done": {}}))
    init_resume(out, src)
    data = json.loads((out / ".progress.json").read_text())
    assert data["pdfs"].get("/elsewhere/book.pdf") == "done"   # outside — kept
    assert str(src / "book.pdf") not in data["pdfs"]           # normalized away
    assert data["pdfs"].get("book.pdf") == "done"              # relative wins


def test_page_counts_round_trip_and_writer_preservation(tmp_path):
    """Roadmap 70: the page_counts section persists and survives the other
    writers — save_progress/set_status/set_epub_done round-trip through
    _read_all, which carries the section. Roadmap 127: the dict shape
    ({"pages", "size", "mtime"}) round-trips alongside the legacy int."""
    from pdfs_to_epub.progress import (
        load_page_counts,
        save_page_counts,
        set_epub_done,
        set_status,
    )
    save_page_counts(tmp_path, {"a.pdf": 120})
    assert load_page_counts(tmp_path) == {"a.pdf": 120}
    save_page_counts(tmp_path, {"b.pdf": {"pages": 88, "size": 1024, "mtime": 1700000000000000000}})
    assert load_page_counts(tmp_path)["b.pdf"] == {"pages": 88, "size": 1024,
                                                  "mtime": 1700000000000000000}
    set_status(tmp_path, "a.pdf", "pending")      # other writers must keep it
    set_epub_done(tmp_path, "a.pdf", True)
    assert load_page_counts(tmp_path) == {"a.pdf": 120,
                                          "b.pdf": {"pages": 88, "size": 1024,
                                                    "mtime": 1700000000000000000}}


def test_page_counts_filters_malformed_entries(tmp_path):
    """Roadmap 70 + 127: _read_all keeps a legacy int or a complete
    {"pages", "size", "mtime"} int dict — bools, strings, and incomplete
    dicts are dropped, never trusted."""
    from pdfs_to_epub.progress import load_page_counts
    (tmp_path / ".progress.json").write_text(
        '{"pdfs": {}, "page_counts": {'
        '"ok.pdf": 5, '
        '"full.pdf": {"pages": 9, "size": 10, "mtime": 20}, '
        '"yes.pdf": true, '
        '"x.pdf": "5", '
        '"partial.pdf": {"pages": 9}, '
        '"badmtime.pdf": {"pages": 9, "size": 10, "mtime": "20"}}}')
    assert load_page_counts(tmp_path) == {
        "ok.pdf": 5,
        "full.pdf": {"pages": 9, "size": 10, "mtime": 20},
    }


def test_page_counts_for_cache_first_and_probe_miss(monkeypatch, tmp_path):
    """Roadmap 70 + 127: a dict entry whose size + mtime still match is
    used without probing; legacy int entries, stale entries, and misses
    re-probe once and upgrade to the invalidation shape; a failed probe
    returns None and is NOT cached."""
    from pathlib import Path

    from pdfs_to_epub import pdfinfo
    from pdfs_to_epub.progress import load_page_counts, page_counts_for, save_page_counts
    src = tmp_path / "src"
    src.mkdir()
    a, b = src / "a.pdf", src / "b.pdf"
    a.touch()
    b.touch()
    st_a = a.stat()
    out = tmp_path / "out"
    save_page_counts(out, {
        "a.pdf": {"pages": 42, "size": st_a.st_size, "mtime": st_a.st_mtime_ns},  # verified hit
        "b.pdf": 42,  # legacy int — no metadata, unverified (re-probes once)
    })
    probed: list = []

    def fake_probe(p):
        """Record the probe and return a fixed count."""
        probed.append(Path(p).name)
        return 7

    monkeypatch.setattr(pdfinfo, "pdf_page_count", fake_probe)
    counts = page_counts_for(out, src, [a, b])
    assert counts == {a: 42, b: 7}               # a from the verified cache, b re-probed
    assert probed == ["b.pdf"]                   # only the unverified entry re-probes
    cached = load_page_counts(out)
    assert cached["a.pdf"]["pages"] == 42        # the verified entry survives untouched
    st_b = b.stat()
    assert cached["b.pdf"] == {"pages": 7, "size": st_b.st_size, "mtime": st_b.st_mtime_ns}

    # A stale entry (the file changed since measurement) re-probes and upgrades.
    a.write_bytes(b"changed")                    # size changes -> invalidated
    counts = page_counts_for(out, src, [a])
    assert counts == {a: 7}
    st_a2 = a.stat()
    assert load_page_counts(out)["a.pdf"] == {"pages": 7, "size": st_a2.st_size,
                                              "mtime": st_a2.st_mtime_ns}

    # a failed probe returns None and is not cached — retried next run
    monkeypatch.setattr(pdfinfo, "pdf_page_count", lambda p: None)
    c = src / "c.pdf"
    c.touch()
    counts = page_counts_for(out, src, [c])
    assert counts == {c: None}
    assert set(load_page_counts(out)) == {"a.pdf", "b.pdf"}   # c not cached


def test_page_counts_for_corrupt_file_tolerated(monkeypatch, tmp_path):
    """Roadmap 70: a corrupt .progress.json yields no cache — every file is
    probed; the cache write rebuilds a valid file."""
    from pdfs_to_epub import pdfinfo
    from pdfs_to_epub.progress import load_page_counts, load_progress, page_counts_for
    src = tmp_path / "src"
    src.mkdir()
    a = src / "a.pdf"
    a.touch()
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / ".progress.json").write_text("{not json")
    monkeypatch.setattr(pdfinfo, "pdf_page_count", lambda p: 99)
    counts = page_counts_for(tmp_path / "out", src, [a])
    assert counts == {a: 99}                      # probed despite the corrupt file
    assert load_page_counts(tmp_path / "out")["a.pdf"]["pages"] == 99  # cache rebuilt
    assert load_progress(tmp_path / "out") == {}  # pdfs section rebuilt empty


def test_page_count_for_path_single_owner(tmp_path):
    """Roadmap 144: page_count_for_path is the one lookup owner the GUI
    annotation consumes — absolute keys (legacy int + roadmap-127 dict),
    the relative name key (the PDF's parent as source root), the posix-
    suffix fallback for deeper source-relative keys, and the rel-first
    convention when both forms are present. Malformed entries and a missing
    cache read as None — never raises (the display contract)."""
    out = tmp_path / "output"
    out.mkdir()
    pdf = tmp_path / "book.pdf"
    pdf2 = tmp_path / "book2.pdf"
    pdf3 = tmp_path / "book3.pdf"
    pdf4 = tmp_path / "deep" / "sub" / "book4.pdf"
    pdf4.parent.mkdir(parents=True)
    json_utils.save_json(out / ".progress.json", {"page_counts": {
        str(pdf): 42,                                     # legacy int — absolute key
        str(pdf2): {"pages": 7, "size": 1, "mtime": 2},   # roadmap 127 dict
        "book3.pdf": 9,                                   # relative name key
        "deep/sub/book4.pdf": 11,                         # deeper relative — suffix hit
    }})
    assert page_count_for_path(out, pdf) == 42
    assert page_count_for_path(out, pdf2) == 7
    assert page_count_for_path(out, pdf3) == 9
    assert page_count_for_path(out, pdf4) == 11
    # Rel-first when both forms are present (the map_get convention).
    json_utils.save_json(out / ".progress.json",
                         {"page_counts": {"book.pdf": 5, str(pdf): 6}})
    assert page_count_for_path(out, pdf) == 5
    # Malformed entry (no pages) and missing cache — None, never raises.
    json_utils.save_json(out / ".progress.json",
                         {"page_counts": {"book5.pdf": {"size": 1}}})
    assert page_count_for_path(out, tmp_path / "book5.pdf") is None
    assert page_count_for_path(tmp_path / "missing", pdf) is None


def test_record_retry_failure_exhausts_at_cap(tmp_path):
    """Roadmap 88: record_retry_failure is the single failure-event writer —
    the counter increments per event, the reason is stored, and the status
    is "failed" until the counter exceeds the cap, then "retries-exhausted"."""
    from pdfs_to_epub.progress import load_timestamps, record_retry_failure
    statuses = [record_retry_failure(tmp_path, "a.pdf", "boom", 2) for _ in range(3)]
    assert statuses == ["failed", "failed", "retries-exhausted"]
    assert load_progress(tmp_path)["a.pdf"] == "retries-exhausted"
    assert load_failures(tmp_path)["a.pdf"] == "boom"
    assert load_timestamps(tmp_path)["a.pdf"]["finished_at"]


def test_record_retry_failure_sections_survive_other_writers(tmp_path):
    """Roadmap 88 + roadmap 70 convention: the retry_attempts section is
    listed in _read_all, so every other writer preserves it."""
    from pdfs_to_epub.progress import (
        load_retry_attempts,
        record_retry_failure,
        save_page_counts,
        set_epub_done,
    )
    record_retry_failure(tmp_path, "a.pdf", "boom", 5)
    save_page_counts(tmp_path, {"a.pdf": 100})
    set_epub_done(tmp_path, "a.pdf", False)
    save_progress(tmp_path, {"a.pdf": "failed"})
    set_status(tmp_path, "a.pdf", "failed", "boom")
    assert load_retry_attempts(tmp_path) == {"a.pdf": 1}


def test_normalize_legacy_keys_rewrites_retry_attempts(tmp_path):
    """Roadmap 64 + 88: absolute keys under the source root are rewritten
    to the portable relative form in the retry_attempts section too."""
    from pathlib import Path

    from pdfs_to_epub.progress import _normalize_legacy_keys
    data = {"pdfs": {}, "failures": {}, "timestamps": {}, "epub_done": {},
            "page_counts": {}, "retry_attempts": {"/abs/a.pdf": 2}}
    assert _normalize_legacy_keys(data, Path("/abs")) is True
    assert data["retry_attempts"] == {"a.pdf": 2}


def test_resume_existence_demotes_truncated_deliverables(tmp_path):
    """Roadmap 123 + 124: for the done-candidate statuses ("converted",
    "done" and None) a non-empty-but-truncated deliverable reads as missing —
    the truncated Markdown demotes md_exists (the book re-converts) and the
    truncated EPUB demotes epub_ok (the EPUB rebuilds). Other statuses keep
    the existence-only flags: 123 covers done-skips, not every status."""
    from pdfs_to_epub.progress import resume_existence

    md = tmp_path / "a.md"
    md.write_text("# café\n", encoding="utf-8")
    raw = md.read_bytes()
    md_trunc = tmp_path / "b.md"
    md_trunc.write_bytes(raw[: raw.index(b"\xc3\xa9") + 1])  # mid-multibyte cut

    epub_trunc = tmp_path / "c.epub"
    build_epub(epub_trunc)
    data = epub_trunc.read_bytes()
    epub_trunc.write_bytes(data[: len(data) // 2])           # zip tail cut

    md_ok = tmp_path / "d.md"
    md_ok.write_text("# ok\n")
    epub_ok_src = tmp_path / "e.epub"
    build_epub(epub_ok_src)

    # done status: both truncations demote to missing
    assert resume_existence(md_trunc, epub_trunc, "done") == (False, False)
    # None (untracked) is a done-candidate status too — same demotion
    assert resume_existence(md_trunc, epub_ok_src, None) == (False, True)
    # converted (roadmap 124 — the live mid-run signal) is a done-candidate
    # too: a truncated md under it demotes to missing (the book re-converts)
    assert resume_existence(md_trunc, epub_ok_src, "converted") == (False, True)
    # failed: existence-only — truncated files still read as present
    assert resume_existence(md_trunc, epub_trunc, "failed") == (True, True)
    # intact deliverables are untouched
    assert resume_existence(md_ok, epub_ok_src, "done") == (True, True)


def test_converted_status_rebuilds_not_skips(tmp_path):
    """Roadmap 124: 'converted' is a monitoring-only status — the resume-skip
    stays keyed off 'done' + deliverables (converted + both deliverables
    present does NOT done-skip), and a crash between the live write and the
    drain (converted + md present + EPUB missing) takes the rebuild branch
    (EPUB only, no re-OCR) instead of a full re-convert."""
    from pdfs_to_epub.progress import epub_rebuild_due, resolve_resume

    # Pure predicate: md + missing EPUB + converted -> rebuild due
    assert epub_rebuild_due(True, False, None, "converted") is True
    assert epub_rebuild_due(True, False, False, "converted") is True
    # Both deliverables present + converted -> not rebuild-due, and (via
    # resolve_resume's done gate) never done-skip — the skip stays keyed off
    # "done" only.
    assert epub_rebuild_due(True, True, True, "converted") is False

    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    out = tmp_path / "out"
    out.mkdir()
    from pdfs_to_epub.paths import epub_path_for, md_path_for
    md = md_path_for(out, src, pdf, True)
    epub = epub_path_for(pdf, src, out, False, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# converted book\n", encoding="utf-8")
    # Crash between the live write and the drain: converted + md, no EPUB.
    res = resolve_resume(out, src, pdf, status="converted", epub_done=None)
    assert res["done_skip"] is False   # the skip stays keyed off "done"
    assert res["rebuild"] is True      # EPUB-only rebuild, no re-OCR
    # Both deliverables present + converted: no skip, no rebuild — the caller
    # falls through to process_pdf, whose already_converted path rebuilds.
    build_epub(epub)
    res = resolve_resume(out, src, pdf, status="converted", epub_done=True)
    assert res["done_skip"] is False
    assert res["rebuild"] is False


def test_resolve_resume_demotes_truncated_epub_to_rebuild(tmp_path):
    """Roadmap 123: done + intact Markdown + truncated EPUB → done_skip False
    and rebuild True — the EPUB rebuilds from the Markdown instead of the
    truncated file silently skipping (the demotion flows through
    resolve_resume's shared predicate)."""
    from pdfs_to_epub.paths import epub_path_for, md_path_for
    from pdfs_to_epub.progress import resolve_resume

    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    out = tmp_path / "out"
    out.mkdir()
    md = md_path_for(out, src, pdf, True)
    md.parent.mkdir(parents=True)
    md.write_text("# done\n")
    epub = epub_path_for(pdf, src, out, False, True)   # default layout: beside the PDF
    build_epub(epub)
    data = epub.read_bytes()
    epub.write_bytes(data[: len(data) // 2])           # truncated — non-empty, not a zip

    r = resolve_resume(out, src, pdf, False, "done", True, True)
    assert r["md_exists"] is True
    assert r["epub_ok"] is False        # demoted — the zip tail is gone
    assert r["done_skip"] is False
    assert r["rebuild"] is True
