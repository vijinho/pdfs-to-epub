"""Unit tests for the refactor helpers (new public surface added in the big refactor).

Each test pins the behavior of a helper that was introduced by the refactor; no
behavior beyond the helpers is asserted.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

# ── check_bool ────────────────────────────────────────────────────────────────

def test_check_bool_passthrough_and_tokens():
    from pdfs_to_epub.validation import check_bool
    assert check_bool(True, False) is True
    assert check_bool("yes") is True
    assert check_bool("on") is True
    assert check_bool("1") is True
    assert check_bool("garbage", True) is False
    assert check_bool(42, True) is True  # non-string → default


# ── backend_unavailable_warning ───────────────────────────────────────────────

def test_backend_unavailable_warning_surya_never_warns():
    from pdfs_to_epub.ocr import backend_unavailable_warning
    assert backend_unavailable_warning("surya", is_available=False) is None


def test_backend_unavailable_warning_unhealthy_backend_warns():
    from pdfs_to_epub.ocr import backend_unavailable_warning

    class _B:
        def is_available(self):
            return False

    assert "not available" in backend_unavailable_warning("acme_ocr", backend=_B())


def test_backend_unavailable_warning_healthy_or_explicit_flag_silent():
    from pdfs_to_epub.ocr import backend_unavailable_warning

    class _B:
        def is_available(self):
            return True

    assert backend_unavailable_warning("acme_ocr", backend=_B()) is None
    assert backend_unavailable_warning("acme_ocr", is_available=True) is None
    assert "not available" in backend_unavailable_warning("acme_ocr", is_available=False)


# ── auto_parallel_for ─────────────────────────────────────────────────────────

def test_auto_parallel_for_surya_delegates_to_hardware(monkeypatch):
    import pdfs_to_epub.hardware as hw
    from pdfs_to_epub.ocr import auto_parallel_for
    calls: list[tuple[int, int, int]] = []

    def fake_auto_parallel(vram, cores, ram):
        """Record the call, then report a fixed worker count."""
        calls.append((vram, cores, ram))
        return 7

    monkeypatch.setattr(hw, "auto_parallel", fake_auto_parallel)
    monkeypatch.setattr(hw, "detect_vram_mb", lambda: 100)
    monkeypatch.setattr(hw, "detect_cpu_cores", lambda: 8)
    monkeypatch.setattr(hw, "detect_ram_mb", lambda: 1000)
    assert auto_parallel_for("surya") == 7
    # B55: the exact call is asserted — the arg-blind fake passed on wrong
    # hardware values; this pins what parallel_default hands to auto_parallel.
    assert calls == [(100, 8, 1000)]


# ── hardware_summary ──────────────────────────────────────────────────────────

def test_hardware_summary_no_gpu_fallback(monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_hardware",
                        lambda: {"cores": 8, "ram_mb": 1000, "vram_mb": 0, "gpu_name": "unknown"})
    assert hw.hardware_summary()["gpu_display"] == "no GPU"
    assert hw.hardware_summary()["gpu_name"] == "unknown"


def test_hardware_summary_keeps_real_gpu(monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_hardware",
                        lambda: {"cores": 8, "ram_mb": 1000, "vram_mb": 8, "gpu_name": "RTX 4090"})
    assert hw.hardware_summary()["gpu_display"] == "RTX 4090"


# ── launch_epub_job ───────────────────────────────────────────────────────────

def test_launch_epub_job_skips_existing_nonempty(tmp_path):
    from pdfs_to_epub import epub_jobs
    epub = tmp_path / "a.epub"
    epub.write_bytes(b"x")
    proc, status = epub_jobs.launch_epub_job(tmp_path / "a.md", epub)
    assert proc is None and status == "skipped"


def test_launch_epub_job_launches_when_missing(tmp_path, monkeypatch):
    from pdfs_to_epub import epub_jobs
    marker = object()
    monkeypatch.setattr(epub_jobs, "make_epub_job",
                        lambda md, epub, strict=False, cover=None: marker)
    proc, status = epub_jobs.launch_epub_job(tmp_path / "a.md", tmp_path / "a.epub")
    assert proc is marker and status == "launched"


# ── acquire_run_lock ──────────────────────────────────────────────────────────

def test_acquire_run_lock_blocks_second_holder(tmp_path):
    from pdfs_to_epub.run_lock import acquire_run_lock
    lock = acquire_run_lock(tmp_path)
    assert lock is not None and lock.held
    assert acquire_run_lock(tmp_path) is None  # held by `lock` — fails fast
    lock.release()
    lock2 = acquire_run_lock(tmp_path)
    assert lock2 is not None
    lock2.release()


def test_run_lock_identity_written_and_removed(tmp_path):
    """Roadmap 131: acquiring writes the run identity (pid + started_at) into
    the lock file; release REMOVES the file (clean exit) — and a re-acquire
    writes a fresh record."""
    import os

    from pdfs_to_epub.run_lock import RUN_LOCK_FILE, acquire_run_lock, read_run_identity
    lock = acquire_run_lock(tmp_path)
    assert lock is not None
    lock_file = tmp_path / RUN_LOCK_FILE
    assert lock_file.exists()
    identity = read_run_identity(tmp_path)
    assert identity is not None
    assert identity["pid"] == os.getpid()
    assert identity["started_at"]                    # UTC ISO string, non-empty
    lock.release()
    assert not lock_file.exists()                    # removed on clean exit
    assert read_run_identity(tmp_path) is None
    lock2 = acquire_run_lock(tmp_path)
    assert lock2 is not None
    identity2 = read_run_identity(tmp_path)
    assert identity2 is not None and identity2["pid"] == os.getpid()
    lock2.release()


def test_read_run_identity_absent_empty_and_malformed(tmp_path):
    """Roadmap 131: read_run_identity is best-effort — absent, empty,
    malformed, or pid-less records all read as None (a watchdog treats them
    as 'no identifiable run')."""
    from pdfs_to_epub.run_lock import RUN_LOCK_FILE, read_run_identity
    assert read_run_identity(tmp_path) is None       # no file at all
    lock_file = tmp_path / RUN_LOCK_FILE
    lock_file.write_text("")
    assert read_run_identity(tmp_path) is None       # empty (old/legacy lock)
    lock_file.write_text("not json")
    assert read_run_identity(tmp_path) is None       # malformed
    lock_file.write_text('{"started_at": "2027-01-01T00:00:00Z"}')
    assert read_run_identity(tmp_path) is None       # no pid — not a run record
    lock_file.write_text('{"pid": 4242, "started_at": "2027-01-01T00:00:00Z"}')
    stale = read_run_identity(tmp_path)
    assert stale is not None and stale["pid"] == 4242  # a killed run's record


def test_release_is_idempotent_and_never_removes_a_fresh_holder(tmp_path):
    """Roadmap 131: a repeat release is a no-op (the held-guard), so it can
    never remove a file a newer run has since re-created between releases."""
    from pdfs_to_epub.run_lock import RUN_LOCK_FILE, acquire_run_lock
    lock = acquire_run_lock(tmp_path)
    lock.release()
    lock.release()                                   # second release — no-op
    lock3 = acquire_run_lock(tmp_path)               # a fresh run takes the folder
    lock.release()                                   # stale release — must not unlink
    assert (tmp_path / RUN_LOCK_FILE).exists()       # the fresh holder's file stands
    lock3.release()


# ── should_cleanup ────────────────────────────────────────────────────────────

def test_should_cleanup_predicate():
    from pdfs_to_epub.cleanup import should_cleanup
    assert should_cleanup(True, False, ["a.md"]) is False
    assert should_cleanup(False, True, ["a.md"]) is False   # dry run never deletes
    assert should_cleanup(False, False, []) is False        # nothing generated
    assert should_cleanup(False, False, ["a.md"]) is True


# ── load_resume_progress ──────────────────────────────────────────────────────

def test_load_resume_progress_corrupt_file_is_empty(tmp_path):
    from pdfs_to_epub.progress import PROGRESS_FILE, load_resume_progress
    (tmp_path / PROGRESS_FILE).write_text("not json")
    assert load_resume_progress(tmp_path) == ({}, [])


def test_load_resume_progress_splits_stale_from_clean(tmp_path):
    """Done-keys without finished_at are stale (dropped + reported); with one, kept."""
    from pdfs_to_epub.progress import PROGRESS_FILE, load_resume_progress
    # No finished_at → stale: dropped from the map and reported for logging.
    (tmp_path / PROGRESS_FILE).write_text(
        json.dumps({"pdfs": {"/a.pdf": "done", "/b.pdf": "pending"},
                    "timestamps": {"/a.pdf": {}, "/b.pdf": {}}}))
    progress, stale = load_resume_progress(tmp_path)
    assert progress == {"/b.pdf": "pending"}
    assert stale == ["/a.pdf"]
    # finished_at present → kept, nothing stale.
    (tmp_path / PROGRESS_FILE).write_text(
        json.dumps({"pdfs": {"/a.pdf": "done"},
                    "timestamps": {"/a.pdf": {"finished_at": "2026-01-01T00:00:00"}}}))
    progress, stale = load_resume_progress(tmp_path)
    assert progress == {"/a.pdf": "done"}
    assert stale == []


# ── rasterize_page ───────────────────────────────────────────────────────────

def test_rasterize_page_3_channel_bitmap_returned():
    from pdfs_to_epub.cover import rasterize_page

    class _Bmp:
        n_channels = 3

    class _Doc:
        def __init__(self, bmp):
            self.bmp = bmp

        def __getitem__(self, i):
            return self

        def render(self, scale):
            return self.bmp

    bmp = _Bmp()
    assert rasterize_page(_Doc(bmp), 0, 150) is bmp


def test_rasterize_page_wrong_channels_and_render_failure():
    from pdfs_to_epub.cover import rasterize_page

    class _Bmp:
        n_channels = 4

    class _Doc:
        def __init__(self):
            self.bitmap = _Bmp()

        def __getitem__(self, i):
            return self

        def render(self, scale):
            return self.bitmap

    assert rasterize_page(_Doc(), 0, 150) is None

    class _BadDoc:
        def __getitem__(self, i):
            raise RuntimeError("boom")

    assert rasterize_page(_BadDoc(), 0, 150) is None


# ── _render_block_image ───────────────────────────────────────────────────────

def _fake_bitmap(width=10, height=10):
    class _Bmp:
        def __init__(self):
            self.width, self.height, self.stride = width, height, width * 3
            self.buffer = b"\x00" * (width * 3 * height)

    return _Bmp()


def test_render_block_image_malformed_and_degenerate_bbox():
    from pdfs_to_epub.surya_worker import _render_block_image
    bmp = _fake_bitmap()
    images, out = {}, Path("/tmp/img.png")
    assert _render_block_image(bmp, None, 1.0, 1, 0, out.parent, images, "x") is None
    assert _render_block_image(bmp, (5, 5, 5, 5), 1.0, 1, 0, out.parent, images, "x") is None


def test_render_block_image_writes_png(tmp_path):
    from pdfs_to_epub.surya_worker import _render_block_image
    bmp = _fake_bitmap()
    images = {}
    rel = _render_block_image(bmp, (1, 1, 8, 8), 1.0, 2, 0, tmp_path, images, "Picture")
    assert rel == "images/p2_0.png"
    # The helper only returns the relative path — storing under images[(pno, idx)]
    # is the caller's job, so the dict must stay untouched here.
    assert images == {}
    assert (tmp_path / "p2_0.png").exists()


def test_render_block_image_dedups_filename(tmp_path):
    from pdfs_to_epub.surya_worker import _render_block_image
    bmp = _fake_bitmap()
    images = {(2, 0): "images/p2_0.png"}
    rel = _render_block_image(bmp, (1, 1, 8, 8), 1.0, 2, 0, tmp_path, images, "Picture")
    assert rel == "images/p2_0_1.png"


# ── _classify_output / _append_output ─────────────────────────────────────────

def test_classify_output():
    from pdfs_to_epub.epub import _classify_output
    assert _classify_output("pandoc not found") == "deterministic"
    assert _classify_output("usage: pandoc ...") == "deterministic"
    assert _classify_output("disk full, retry") == "transient"


def test_append_output_dedups_and_skips_blanks():
    from pdfs_to_epub.epub import _append_output
    msgs, seen = [], set()
    _append_output(msgs, seen, "\nline one\n\nline two\nline one\n")
    assert msgs == ["line one", "line two"]


# ── parse_pdf_arg ─────────────────────────────────────────────────────────────

def test_parse_pdf_arg_returns_expanded_path(tmp_path, monkeypatch):
    """Success: returns the expanduser'd path of a regular file."""
    from pdfs_to_epub.metadata import parse_pdf_arg
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"x")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert parse_pdf_arg(["prog", "~/book.pdf"], "Usage: prog <pdf>") == pdf


