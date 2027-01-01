"""End-to-end tests for the console script's main() — without invoking OCR.

process_pdf / _activate_conda / _make_epub_bg / hardware_json are monkeypatched
out; everything else (argparse, settings, JSON output, progress tracking,
keep_markdown deletion, window logic) runs for real.
"""

import json
import sys
from pathlib import Path

import pytest
from helpers import FakeProc, build_epub, fake_hw, no_conda, no_epubs, touch_pdf
from helpers import settings_file as mk_settings_file

import pdfs_to_epub.cli as cli
import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.cli import main


@pytest.fixture
def fake_pdf(tmp_path):
    """Test helper: fake_pdf."""
    src = tmp_path / "src"
    src.mkdir()

    def _mk(name):
        """Test helper: _mk."""
        return touch_pdf(src / name)

    return _mk


def fake_process_factory(md, tmp_path):
    """Test helper: fake_process_factory."""
    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": md.parent.name + ".pdf", "stem": md.parent.name,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}
    return fake_process


def test_dry_run_json_summary(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Tests dry run json summary."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    fake_pdf("b.pdf")
    rc = main(["--dry-run", "--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["total"] == 2
    assert data["converted"] == 0
    assert data["failed"] == 0
    assert len(data["per_pdf"]) == 2
    assert all(p["status"] == "pending" for p in data["per_pdf"])
    assert data["failures"] == []


def test_oversubscription_warning_in_main(monkeypatch, fake_pdf, tmp_path, capsys):
    """Roadmap 140 end-to-end: main() surfaces the soft oversubscription
    notice on stderr when jobs×parallel exceeds the hardware's stream budget
    (fake_hw: 8 GB VRAM / 4 cores → tier 4 → budget 8), and stays silent
    when the product fits — surfaced, never clamped (rc 0 and the run
    starts either way)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    src, out = tmp_path / "src", tmp_path / "out"
    # Over budget: jobs 8 × parallel 2 = 16 > 8 → the notice names both.
    sfile = mk_settings_file(tmp_path, "parallel: 2\njobs: 8\nkeep_markdown: true\n")
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "jobs×parallel = 16 concurrent OCR streams" in captured.err
    assert "exceeds the 8-stream budget" in captured.err
    assert "[RUN-START]" in captured.out  # the run proceeds regardless
    # At budget: jobs 4 × parallel 2 = 8 → silent (boundary inclusive).
    mk_settings_file(tmp_path, "parallel: 2\njobs: 4\nkeep_markdown: true\n")
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "jobs×parallel" not in captured.err


def test_allow_mount_output_cli_surface(monkeypatch, fake_pdf, tmp_path, capsys):
    """Roadmap 133 end-to-end: an explicitly named /mnt output is refused
    by default and accepted with the --allow-mount-output flag or the
    allow_mount_output settings key (the flag rides the same key; standard
    precedence). Dry-run touches nothing, so the /mnt path need not exist —
    hermetic on any host."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    # Hermetic seam: init_resume's lock mkdirs the output dir, and /mnt is
    # root-owned on most hosts — the opt-in path itself is what the test pins,
    # not the lock. A nullcontext lock keeps every read path real (a missing
    # output dir reads empty everywhere) while skipping the mkdir/write.
    import contextlib

    import pdfs_to_epub.progress as progress_mod
    monkeypatch.setattr(progress_mod, "_locked_progress",
                        lambda d: contextlib.nullcontext(None))
    fake_pdf("a.pdf")
    src = tmp_path / "src"
    # One minimal settings file for all three calls — the ambient default
    # settings file must not leak into the precedence assertions.
    sfile = mk_settings_file(tmp_path, "parallel: 1\ndpi: 96\nkeep_markdown: true\n")
    # No opt-in: refused (rc 1 — the output-refusal contract), run not started.
    rc = main(["--dry-run", "--settings", str(sfile), str(src), "/mnt/gui-test-out"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "refusing output directory inside system path" in captured.err
    assert "[RUN-START]" not in captured.out
    # With the flag: accepted (rc 0) and the run starts.
    rc = main(["--dry-run", "--allow-mount-output", "--settings", str(sfile),
               str(src), "/mnt/gui-test-out"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "[RUN-START]" in captured.out
    # The settings key carries the same opt-in — no flag needed.
    mk_settings_file(tmp_path, "parallel: 1\ndpi: 96\nkeep_markdown: true\n"
                    "allow_mount_output: true\n")
    rc = main(["--dry-run", "--settings", str(sfile), str(src), "/mnt/gui-test-out"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "[RUN-START]" in captured.out


def test_converted_path_writes_progress_and_json(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Tests converted path writes progress and json."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert rc == 0
    assert data["converted"] == 1
    assert data["skipped"] == 0
    assert data["per_pdf"][0]["status"] == "converted"
    # Roadmap 129: no discovery caps → no deferred-band report.
    assert not (out_dir / "deferred-band.txt").exists()
    # progress file records done
    from pdfs_to_epub.progress import load_progress
    recorded = load_progress(out_dir)
    assert list(recorded.values()) == ["done"]


def test_run_lock_identity_and_removal_on_clean_exit(monkeypatch, fake_pdf, settings_file,
                                                  tmp_path, capsys):
    """Roadmap 131: while the CLI holds the run lock the lock file carries the
    run identity (pid + started_at) — observed from INSIDE the run through the
    process_pdf seam — and main()'s finally releases it, so the clean exit
    REMOVES the file (a killed run would leave a stale record instead)."""
    import os
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    factory = fake_process_factory(md, tmp_path)

    from pdfs_to_epub.run_lock import RUN_LOCK_FILE, read_run_identity
    seen: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the lock identity mid-run, then convert via the factory."""
        seen.append(read_run_identity(out_dir))
        return factory(pdf, source, output, *a, **k)

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)

    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    assert rc == 0
    assert seen                                   # the run reached process_pdf
    identity = seen[0]
    assert identity is not None                   # held while the run is live
    assert identity["pid"] == os.getpid()
    assert identity["started_at"]                 # the record carries both fields
    assert not (out_dir / RUN_LOCK_FILE).exists()  # removed on clean exit


def test_files_from_restricts_conversion(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 54: --files-from converts only the listed PDFs — an unlisted
    one is left untouched (fleet-split / page-count-balanced subsets)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")
    fake_pdf("b.pdf")
    fake_pdf("c.pdf")
    out_dir = tmp_path / "out"
    # List a.pdf + b.pdf by absolute path; c.pdf is deliberately omitted.
    lst = tmp_path / "list.txt"
    lst.write_text(f"{tmp_path / 'src' / 'a.pdf'}\n{tmp_path / 'src' / 'b.pdf'}\n")

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF and write a per-PDF Markdown file (converted)."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir), "--files-from", str(lst)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2                   # only the listed pair
    assert sorted(processed) == ["a.pdf", "b.pdf"]  # c.pdf never processed
    assert not (out_dir / "c" / "c.md").exists()    # unlisted PDF untouched


def test_reconvert_reruns_queued_sources(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 85: --reconvert re-runs only the queued sources — a done-marked
    book with both deliverables re-OCRs (the done skip is bypassed), a
    repair-triage record keyed by its Markdown resolves through the layout
    inversion, and an unqueued PDF is left untouched."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")   # done-marked, both deliverables present
    fake_pdf("b.pdf")   # queued via a repair-triage md-keyed record
    fake_pdf("c.pdf")   # not queued — untouched
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    src_dir = tmp_path / "src"

    # a.pdf: done mark + Markdown + EPUB (the default layout keeps the EPUB
    # beside the source PDF) — the done-mark bypass case.
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, "a.pdf", "done")
    a_md = out_dir / "a" / "a.md"
    a_md.parent.mkdir(parents=True)
    a_md.write_text("# old\n")
    (src_dir / "a.epub").write_bytes(b"epub")

    # Queue: a standard record for a.pdf, a repair-triage record for b.pdf
    # keyed by its Markdown (the layout inversion resolves it), and an
    # undecidable record that is skipped.
    queue = out_dir / ".reprocess.jsonl"
    queue.write_text(json.dumps({"source": str(src_dir / "a.pdf"), "stem": "a",
                                 "reason": "book-quality"}) + "\n"
                     + json.dumps({"source": str(out_dir / "b" / "b.md"), "stem": "b",
                                   "reason": "repair-triage"}) + "\n"
                     + json.dumps({"source": str(tmp_path / "loose.md"),
                                   "reason": "repair-triage"}) + "\n")

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF + the force flag; overwrite its Markdown."""
        processed.append((Path(pdf).name, k.get("force", False)))
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# reconverted\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir), "--reconvert"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2                    # a.pdf + b.pdf
    assert sorted(name for name, _ in processed) == ["a.pdf", "b.pdf"]
    assert all(force for _, force in processed)      # force reached process_pdf
    assert a_md.read_text() == "# reconverted\n"     # overwritten in place
    assert not (out_dir / "c" / "c.md").exists()     # unqueued PDF untouched


def test_fresh_reconverts_every_book_regardless_of_done_marks(monkeypatch, fake_pdf,
                                                              settings_file, tmp_path,
                                                              capsys):
    """Roadmap 122: --fresh is a clean restart — every discovered book
    reconverts with force (done marks bypassed, deliverables overwrite in
    place) and the queue is not consulted (plain --reconvert restricts to
    queued sources; --fresh takes them all)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")   # done-marked with both deliverables — still re-runs
    fake_pdf("b.pdf")   # unmarked — converts as usual
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    src_dir = tmp_path / "src"

    # a.pdf: done mark + Markdown + EPUB beside the source (default layout) —
    # the done-mark bypass case.
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, "a.pdf", "done")
    a_md = out_dir / "a" / "a.md"
    a_md.parent.mkdir(parents=True)
    a_md.write_text("# old\n")
    (src_dir / "a.epub").write_bytes(b"epub")

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF + the force flag; overwrite its Markdown."""
        processed.append((Path(pdf).name, k.get("force", False)))
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# reconverted\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir), "--fresh"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2                    # a.pdf + b.pdf
    assert sorted(name for name, _ in processed) == ["a.pdf", "b.pdf"]
    assert all(force for _, force in processed)      # force reached process_pdf
    assert a_md.read_text() == "# reconverted\n"     # overwritten in place


def test_fresh_with_reconvert_exits_2(monkeypatch, fake_pdf, settings_file, tmp_path,
                                      capsys):
    """--fresh (every book) and --reconvert (queue only) contradict — exit 2."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    rc = main(["--fresh", "--reconvert", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    assert rc == 2
    assert "--fresh" in capsys.readouterr().err


def test_reconvert_reason_selects_recorded_evidence(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 95: --reconvert-reason reconverts only the books whose recorded
    evidence matches — an OCR failure and an EPUB failure (both recorded
    through the same retry-cap owner, distinguished by the reason) select
    separately, done books never match, and force still reaches process_pdf."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")   # failed — OCR reason
    fake_pdf("b.pdf")   # failed — epub reason
    fake_pdf("c.pdf")   # done — never matches a failure reason
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True)
    src_dir = tmp_path / "src"

    # Recorded evidence: the two failure stages wrote through the same
    # retry-cap owner — status "failed" + the stage's reason string.
    from pdfs_to_epub.progress import save_failures, set_status
    set_status(out_dir, "a.pdf", "failed")
    set_status(out_dir, "b.pdf", "failed")
    set_status(out_dir, "c.pdf", "done")
    save_failures(out_dir, {"a.pdf": "OCR failed", "b.pdf": "epub failed (exit 1)"})

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF + the force flag; overwrite its Markdown."""
        processed.append((Path(pdf).name, k.get("force", False)))
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# reconverted\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)

    # First pass: ocr-failed selects only a.pdf.
    rc = main(["--json", "--settings", str(settings_file),
               str(src_dir), str(out_dir), "--reconvert",
               "--reconvert-reason", "ocr-failed"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1
    assert [name for name, _ in processed] == ["a.pdf"]
    assert processed[0][1]                        # force reached process_pdf

    # Second pass: epub-failed selects only b.pdf — a.pdf is now done (the
    # first pass rewrote its status), so it matches nothing.
    processed.clear()
    rc = main(["--json", "--settings", str(settings_file),
               str(src_dir), str(out_dir), "--reconvert",
               "--reconvert-reason", "epub-failed"])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1
    assert [name for name, _ in processed] == ["b.pdf"]
    assert not (out_dir / "c" / "c.md").exists()  # done book untouched


def test_reconvert_reason_requires_reconvert(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 95: --reconvert-reason is a modifier on --reconvert — without
    it, a usage error (exit 2, like --rebuild/--backup)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    rc = main(["--reconvert-reason", "ocr-failed", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    assert rc == 2


def test_reconvert_reason_invalid_choice_is_usage_error(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 95: --reconvert-reason accepts only the canonical reasons —
    anything else is an argparse usage error (exit 2)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    with pytest.raises(SystemExit) as exc:
        main(["--reconvert", "--reconvert-reason", "jpeg-quality",
              "--settings", str(settings_file),
              str(tmp_path / "src"), str(tmp_path / "out")])
    assert exc.value.code == 2


def test_order_size_steers_dispatch(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 68: --order size processes the smallest PDF first — huge
    books land last (restart-friendly dispatch); serial default makes the
    order deterministic."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "big.pdf", data=b"%PDF-1.4" + b"x" * 300)
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4")
    out_dir = tmp_path / "out"

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the processing order and write a per-PDF Markdown file."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file), "--order", "size",
               str(src), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2
    assert processed == ["small.pdf", "big.pdf"]    # smallest dispatched first


def test_order_pages_steers_dispatch(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 70: --order pages processes the fewest-page PDF first. The byte
    sizes are deliberately inverted (the page-heavy PDF is the SMALLER file),
    so the pages ordering provably steers dispatch — not size."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "big.pdf", data=b"%PDF-1.4")                # 900 pages, fewest bytes
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4" + b"x" * 300)  # 3 pages, most bytes
    out_dir = tmp_path / "out"

    pages = {"big.pdf": 900, "small.pdf": 3}

    def fake_probe(p):
        """Return the injected page count per file name."""
        return pages[Path(p).name]

    from pdfs_to_epub import pdfinfo
    monkeypatch.setattr(pdfinfo, "pdf_page_count", fake_probe)

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the processing order and write a per-PDF Markdown file."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file), "--order", "pages",
               str(src), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2
    assert processed == ["small.pdf", "big.pdf"]   # fewest pages dispatched first
    # The measured counts are cached for resume — a rerun never re-probes.
    # Roadmap 127: entries carry the invalidation metadata ({pages, size, mtime}).
    from pdfs_to_epub.progress import load_page_counts
    assert {k: v["pages"] for k, v in load_page_counts(out_dir).items()} == {
        "big.pdf": 900, "small.pdf": 3}


def test_page_count_band_filters_conversion(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 90: --min-pages/--max-pages convert only PDFs within the
    inclusive band — out-of-band PDFs are left untouched."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4")   # 100 pages — below the band
    touch_pdf(src / "mid.pdf", data=b"%PDF-1.4")     # 400 pages — inside
    touch_pdf(src / "large.pdf", data=b"%PDF-1.4")   # 900 pages — above
    out_dir = tmp_path / "out"

    pages = {"small.pdf": 100, "mid.pdf": 400, "large.pdf": 900}

    def fake_probe(p):
        """Return the injected page count per file name."""
        return pages[Path(p).name]

    from pdfs_to_epub import pdfinfo
    monkeypatch.setattr(pdfinfo, "pdf_page_count", fake_probe)

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF and write a per-PDF Markdown file (converted)."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               "--min-pages", "200", "--max-pages", "500",
               str(src), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1                    # only the in-band PDF
    assert processed == ["mid.pdf"]
    assert not (out_dir / "small" / "small.md").exists()   # out-of-band untouched
    assert not (out_dir / "large" / "large.md").exists()
    # The measured counts are cached for resume — the item-70 owner persists them.
    # Roadmap 127: entries carry the invalidation metadata ({pages, size, mtime}).
    from pdfs_to_epub.progress import load_page_counts
    assert {k: v["pages"] for k, v in load_page_counts(out_dir).items()} == {
        "small.pdf": 100, "mid.pdf": 400, "large.pdf": 900}
    # Roadmap 129: the deferred-band report lists both out-of-band books with
    # their measured page counts and the cap that skipped them.
    text = (out_dir / "deferred-band.txt").read_text()
    assert "small.pdf\t100\tpage band (>= 200 and <= 500 pages)" in text
    assert "large.pdf\t900\tpage band (>= 200 and <= 500 pages)" in text


def test_max_size_cap_filters_conversion(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 91: --max-size N skips PDFs over the whole-MB ceiling —
    over-cap PDFs are left untouched."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4" + b"x" * (500 * 1024))    # ~500 KB
    touch_pdf(src / "large.pdf", data=b"%PDF-1.4" + b"x" * (3 * 1024 * 1024))  # ~3 MB
    out_dir = tmp_path / "out"

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF and write a per-PDF Markdown file (converted)."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               "--max-size", "2", str(src), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1                    # only the in-cap PDF
    assert processed == ["small.pdf"]
    assert not (out_dir / "large" / "large.md").exists()   # over-cap untouched
    # Roadmap 129: the deferred-band report lists the over-cap book (its page
    # count is best-effort — the unparseable stub reads as None, empty field).
    text = (out_dir / "deferred-band.txt").read_text()
    assert "large.pdf" in text and "file-size cap (<= 2 MB)" in text
    assert "small.pdf" not in text                   # in-cap book not reported


def test_max_size_auto_resolves_hardware_ceiling(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 91: --max-size auto resolves the ceiling through
    hardware.max_size_default_mb (the memory-proportional owner)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    monkeypatch.setattr("pdfs_to_epub.hardware.max_size_default_mb", lambda: 2)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4" + b"x" * (500 * 1024))    # ~500 KB
    touch_pdf(src / "large.pdf", data=b"%PDF-1.4" + b"x" * (3 * 1024 * 1024))  # ~3 MB
    out_dir = tmp_path / "out"

    processed: list = []

    def fake_process(pdf, source, output, *a, **k):
        """Record the PDF and write a per-PDF Markdown file (converted)."""
        processed.append(Path(pdf).name)
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               "--max-size", "auto", str(src), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert processed == ["small.pdf"]
    assert data["converted"] == 1


def test_deferred_band_report_log_lines(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 129: out-of-band books are listed at run end in the log with
    path + page count + the cap that skipped them, and written to
    deferred-band.txt beside the output root — report only (no follow-up
    pass is launched)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "small.pdf", data=b"%PDF-1.4")   # 100 pages — below the band
    touch_pdf(src / "mid.pdf", data=b"%PDF-1.4")     # 400 pages — in-band
    out_dir = tmp_path / "out"
    pages = {"small.pdf": 100, "mid.pdf": 400}

    def fake_probe(p):
        """Return the injected page count per file name."""
        return pages[Path(p).name]

    from pdfs_to_epub import pdfinfo
    monkeypatch.setattr(pdfinfo, "pdf_page_count", fake_probe)

    def fake_process(pdf, source, output, *a, **k):
        """Convert the in-band PDF."""
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--settings", str(settings_file), "--min-pages", "200",
               str(src), str(out_dir)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Deferred band: 1 book(s)" in out
    assert out.count("[BAND-DEFERRED]") == 1          # only the out-of-band book
    assert "[BAND-DEFERRED]" in out and "small.pdf" in out.split("[BAND-DEFERRED]")[1]
    assert "100 pages" in out                          # the measured page count rides in
    assert "page band (>= 200 pages)" in out           # the cap that skipped it
    text = (out_dir / "deferred-band.txt").read_text()
    assert text.startswith("deferred-band report — run ")  # the run id heads the report
    assert "small.pdf\t100\tpage band (>= 200 pages)" in text


def test_stdout_line_buffered_for_piped_logs(monkeypatch, settings_file, tmp_path, capsys):
    """Roadmap 130: main() line-buffers stdout so piped logs (`| tee run.log`)
    stream live instead of block-buffering — on a terminal stdout is already
    line-buffered, so the behaviour is identical there. The reconfigure is
    guarded (a replaced stdout may lack it), so this test pins the call
    through a recording double."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "one.pdf", data=b"%PDF-1.4")
    out_dir = tmp_path / "out"

    def fake_process(pdf, source, output, *a, **k):
        """Convert the single PDF."""
        stem = Path(pdf).stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": stem,
                "md_file": str(md), "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)

    class Recorder:
        """Test double: a replaced stdout that records reconfigure calls
        and absorbs print output (write/flush are the print protocol)."""

        def __init__(self):
            self.calls: list[dict] = []

        def reconfigure(self, **kw):
            """Record the reconfigure kwargs."""
            self.calls.append(kw)

        def write(self, s):
            """Absorb printed output."""

        def flush(self):
            """No-op flush."""

    recorder = Recorder()
    monkeypatch.setattr(sys, "stdout", recorder)
    rc = main(["--settings", str(settings_file), str(src), str(out_dir)])
    assert rc == 0
    assert {"line_buffering": True} in recorder.calls


def test_failed_path_records_failure(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Tests failed path records failure."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("broken.pdf")

    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        return {"status": "failed", "rel_path": "broken.pdf", "stem": "broken",
                "md_file": str(tmp_path / "broken.md"), "epub_file": str(tmp_path / "broken.epub"),
                "already_converted": False, "error": "OCR boom"}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    data = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert data["failed"] == 1
    assert data["failures"][0]["error"] == "OCR boom"
    from pdfs_to_epub.progress import load_progress
    assert list(load_progress(tmp_path / "out").values()) == ["failed"]


def test_skip_path_does_not_call_process(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Tests skip path does not call process."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("done.pdf")
    out_dir = tmp_path / "out"

    # Existing progress entry AND deliverable (md + EPUB) → skipped before process_pdf is ever called
    md = out_dir / "done" / "done.md"
    md.parent.mkdir(parents=True)
    md.write_text("# done\n")
    epub = out_dir / "done" / "done.epub"   # explicit output: EPUB in the output folder
    build_epub(epub)  # real zip — the roadmap-123 integrity check passes
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(tmp_path / "src" / "done.pdf"), "done")

    def boom(*a, **k):
        """Test helper: boom."""
        raise AssertionError("process_pdf must not be called for done PDFs")

    monkeypatch.setattr(pipeline, "process_pdf", boom)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["skipped"] == 1
    assert data["converted"] == 0


def test_stale_done_without_deliverable_reruns(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """A stale "done" without the Markdown deliverable must not skip the file."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("stale.pdf")
    out_dir = tmp_path / "out"
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(tmp_path / "src" / "stale.pdf"), "done")

    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        md = out_dir / "stale" / "stale.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# regenerated\n")
        return {"status": "converted", "rel_path": "stale.pdf", "stem": "stale",
                "md_file": str(md), "epub_file": str(out_dir / "stale.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["skipped"] == 0
    assert data["converted"] == 1


def test_keep_markdown_true_keeps_files(monkeypatch, fake_pdf, tmp_path, capsys):
    """Tests keep markdown true keeps files."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("keep.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "keep" / "keep.md"
    settings_f = mk_settings_file(tmp_path, "parallel: 1\nkeep_markdown: true\n")

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    main(["--json", "--settings", str(settings_f), str(tmp_path / "src"), str(out_dir)])
    capsys.readouterr()
    assert md.exists()


def test_keep_markdown_false_deletes_generated_files(monkeypatch, fake_pdf, tmp_path, capsys):
    """Tests keep markdown false deletes generated files."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("del.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "del" / "del.md"
    settings_f = mk_settings_file(tmp_path, "parallel: 1\nkeep_markdown: false\n")

    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    main(["--json", "--settings", str(settings_f), str(tmp_path / "src"), str(out_dir)])
    capsys.readouterr()
    assert not md.exists()


def test_version():
    # Real: prints the version from package metadata without touching conda/GPU
    """Tests version."""
    import subprocess
    import sys
    result = subprocess.run(
        [sys.executable, "-m", "pdfs_to_epub.cli", "--version"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "pdfs-to-epub" in result.stdout


def test_version_prefers_git_describe_in_checkout(monkeypatch, tmp_path):
    """_version: a dev checkout reports git describe — a stale editable dist-info loses (roadmap 33)."""
    root = Path(str(tmp_path)).resolve()
    # A `.git` marker beside the package directory marks the dev checkout
    # (a file also works — git worktrees carry one).
    (root / ".git").write_text("gitdir: fake\n")
    monkeypatch.setattr(cli, "__file__", str(root / "pdfs_to_epub" / "cli.py"))
    monkeypatch.setattr(cli.subprocess, "check_output",
                        lambda *a, **k: "v9.9.9-3-gabc1234\n")
    # Even when dist metadata would resolve, the checkout derivation wins.
    monkeypatch.setattr("importlib.metadata.version", lambda name: "3.3.1")
    assert cli._version() == "v9.9.9-3-gabc1234"


def test_version_uses_dist_metadata_when_installed(monkeypatch, tmp_path):
    """_version: an installed dist (no checkout beside the package) reports importlib.metadata."""
    root = Path(str(tmp_path)).resolve()
    # No `.git` anywhere up the site-packages layout — the installed-dist path.
    monkeypatch.setattr(cli, "__file__",
                        str(root / "lib" / "site-packages" / "pdfs_to_epub" / "cli.py"))
    monkeypatch.setattr("importlib.metadata.version", lambda name: "3.5.0")
    assert cli._version() == "3.5.0"


def test_version_falls_back_to_dist_metadata_when_git_fails(monkeypatch, tmp_path):
    """_version: a checkout with git unavailable falls through to the dist metadata."""
    root = Path(str(tmp_path)).resolve()
    (root / ".git").mkdir()
    monkeypatch.setattr(cli, "__file__", str(root / "pdfs_to_epub" / "cli.py"))

    def _no_git(*a, **k):
        """Test helper: _no_git."""
        raise FileNotFoundError("git")

    monkeypatch.setattr(cli.subprocess, "check_output", _no_git)
    monkeypatch.setattr("importlib.metadata.version", lambda name: "3.5.0")
    assert cli._version() == "3.5.0"


def test_version_unknown_when_no_source_available(monkeypatch, tmp_path):
    """_version: no checkout and no dist metadata — the fallback string keeps reporting alive."""
    root = Path(str(tmp_path)).resolve()
    monkeypatch.setattr(cli, "__file__", str(root / "pkg" / "cli.py"))

    def _no_metadata(name):
        """Test helper: _no_metadata."""
        raise Exception("no dist")

    monkeypatch.setattr("importlib.metadata.version", _no_metadata)
    assert cli._version() == "unknown"


def test_single_pdf_source_processes_only_that_file(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """A single-file source processes only that PDF, not the whole folder."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    one = fake_pdf("one.pdf")
    fake_pdf("two.pdf")
    out_dir = tmp_path / "out"

    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": Path(pdf).stem,
                "md_file": str(out_dir / Path(pdf).stem / f"{Path(pdf).stem}.md"),
                "epub_file": str(out_dir / "x.epub"), "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file), str(one), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["total"] == 1
    assert data["converted"] == 1


def test_jobs_flag_dispatches_and_converts(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """--jobs bounds the cross-PDF thread pool; both PDFs convert."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")
    fake_pdf("b.pdf")
    out_dir = tmp_path / "out"

    def fake_process(pdf, source, output, *a, **k):
        stem = pdf.stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{stem}.pdf", "stem": stem,
                "md_file": str(md), "epub_file": str(output / stem / f"{stem}.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--jobs", "2", "--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2


def test_jobs_flag_rejects_out_of_range(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """--jobs outside [1, 64] exits with rc 2 and an error message."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    rc = main(["--jobs", "0", "--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(tmp_path / "out")])
    assert rc == 2
    assert "jobs" in capsys.readouterr().err


def _capture_runconfig(monkeypatch):
    """Spy on RunConfig construction — returns the captured kwargs dict.

    The CLI imports RunConfig from run_state inside main(), so patching the
    module attribute intercepts it; the real dataclass still builds the
    config (the run proceeds untouched)."""
    import pdfs_to_epub.run_state as run_state_mod
    captured: dict = {}
    real_run_config = run_state_mod.RunConfig

    def spy_config(**kw):
        """Record the construction kwargs, then delegate to the real class."""
        captured.update(kw)
        return real_run_config(**kw)

    monkeypatch.setattr(run_state_mod, "RunConfig", spy_config)
    return captured


def test_jobs_settings_key_bounds_the_pool(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 118: without --jobs the `jobs` settings key bounds the
    cross-PDF pool (the flag overrides the key when given — the precedence
    rule the test_jobs_flag_overrides_the_settings_key pins)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")
    fake_pdf("b.pdf")
    out_dir = tmp_path / "out"
    settings_file.write_text("jobs: 2\n")
    captured = _capture_runconfig(monkeypatch)

    def fake_process(pdf, source, output, *a, **k):
        stem = pdf.stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{stem}.pdf", "stem": stem,
                "md_file": str(md), "epub_file": str(output / stem / f"{stem}.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 2
    assert captured["jobs"] == 2               # the settings key was consumed


def test_jobs_flag_overrides_the_settings_key(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 118: --jobs beats the `jobs` settings key (CLI option >
    settings.yml — the standing precedence)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("a.pdf")
    out_dir = tmp_path / "out"
    settings_file.write_text("jobs: 4\n")
    captured = _capture_runconfig(monkeypatch)

    def fake_process(pdf, source, output, *a, **k):
        stem = pdf.stem
        md = output / stem / f"{stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{stem}.pdf", "stem": stem,
                "md_file": str(md), "epub_file": str(output / stem / f"{stem}.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = main(["--jobs", "2", "--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1
    assert captured["jobs"] == 2               # the flag won over the key


def test_window_cap_uses_live_count(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """B11: _wait_for_window is called with the live count (window_count + in-flight jobs)."""
    import pdfs_to_epub.cli as cli_mod
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    for n in ("a.pdf", "b.pdf", "c.pdf"):
        fake_pdf(n)
    out_dir = tmp_path / "out"

    def fake_process(pdf, source, output, *a, **k):
        md = output / pdf.stem / f"{pdf.stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": pdf.name, "stem": pdf.stem,
                "md_file": str(md), "epub_file": str(output / pdf.stem / f"{pdf.stem}.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    seen = []
    def spy_wait(window_end_hour, dry_run, count, total, skipped, start_hour=None):
        seen.append(count)
    monkeypatch.setattr(cli_mod, "_wait_for_window", spy_wait)

    rc = main(["--jobs", "2", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    assert rc == 0
    # 3 dispatches: counts must reflect in-flight jobs, not just the drained window_count.
    assert seen == [0, 1, 2]


def test_epub_failure_retried_by_shared_owner(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Item 25: the CLI retries a failed EPUB build via epub_jobs.retry_failed_epubs.

    The first build fails; the retry succeeds — the summary reports no EPUB
    failures. The retry loop is the shared owner now (no inline loop in
    main()), so this pins the CLI delegation end to end.
    """
    import pdfs_to_epub.cli as cli_mod
    import pdfs_to_epub.epub_jobs as epub_jobs_mod
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    # No real backoff waits during the test.
    monkeypatch.setattr(epub_jobs_mod, "_backoff_wait", lambda cancel_event, seconds: False)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))

    rc_seq = iter([1, 0])  # initial build fails; the retry succeeds

    def fake_make_epub_bg(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Launch a fake job with the next scripted exit code."""
        return FakeProc(next(rc_seq))

    monkeypatch.setattr(cli_mod, "_make_epub_bg", fake_make_epub_bg)

    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1
    assert data["epub_failures"] == 0  # the retry built it — no failure recorded


def test_retries_fixed_zero_epub_failure_exhausts(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 88: a surviving EPUB failure with --retries 0 is terminal —
    the CLI's EPUB stage records through the shared owner (like the OCR
    stage), so the book is marked retries-exhausted in .progress.json."""
    import pdfs_to_epub.cli as cli_mod
    import pdfs_to_epub.epub_jobs as epub_jobs_mod
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    monkeypatch.setattr(epub_jobs_mod, "_backoff_wait", lambda cancel_event, seconds: False)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))

    def fake_make_epub_bg(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Launch a fake job that always fails."""
        return FakeProc(1)

    monkeypatch.setattr(cli_mod, "_make_epub_bg", fake_make_epub_bg)

    rc = main(["--json", "--retries", "0", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert data["epub_failures"] == 1
    progress = json.loads((out_dir / ".progress.json").read_text())
    assert progress["pdfs"]["book.pdf"] == "retries-exhausted"
    assert progress["retry_attempts"]["book.pdf"] == 1


def test_resume_skips_retries_exhausted_book(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 88: a retries-exhausted book is skipped at resume — counted
    in the summary and reported per-file (status code 4), never dispatched."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".progress.json").write_text(json.dumps(
        {"pdfs": {"book.pdf": "retries-exhausted"}, "failures": {}, "timestamps": {},
         "epub_done": {}, "page_counts": {}, "retry_attempts": {"book.pdf": 4}}))

    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["retries_exhausted"] == 1
    assert data["converted"] == 0
    assert data["per_pdf"][0]["status"] == "retries-exhausted"
    assert data["per_pdf"][0]["code"] == 4


def test_retries_invalid_value_is_usage_error(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 88: --retries accepts 'auto' or a non-negative integer —
    anything else is a usage error (argparse exits 2)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    with pytest.raises(SystemExit) as exc:
        main(["--retries", "lots", "--settings", str(settings_file),
              str(tmp_path / "src"), str(tmp_path / "out")])
    assert exc.value.code == 2


# ── Roadmap 89: the per-book wall-time cap (--max-hours) ─────────────────────


def test_max_hours_invalid_value_is_usage_error(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 89: --max-hours accepts a non-negative number of hours —
    anything else is a usage error (argparse exits 2)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("a.pdf")
    for bad in ("lots", "-1"):
        with pytest.raises(SystemExit) as exc:
            main(["--max-hours", bad, "--settings", str(settings_file),
                  str(tmp_path / "src"), str(tmp_path / "out")])
        assert exc.value.code == 2


def test_max_hours_wires_into_process_pdf(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 89: --max-hours threads through RunConfig into every per-PDF
    call; the default is the always-on 3 h cap."""
    import pdfs_to_epub.cli as cli_mod
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    # The converted files launch background EPUB jobs — stub the launcher so
    # the test stays hermetic (no pandoc dependency; the CI test job has none,
    # and a real EPUB failure would flip rc to 1 — the file's established
    # pattern, the item-25/88 tests above).
    def fake_make_epub_bg(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Launch a fake job that succeeds (rc 0)."""
        return FakeProc(0)

    monkeypatch.setattr(cli_mod, "_make_epub_bg", fake_make_epub_bg)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    seen_kwargs: list = []

    def recording_process(pdf, source, output, *a, **k):
        """Test helper: recording_process — record kwargs, report converted."""
        seen_kwargs.append(k)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": md.parent.name + ".pdf",
                "stem": md.parent.name, "md_file": str(md),
                "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", recording_process)
    rc = main(["--json", "--max-hours", "6", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    assert rc == 0
    assert seen_kwargs[0]["max_hours"] == 6.0  # the flag reaches the worker

    # Default: the always-on 3 h cap (no flag).
    seen_kwargs.clear()
    out2 = tmp_path / "out2"
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out2)])
    assert rc == 0
    assert seen_kwargs[0]["max_hours"] == 3.0


def test_max_hours_settings_key_feeds_cli(monkeypatch, fake_pdf, settings_file, tmp_path):
    """Roadmap 96: the `max_hours` settings key feeds the CLI when the flag
    is absent (precedence: CLI flag > settings.yml > default), and an explicit
    flag still wins over the key."""
    import pdfs_to_epub.cli as cli_mod
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())

    def fake_make_epub_bg(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Launch a fake job that succeeds (rc 0)."""
        return FakeProc(0)

    monkeypatch.setattr(cli_mod, "_make_epub_bg", fake_make_epub_bg)
    fake_pdf("book.pdf")
    settings_file.write_text("max_hours: 5\n")  # the key replaces the fixture defaults
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    seen_kwargs: list = []

    def recording_process(pdf, source, output, *a, **k):
        """Test helper: recording_process — record kwargs, report converted."""
        seen_kwargs.append(k)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": md.parent.name + ".pdf",
                "stem": md.parent.name, "md_file": str(md),
                "epub_file": str(tmp_path / "book.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", recording_process)
    # No flag: the settings key feeds the run.
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    assert rc == 0
    assert seen_kwargs[0]["max_hours"] == 5.0

    # The flag wins over the key.
    seen_kwargs.clear()
    out2 = tmp_path / "out2"
    rc = main(["--json", "--max-hours", "2", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out2)])
    assert rc == 0
    assert seen_kwargs[0]["max_hours"] == 2.0


def test_resume_defers_abandoned_book_cli(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 89: a book abandoned at the current cap is deferred at resume —
    counted in the summary and reported per-file (status code 5), never dispatched."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".progress.json").write_text(json.dumps(
        {"pdfs": {"book.pdf": "abandoned"}, "failures": {}, "timestamps": {},
         "epub_done": {}, "page_counts": {}, "retry_attempts": {},
         "abandon_caps": {"book.pdf": 3.0}}))

    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["abandoned_deferred"] == 1
    assert data["converted"] == 0
    assert data["per_pdf"][0]["status"] == "abandoned"
    assert data["per_pdf"][0]["code"] == 5


def test_abandoned_result_reported_without_failure(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 89: an abandoned result is reported as abandoned (summary +
    JSON, code 5) — never as a failure — and the owner records the status +
    cap with no retry event."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"

    def abandoned_process(pdf, source, output, *a, **k):
        """Test helper: abandoned_process — report an abandoned result."""
        return {"status": "abandoned", "rel_path": "book.pdf", "stem": "book",
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "wall-time cap exceeded"}

    monkeypatch.setattr(pipeline, "process_pdf", abandoned_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0  # an abandonment is not a failure — the exit code is unaffected
    assert data["abandoned"] == 1
    assert data["abandoned_deferred"] == 0
    assert data["failed"] == 0
    assert data["per_pdf"][0]["status"] == "abandoned"
    assert data["per_pdf"][0]["code"] == 5
    progress = json.loads((out_dir / ".progress.json").read_text())
    assert progress["pdfs"]["book.pdf"] == "abandoned"
    assert progress["abandon_caps"]["book.pdf"] == 3.0
    assert progress["retry_attempts"] == {}  # manager-kill semantics


def test_deferred_result_reported_without_failure(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 98: a deferred result is reported as deferred (summary +
    JSON, code 6) — never as a failure — and the deferral records the status
    with no retry event (the outage is not the book's fault)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"

    def deferred_process(pdf, source, output, *a, **k):
        """Test helper: deferred_process — report a deferred result."""
        return {"status": "deferred", "rel_path": "book.pdf", "stem": "book",
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "server unhealthy at dispatch"}

    monkeypatch.setattr(pipeline, "process_pdf", deferred_process)
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0  # a deferral is not a failure — the exit code is unaffected
    assert data["deferred"] == 1
    assert data["failed"] == 0
    assert data["per_pdf"][0]["status"] == "deferred"
    assert data["per_pdf"][0]["code"] == 6
    progress = json.loads((out_dir / ".progress.json").read_text())
    assert progress["pdfs"]["book.pdf"] == "deferred"
    assert progress["retry_attempts"] == {}  # no retry event
    assert progress["abandon_caps"] == {}    # not an abandonment


def test_resume_retries_deferred_book(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """Roadmap 98: a book deferred on the previous run resumes for free —
    re-dispatched (never skipped), converted, and counted converted."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / ".progress.json").write_text(json.dumps(
        {"pdfs": {"book.pdf": "deferred"}, "failures": {}, "timestamps": {},
         "epub_done": {}, "page_counts": {}, "retry_attempts": {},
         "abandon_caps": {}}))
    md = out_dir / "book" / "book.md"
    monkeypatch.setattr(pipeline, "process_pdf", fake_process_factory(md, tmp_path))
    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert data["converted"] == 1  # re-attempted for free
    assert data["deferred"] == 0
    assert data["per_pdf"][0]["status"] == "converted"
