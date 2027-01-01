"""Hermetic tests for mid-book checkpointing (roadmap 97).

A killed book (wall-time cap, manager kill, server wedge) used to lose all
of its in-book progress — Markdown is written at completion only. The OCR
dispatch is now chunked at CHECKPOINT_CHUNK_PAGES pages; each completed
chunk persists its per-page results under <mdc_dir>/.checkpoint/ (one JSON
fragment per page + a manifest). Pins:

- ``_save_checkpoint`` / ``_load_checkpoint`` round-trip + manifest shape,
- validation: a stale page count discards the checkpoint (the folder is
  removed — the stale state is dead), an undecidable count keeps it,
  corrupt fragments are dropped individually,
- chunked dispatch: a 60-page plan dispatches in 25+25+10 chunks, every
  page lands in the Markdown, and the checkpoint is consumed on completion,
- chunk-boundary progress (roadmap 100): each completed chunk of a chunked
  book emits one in-flight line through the installed hook; a resumed book
  reports its resumed position, not a zero-based count; a raising hook
  never kills the book,
- liveness events (roadmap 132): the chunk loop feeds the installed
  tracker — an anchor at dispatch, one response event per completed chunk
  (every book shape, single-dispatch included), the anchor's clear at
  completion/abandonment/zero-dispatch; a raising tracker never kills the
  book,
- resume: a seeded checkpoint dispatches only the remaining pages,
- a single-chunk-remainder resume persists its completed chunk (B101 —
  the save is not gated on multi-chunk runs; fresh single-dispatch runs
  still end with no folder, the completion consumption deletes it),
- abandonment mid-book keeps the checkpointed pages; the resume continues,
- a fully-checkpointed book needs no dispatch at all, and an unhealthy
  server does not defer it (B100 — the probe is gated on dispatch_chunks),
- small books (<= the chunk size) keep today's single-dispatch shape with
  no checkpoint folder.

Hermetic: the fast path is bypassed by injecting the page plan; the OCR
subprocess is faked by writing per-chunk results.json payloads (surya's
1..N renumbering mirrored); the conftest autouse stub keeps the server
healthy (roadmap 98).
"""

import json
from pathlib import Path

import pytest
from helpers import touch_pdf

import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.walltime_policy import WallTimeAbandoned


def _parse_range(spec: str) -> list[int]:
    """Expand surya's 0-indexed range string ("0-24,55") to 1-indexed pages."""
    pages: list[int] = []
    for token in spec.split(","):
        if "-" in token:
            a, b = token.split("-")
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(token))
    return [p + 1 for p in pages]


def _chunked_fake(out_dir, stem, fail=None):
    """Build a _run_ocr_subprocess stand-in writing per-chunk results.

    Each call reads the --page_range it was given and writes a results.json
    holding one text block per requested page (page numbers 1..N in
    processed order — surya's renumbering, which the worker remaps back).
    Returns (fake, calls); `calls` receives each cmd. `fail` = (ordinal,
    exception): the Nth call raises it instead of running (1-indexed) —
    the abandonment/resume tests fail a mid-book chunk.
    """
    calls: list = []

    def fake(cmd, env, pdf_name, timeout=3600, health_probe=None):
        """Test helper: fake."""
        calls.append(cmd)
        if fail is not None and len(calls) == fail[0]:
            raise fail[1]
        pages = (_parse_range(cmd[cmd.index("--page_range") + 1])
                 if "--page_range" in cmd else list(range(1, 61)))
        mdc = Path(out_dir) / stem
        mdc.mkdir(parents=True, exist_ok=True)
        results = {stem: [{"page": i + 1,
                           "blocks": [{"label": "text", "reading_order": 0,
                                       "confidence": 0.9,
                                       "html": f"page {p} text"}]}
                          for i, p in enumerate(pages)]}
        (mdc / "results.json").write_text(json.dumps(results), encoding="utf-8")
        return ("ok\n", 0)

    return fake, calls