def test_parse_pdf_arg_missing_arg_exits_2_with_usage(capsys):
    """Missing argument: prints the caller's usage line and exits 2."""
    from pdfs_to_epub.metadata import parse_pdf_arg
    with pytest.raises(SystemExit) as exc:
        parse_pdf_arg(["prog"], "Usage: prog <pdf>")
    assert exc.value.code == 2
    assert "Usage: prog <pdf>" in capsys.readouterr().err


def test_parse_pdf_arg_not_a_file_exits_2(tmp_path, capsys):
    """A directory path: prints the error and exits 2."""
    from pdfs_to_epub.metadata import parse_pdf_arg
    with pytest.raises(SystemExit) as exc:
        parse_pdf_arg(["prog", str(tmp_path)], "Usage: prog <pdf>")
    assert exc.value.code == 2
    assert "is not a file" in capsys.readouterr().err


# ── flat_md_path ──────────────────────────────────────────────────────────────

def test_flat_md_path_shape(tmp_path):
    from pdfs_to_epub.paths import flat_md_path
    assert flat_md_path(tmp_path, "book") == tmp_path / "book" / "book.md"


def test_sibling_epub_beside_source(tmp_path):
    """The shared rule: the EPUB goes beside the source — same stem, .epub."""
    from pdfs_to_epub.paths import sibling_epub
    assert sibling_epub(tmp_path / "book.md") == tmp_path / "book.epub"
    assert sibling_epub(tmp_path / "sub" / "book.pdf") == tmp_path / "sub" / "book.epub"


# ── pdf_page_count ────────────────────────────────────────────────────────────

def test_pdf_page_count_real_and_unopenable(tmp_path):
    """Counts real pages; an unopenable document returns None, never raises."""
    from pdfs_to_epub.pdfinfo import pdf_page_count
    stub = tmp_path / "stub.pdf"
    stub.write_bytes(b"%PDF-1.4")  # placeholder — fails to open
    assert pdf_page_count(stub) is None
    pdfium = pytest.importorskip("pypdfium2")  # optional metadata extra
    doc = pdfium.PdfDocument.new()
    for _ in range(2):
        doc.new_page(612, 792)
    pdf = tmp_path / "a.pdf"
    doc.save(str(pdf))
    assert pdf_page_count(pdf) == 2


# ── inject_metadata_for ───────────────────────────────────────────────────────

def test_inject_metadata_for_wires_extract_and_inject(tmp_path, monkeypatch):
    import pdfs_to_epub.metadata as md
    pdf = tmp_path / "a.pdf"
    md_file = tmp_path / "a.md"
    md_file.write_text("# Heading\n")
    calls = []
    monkeypatch.setattr(md, "extract_pdf_meta", lambda p: {"title": "T"})
    monkeypatch.setattr(md, "inject_metadata",
                        lambda f, m, lang="en": calls.append((f, m, lang)))
    result = md.inject_metadata_for(pdf, md_file, lang="fr")
    assert result == {"title": "T"}
    assert calls == [(md_file, {"title": "T"}, "fr")]