def _plan_n(n):
    """Inject an all-OCR page plan for n pages (the fast path bypass)."""
    def plan(pdf_path, page_range, force_ocr):
        """Test helper: plan."""
        return ({p: "ocr" for p in range(1, n + 1)}, set())
    return plan


def _seed_checkpoint(out_dir, stem, pages, page_count):
    """Pre-seed a checkpoint folder with the given pages."""
    ck = out_dir / stem / surya_worker.CHECKPOINT_DIR_NAME
    ck.mkdir(parents=True, exist_ok=True)
    surya_worker._save_checkpoint(ck, pages, page_count)
    return ck


def _text_page(i, prefix="page"):
    """A one-block text page entry (the fake's shape)."""
    return {"page": i, "blocks": [{"label": "text", "reading_order": 0,
                                   "confidence": 0.9, "html": f"{prefix} {i}"}]}


class _RecordingTracker:
    """Test helper: a liveness tracker recording every event (roadmap 132).

    Shape-compatible with LivenessTracker (the seam is duck-typed); the
    events list receives ("start"|"chunk"|"done", book[, done, total]) in
    call order.
    """

    def __init__(self) -> None:
        """Start with an empty event list."""
        self.events: list = []

    def note_book_start(self, book: str) -> None:
        """Record the in-flight anchor event."""
        self.events.append(("start", book))

    def note_chunk(self, book: str, done: int, total: int) -> None:
        """Record one chunk-response event."""
        self.events.append(("chunk", book, done, total))

    def note_book_done(self, book: str) -> None:
        """Record the anchor-clear event."""
        self.events.append(("done", book))


# ── Unit: the checkpoint owner ───────────────────────────────────────────────