# ── conda --json ──────────────────────────────────────────────────────────────

def test_conda_module_json_output():
    proc = subprocess.run(
        [sys.executable, "-m", "pdfs_to_epub.conda", "--json"],
        capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout)
    assert payload["env"] == "pdfs-to-epub"
    assert "available" in payload and "surya_ocr" in payload


# ── init_resume ───────────────────────────────────────────────────────────────

def _write_progress(out_dir: Path, data: dict) -> None:
    """Write a raw .progress.json for the init_resume tests."""
    (out_dir / ".progress.json").write_text(json.dumps(data))


def test_init_resume_corrupt_file_flagged_empty(tmp_path):
    """A corrupt .progress.json surfaces as corrupt=True with empty maps."""
    from pdfs_to_epub.progress import init_resume
    (tmp_path / ".progress.json").write_text("not json")
    res = init_resume(tmp_path, tmp_path / "src")
    assert res["corrupt"] is True
    assert res["progress"] == {} and res["stale"] == [] and res["epub_done"] == {}


def test_init_resume_keeps_done_with_deliverables(tmp_path):
    """A done-mark whose md+epub exist stays in the progress map (not stale)."""
    from pdfs_to_epub.progress import init_resume
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"x")
    (src / "book.epub").write_bytes(b"x")           # default layout: EPUB beside the PDF
    md = tmp_path / "out" / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("# t")
    _write_progress(tmp_path / "out", {"pdfs": {str(pdf): "done"},
                                       "timestamps": {str(pdf): {"finished_at": "2026-01-01T00:00:00"}}})
    res = init_resume(tmp_path / "out", src)
    assert res["corrupt"] is False
    # Legacy abs keys are normalized to the portable source-relative form
    # (roadmap 64) — the done mark survives under its rel key.
    assert res["progress"] == {"book.pdf": "done"}
    assert res["stale"] == []


def test_init_resume_drops_done_without_deliverables(tmp_path):
    """A done-mark whose deliverables are gone is reported stale and dropped."""
    from pdfs_to_epub.progress import init_resume
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"x")
    out = tmp_path / "out"
    out.mkdir(parents=True)
    _write_progress(out, {"pdfs": {str(pdf): "done"},
                          "timestamps": {str(pdf): {"finished_at": "2026-01-01T00:00:00"}}})
    res = init_resume(out, src)
    assert res["progress"] == {}
    assert res["stale"] == ["book.pdf"]  # normalized rel key (roadmap 64)


def test_init_resume_prunes_failed_with_deliverables(tmp_path):
    """A failed entry whose md+epub now exist is pruned from the file."""
    from pdfs_to_epub.progress import init_resume, load_progress
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"x")
    (src / "book.epub").write_bytes(b"x")
    md = tmp_path / "out" / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("# t")
    _write_progress(tmp_path / "out", {"pdfs": {str(pdf): "failed"},
                                       "failures": {str(pdf): "OCR failed"}})
    res = init_resume(tmp_path / "out", src)
    assert str(pdf) not in res["progress"]
    assert load_progress(tmp_path / "out") == {}  # pruned from disk too


def test_init_resume_returns_epub_done_map(tmp_path):
    """The epub_done map is loaded and returned as part of the resume state."""
    from pdfs_to_epub.progress import init_resume
    _write_progress(tmp_path, {"pdfs": {}, "epub_done": {"/a.pdf": True}})
    res = init_resume(tmp_path, tmp_path / "src")
    assert res["epub_done"] == {"/a.pdf": True}