def test_checkpoint_roundtrip_and_manifest_shape(tmp_path):
    """Fragments persist per page; the manifest carries the validation key."""
    ck = tmp_path / "ck"
    pages = [_text_page(1), _text_page(2)]
    surya_worker._save_checkpoint(ck, pages, 100)
    assert surya_worker._load_checkpoint(ck, 100) == {1: pages[0], 2: pages[1]}
    manifest = json.loads((ck / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["page_count"] == 100
    assert manifest["completed"] == [1, 2]
    assert manifest["updated"]


def test_checkpoint_manifest_write_fsyncs(tmp_path, monkeypatch):
    """Roadmap 121: the manifest commit point opts into crash durability —
    the file fsync and the directory fsync each fire on the save."""
    import pdfs_to_epub.json_utils as json_utils
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    ck = tmp_path / "ck"
    surya_worker._save_checkpoint(ck, [_text_page(1)], 100)
    assert len(calls) == 2  # file fsync + directory fsync


def test_stale_page_count_discards_and_removes(tmp_path):
    """A manifest whose page count mismatches the source discards the
    checkpoint — and removes the folder (the stale state is dead)."""
    ck = tmp_path / "ck"
    surya_worker._save_checkpoint(ck, [_text_page(1)], 100)
    assert surya_worker._load_checkpoint(ck, 200) == {}
    assert not ck.exists()


def test_undecidable_page_count_keeps_checkpoint(tmp_path):
    """An unprobeable source (None) never discards — the probe may be
    transient (never-a-hard-gate)."""
    ck = tmp_path / "ck"
    surya_worker._save_checkpoint(ck, [_text_page(1)], 100)
    assert 1 in surya_worker._load_checkpoint(ck, None)


def test_corrupt_fragments_dropped_individually(tmp_path):
    """A missing, unreadable, or page-mismatched fragment re-OCRs only its
    own page; the rest of the checkpoint survives."""
    ck = tmp_path / "ck"
    surya_worker._save_checkpoint(ck, [_text_page(1), _text_page(2), _text_page(3)], 100)
    (ck / "page-000001.json").write_text("{not json", encoding="utf-8")   # unreadable
    (ck / "page-000002.json").unlink()                                     # missing
    (ck / "page-000003.json").write_text(json.dumps(_text_page(9)),
                                         encoding="utf-8")                 # mismatch
    assert surya_worker._load_checkpoint(ck, 100) == {}


def test_absent_checkpoint_is_empty(tmp_path):
    """No manifest — nothing to resume."""
    assert surya_worker._load_checkpoint(tmp_path / "nope", 100) == {}


# ── Integration: chunked dispatch + resume ───────────────────────────────────


def test_chunked_dispatch_writes_checkpoints_and_consumes_them(
        tmp_path, monkeypatch):
    """A 60-page plan dispatches in 25+25+10 chunks; every page lands in
    the Markdown; the checkpoint is consumed when the book completes."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3
    assert all("--page_range" in c for c in calls)
    text = md.read_text(encoding="utf-8")
    for p in (1, 25, 26, 50, 51, 60):  # chunk boundaries carry through
        assert f"page {p} text" in text
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_chunk_boundary_progress_hook(tmp_path, monkeypatch):
    """Roadmap 100: each completed chunk of a chunked book emits one
    in-flight progress line through the installed hook —
    "[HEARTBEAT] in flight: <book> — done/total pages OCR'd" — so a long
    book stays judgeable from the log alone. The done count is cumulative
    across the run's chunks (25 → 50 → 60 of 60)."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    lines: list[str] = []
    monkeypatch.setattr(surya_worker, "_progress_hook",
                        lambda line: lines.append(line))
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3
    assert lines == [
        "[HEARTBEAT] in flight: book.pdf — 25/60 pages OCR'd",
        "[HEARTBEAT] in flight: book.pdf — 50/60 pages OCR'd",
        "[HEARTBEAT] in flight: book.pdf — 60/60 pages OCR'd",
    ]


def test_chunk_progress_resume_counts_checkpointed_pages(tmp_path, monkeypatch):
    """Roadmap 100 on resume: the in-flight line counts the checkpointed
    pages from page 1 — after seeding 30 of 60, the first boundary line
    reports the resumed position (55/60), not a zero-based count."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 31)], 60)
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    lines: list[str] = []
    monkeypatch.setattr(surya_worker, "_progress_hook",
                        lambda line: lines.append(line))
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 2  # remaining = 30 pages -> 25 + 5
    assert lines == [
        "[HEARTBEAT] in flight: book.pdf — 55/60 pages OCR'd",
        "[HEARTBEAT] in flight: book.pdf — 60/60 pages OCR'd",
    ]


def test_chunk_progress_raising_hook_does_not_kill_book(tmp_path, monkeypatch):
    """Roadmap 100: the emission is best-effort — a raising progress hook
    never kills the book; the OCR completes and the Markdown lands."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)

    def raising_hook(line):
        """Test helper: a progress hook that always raises."""
        raise RuntimeError("boom")

    monkeypatch.setattr(surya_worker, "_progress_hook", raising_hook)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3
    assert "page 60 text" in md.read_text(encoding="utf-8")


def test_liveness_tracker_receives_book_events(tmp_path, monkeypatch):
    """Roadmap 132: the chunk loop feeds the installed tracker — one
    note_book_start at dispatch, one note_chunk per completed chunk with
    cumulative done counts (25 → 50 → 60 of 60), note_book_done when the
    attempt ends. Unlike the progress hook (multi-chunk only), the liveness
    events carry every completed chunk."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    tracker = _RecordingTracker()
    monkeypatch.setattr(surya_worker, "_liveness_tracker", tracker)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3
    assert tracker.events == [
        ("start", "book.pdf"),
        ("chunk", "book.pdf", 25, 60),
        ("chunk", "book.pdf", 50, 60),
        ("chunk", "book.pdf", 60, 60),
        ("done", "book.pdf"),
    ]


def test_liveness_covers_single_dispatch_books(tmp_path, monkeypatch):
    """Roadmap 132: a single-dispatch book (at or below the chunk size — no
    chunk boundary, no progress-hook line) still feeds the tracker: one
    anchor at dispatch, one response event at its completion, one clear.
    The hook-parsing prototype could not see this book shape at all — the
    worker-side seam covers it."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(20))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    lines: list[str] = []
    monkeypatch.setattr(surya_worker, "_progress_hook",
                        lambda line: lines.append(line))
    tracker = _RecordingTracker()
    monkeypatch.setattr(surya_worker, "_liveness_tracker", tracker)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 1  # one dispatch — the single-dispatch shape
    assert lines == []      # the hook stays silent (no chunk boundary)
    assert tracker.events == [
        ("start", "book.pdf"),
        ("chunk", "book.pdf", 20, 20),
        ("done", "book.pdf"),
    ]


def test_liveness_events_cover_abandonment(tmp_path, monkeypatch):
    """Roadmap 132: a mid-book wall-time abandonment still clears the
    anchor — the try/finally wraps every exit path, so the record stops
    reporting the abandoned book as in flight (the next attempt anchors
    fresh; its checkpointed pages are unaffected — roadmap 97 unchanged)."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book", fail=(3, WallTimeAbandoned("cap spent")))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    tracker = _RecordingTracker()
    monkeypatch.setattr(surya_worker, "_liveness_tracker", tracker)
    with pytest.raises(WallTimeAbandoned):
        surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert tracker.events == [
        ("start", "book.pdf"),
        ("chunk", "book.pdf", 25, 60),
        ("chunk", "book.pdf", 50, 60),
        ("done", "book.pdf"),
    ]


def test_liveness_fully_checkpointed_book_anchors_and_clears(tmp_path, monkeypatch):
    """Roadmap 132: a fully-checkpointed book (zero dispatches — B100) still
    anchors at dispatch and clears at completion: the record never reports
    it as in flight even though no chunk event ever fires."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 61)], 60)
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    tracker = _RecordingTracker()
    monkeypatch.setattr(surya_worker, "_liveness_tracker", tracker)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert calls == []  # nothing dispatched
    assert tracker.events == [("start", "book.pdf"), ("done", "book.pdf")]


def test_liveness_raising_tracker_does_not_kill_book(tmp_path, monkeypatch):
    """Roadmap 132: the events are best-effort — a raising tracker never
    kills the book; the OCR completes and the Markdown lands (the progress
    hook's contract, mirrored)."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)

    class RaisingTracker:
        """Test helper: a tracker that raises on every note."""

        def note_book_start(self, book: str) -> None:
            """Raise instead of recording."""
            raise RuntimeError("boom")

        def note_chunk(self, book: str, done: int, total: int) -> None:
            """Raise instead of recording."""
            raise RuntimeError("boom")

        def note_book_done(self, book: str) -> None:
            """Raise instead of recording."""
            raise RuntimeError("boom")

    monkeypatch.setattr(surya_worker, "_liveness_tracker", RaisingTracker())
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3
    assert "page 60 text" in md.read_text(encoding="utf-8")


def test_resume_dispatches_only_remaining_pages(tmp_path, monkeypatch):
    """A seeded checkpoint (pages 1-30) makes the resume dispatch only
    pages 31-60 (25 + 5); the finished Markdown carries seeded + fresh."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 31)], 60)

    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 2  # remaining = 30 pages -> 25 + 5
    text = md.read_text(encoding="utf-8")
    assert "seeded 1" in text and "seeded 30" in text   # checkpointed pages
    assert "page 31 text" in text and "page 60 text" in text  # fresh pages
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_abandonment_keeps_checkpoint_and_resume_continues(
        tmp_path, monkeypatch):
    """A wall-time abandonment mid-book keeps the checkpointed pages (the
    attempt's progress survives); the resume continues from the furthest
    completed page instead of restarting from page 1."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))

    # First attempt: the third chunk call abandons (the cap binds mid-book).
    fake1, _ = _chunked_fake(out, "book",
                             fail=(3, WallTimeAbandoned("cap spent")))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake1)
    with pytest.raises(WallTimeAbandoned):
        surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    # Two chunks checkpointed (50 pages); no Markdown written.
    ck = out / "book" / surya_worker.CHECKPOINT_DIR_NAME
    assert not (out / "book" / "book.md").exists()
    manifest = json.loads((ck / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] == list(range(1, 51))

    # Resume: the remaining 10 pages dispatch in one chunk; the book
    # completes and the checkpoint is consumed.
    fake2, calls2 = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake2)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls2) == 1
    text = md.read_text(encoding="utf-8")
    assert "page 1 text" in text and "page 60 text" in text
    assert not ck.exists()


def test_stale_checkpoint_discarded_on_resume(tmp_path, monkeypatch):
    """A checkpoint whose page count mismatches the source is discarded —
    the resume re-OCRs everything and rebuilds the checkpoint cleanly."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(1, "stale")], 999)  # wrong count

    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 3          # full dispatch — the checkpoint was ignored
    assert "stale" not in md.read_text(encoding="utf-8")
    # The book completed — any rebuilt checkpoint was consumed with it.
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_fully_checkpointed_book_needs_no_dispatch(tmp_path, monkeypatch):
    """Every planned page checkpointed — zero dispatches; the Markdown is
    assembled from the fragments and the checkpoint is consumed."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 61)], 60)

    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert calls == []  # nothing dispatched
    text = md.read_text(encoding="utf-8")
    assert "seeded 1" in text and "seeded 60" in text
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_fully_checkpointed_book_ignores_unhealthy_server(tmp_path, monkeypatch):
    """B100: a fully-checkpointed book needs zero OCR dispatches, so a dead
    server must not defer it — the health probe is gated on dispatch_chunks
    being non-empty (the wall-time cap already does not gate the
    zero-dispatch case; both caps bind attempts, not books that need
    none). The book completes from its fragments."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 61)], 60)
    monkeypatch.setattr(surya_worker, "server_health_check",
                        lambda: (False, "dead (test override)"))  # re-stub per the conftest contract

    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert calls == []  # nothing dispatched — the probe never gated the book
    text = md.read_text(encoding="utf-8")
    assert "seeded 1" in text and "seeded 60" in text
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_single_chunk_remainder_resume_checkpoints_its_chunk(tmp_path, monkeypatch):
    """B101: a resume whose remaining pages fit one chunk persists that
    completed chunk — the old `len(dispatch_chunks) > 1` gate skipped the
    save, so a kill between chunk completion and the Markdown write lost
    the chunk's work. Every completed chunk persists now; the completion
    consumption still deletes the folder, so a fresh single-dispatch run
    ends exactly as before."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_pdf_page_count", lambda p: 60)
    monkeypatch.setattr(surya_worker, "_plan_pages", _plan_n(60))
    _seed_checkpoint(out, "book", [_text_page(i, "seeded") for i in range(1, 51)], 60)

    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)
    saved: list = []
    real_save = surya_worker._save_checkpoint

    def spy(*a, **k):
        """Test helper: record every _save_checkpoint call, then run it."""
        saved.append(a)
        return real_save(*a, **k)

    monkeypatch.setattr(surya_worker, "_save_checkpoint", spy)
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 1          # remaining = 10 pages -> one chunk
    assert len(saved) == 1          # the completed chunk was persisted (B101)
    assert len(saved[0][1]) == 10   # the 10 remaining pages, per page
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()


def test_small_book_keeps_single_dispatch_shape(tmp_path, monkeypatch):
    """A book at or below the chunk size keeps today's single-dispatch
    shape — one call, no checkpoint folder."""
    out = tmp_path / "out"
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(
        surya_worker, "_plan_pages",
        lambda p, pr, fo: ({q: "ocr" for q in range(1, 21)}, set()))  # 20 pages
    fake, calls = _chunked_fake(out, "book")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", fake)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(calls) == 1
    assert not (md.parent / surya_worker.CHECKPOINT_DIR_NAME).exists()