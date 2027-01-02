"""Real tests for the pure-path/orchestration-logic parts of pdfs_to_epub.pipeline.

OCR-bound functions are faked via the backend registry in test_ocr_backend.py;
the stage/orchestrator failure seams live in test_pipeline_stages.py.
"""

import json
import logging
from pathlib import Path

from helpers import touch_pdf as _touch

from pdfs_to_epub import pipeline
from pdfs_to_epub.paths import (
    classify_reconvert_reasons,
    filter_pdfs_by_file_list,
    filter_pdfs_by_page_count,
    filter_pdfs_by_queue,
    filter_pdfs_by_reconvert_reason,
    filter_pdfs_by_size,
    order_pdfs,
    queue_source_pdf,
)
from pdfs_to_epub.pipeline import cli_main, epub_path_for, find_pdfs, md_path_for, process_pdf


def test_filter_by_file_list_absolute_match_and_order(tmp_path):
    """Roadmap 54: listed absolute paths match discovered PDFs; discovery
    order is preserved and unlisted PDFs are excluded."""
    _touch(tmp_path / "a.pdf")
    _touch(tmp_path / "b.pdf")
    _touch(tmp_path / "c.pdf")
    lst = tmp_path / "list.txt"
    lst.write_text(f"{tmp_path / 'c.pdf'}\n{tmp_path / 'a.pdf'}\n")
    found = find_pdfs(tmp_path)                     # [a, b, c] sorted
    matched = filter_pdfs_by_file_list(found, lst)
    assert [p.name for p in matched] == ["a.pdf", "c.pdf"]   # order kept, b dropped


def test_filter_by_file_list_relative_to_cwd(tmp_path, monkeypatch):
    """Relative listed paths resolve against the working directory."""
    _touch(tmp_path / "sub" / "a.pdf")
    lst = tmp_path / "list.txt"
    lst.write_text("sub/a.pdf\n")                   # relative to cwd
    monkeypatch.chdir(tmp_path)
    matched = filter_pdfs_by_file_list(find_pdfs(tmp_path), lst)
    assert [p.name for p in matched] == ["a.pdf"]


def test_filter_by_file_list_blank_lines_ignored(tmp_path):
    """Blank/whitespace-only lines carry no path and are skipped."""
    a = _touch(tmp_path / "a.pdf")
    lst = tmp_path / "list.txt"
    lst.write_text(f"\n   \n{a}\n\n")
    assert [p.name for p in filter_pdfs_by_file_list([a], lst)] == ["a.pdf"]


def test_filter_by_file_list_unreadable_returns_all(tmp_path):
    """A missing/unreadable list file is best-effort — full discovery stands."""
    a = _touch(tmp_path / "a.pdf")
    assert filter_pdfs_by_file_list([a], tmp_path / "missing.txt") == [a]


def test_filter_by_file_list_no_match_returns_empty(tmp_path):
    """Listed paths that are not discovered yield an empty match set."""
    _touch(tmp_path / "a.pdf")
    lst = tmp_path / "list.txt"
    lst.write_text(f"{tmp_path / 'other.pdf'}\n")
    assert filter_pdfs_by_file_list(find_pdfs(tmp_path), lst) == []


def test_filter_by_file_list_duplicate_entries_dedup(tmp_path):
    """A path listed repeatedly matches once (the wanted set dedups)."""
    a = _touch(tmp_path / "a.pdf")
    lst = tmp_path / "list.txt"
    lst.write_text(f"{a}\n{a}\n{a}\n")
    assert filter_pdfs_by_file_list([a], lst) == [a]


def test_filter_by_queue_matches_and_order(tmp_path):
    """Roadmap 85: the queue bridge restricts discovery to the queued sources —
    every reason triggers, discovery order preserved."""
    src = tmp_path / "src"
    src.mkdir()
    a, b, c = _touch(src / "a.pdf"), _touch(src / "b.pdf"), _touch(src / "c.pdf")
    out = tmp_path / "out"
    out.mkdir()
    queue = out / ".reprocess.jsonl"
    queue.write_text(json.dumps({"source": str(b), "stem": "b",
                                 "reason": "book-quality"}) + "\n"
                     + json.dumps({"source": str(a), "stem": "a",
                                   "reason": "agreement-fail"}) + "\n")
    assert filter_pdfs_by_queue([a, b, c], queue, out, src) == [a, b]


def test_filter_by_queue_repair_triage_key_resolves(tmp_path):
    """Roadmap 80 keying: a repair-triage record keyed by its Markdown resolves
    through the layout inversion; an undecidable record is skipped."""
    src = tmp_path / "src"
    src.mkdir()
    a = _touch(src / "a.pdf")
    out = tmp_path / "out"
    md = out / "book" / "a.md"
    md.parent.mkdir(parents=True)
    queue = out / ".reprocess.jsonl"
    queue.write_text(json.dumps({"source": str(md), "stem": "a",
                                 "reason": "repair-triage"}) + "\n"
                     + json.dumps({"source": str(tmp_path / "loose.md"),
                                   "reason": "repair-triage"}) + "\n")
    assert filter_pdfs_by_queue([a], queue, out, src) == [a]


def test_filter_by_queue_missing_returns_all(tmp_path):
    """A missing/unreadable queue warns and returns the list unchanged — the
    never-a-hard-gate convention (the roadmap 54 precedent)."""
    src = tmp_path / "src"
    src.mkdir()
    a = _touch(src / "a.pdf")
    assert filter_pdfs_by_queue([a], tmp_path / "no.jsonl", tmp_path / "out", src) == [a]


def test_queue_source_pdf_standard_and_sibling(tmp_path):
    """Standard records are keyed by the source PDF (returned as-is); an
    .epub/.md key resolves through the same-stem sibling (the default layout)."""
    pdf = _touch(tmp_path / "book.pdf")
    assert queue_source_pdf(pdf, tmp_path / "out", tmp_path / "src") == pdf
    epub = tmp_path / "book.epub"
    epub.write_bytes(b"x")
    assert queue_source_pdf(epub, tmp_path / "out", tmp_path / "src") == pdf
    md = tmp_path / "book.md"
    md.write_text("# t\n")
    # A same-stem .pdf sibling wins over the layout inversion.
    assert queue_source_pdf(md, tmp_path / "out", tmp_path / "src") == pdf


def test_queue_source_pdf_layout_inversion(tmp_path):
    """A repair-triage key outside the sibling case resolves through the layout
    inversion (roadmap 80): <output>/<rel>/<stem>/<stem>.md →
    <source>/<rel>/<stem>.pdf. An undecidable key returns None."""
    out = tmp_path / "out"
    src = tmp_path / "src"
    pdf = _touch(src / "book.pdf")
    md = out / "book" / "book.md"
    md.parent.mkdir(parents=True)
    assert queue_source_pdf(md, out, src) == pdf
    assert queue_source_pdf(tmp_path / "loose.md", out, src) is None


def test_classify_reconvert_reasons_status_classes(tmp_path):
    """Roadmap 95: pure classification — the status decides the class, the
    EPUB/OCR split comes from the recorded reason (a legacy explicit
    epub_done=False also marks an EPUB failure), the quality flag is
    orthogonal, and repair-triage is a repair verdict, not a quality flag."""
    src = tmp_path / "src"
    src.mkdir()
    b = src / "b.pdf"

    def classify(status, epub_done, failures, queue):
        progress = {"b.pdf": status} if status else {}
        return classify_reconvert_reasons(b, src, progress, epub_done, failures, queue)

    assert classify("failed", {}, {"b.pdf": "OCR failed"}, set()) == {"ocr-failed"}
    assert classify("failed", {}, {"b.pdf": "epub failed (exit 1)"},
                    set()) == {"epub-failed"}
    assert classify("failed", {"b.pdf": False}, {}, set()) == {"epub-failed"}
    assert classify("abandoned", {}, {}, set()) == {"abandoned"}
    # Status classes are exclusive: an EPUB failure at the cap is
    # retries-exhausted, never epub-failed.
    assert classify("retries-exhausted", {}, {"b.pdf": "epub failed (exit 2)"},
                    set()) == {"retries-exhausted"}
    assert classify("done", {}, {}, {"book-quality"}) == {"quality-flagged"}
    assert classify("done", {}, {}, {"agreement-fail"}) == {"quality-flagged"}
    assert classify("done", {}, {}, {"repair-triage"}) == set()
    assert classify(None, {}, {}, set()) == set()   # untracked — nothing matches


def test_filter_by_reconvert_reason_selects_evidence(tmp_path):
    """Roadmap 95: the reason filter selects by recorded evidence only —
    status classes + queue quality flags, OR across the requested reasons,
    discovery order preserved. A missing queue never hard-gates: the status
    classes still select while quality-flagged matches nothing."""
    src = tmp_path / "src"
    src.mkdir()
    a, b, c, d = (_touch(src / n) for n in ("a.pdf", "b.pdf", "c.pdf", "d.pdf"))
    out = tmp_path / "out"
    out.mkdir()
    from pdfs_to_epub.progress import save_failures, set_status
    set_status(out, "a.pdf", "failed")
    set_status(out, "b.pdf", "failed")
    set_status(out, "c.pdf", "abandoned")
    # d.pdf stays untracked — the queue's quality flag is its only evidence.
    save_failures(out, {"a.pdf": "OCR failed", "b.pdf": "epub failed (exit 1)"})
    queue = out / ".reprocess.jsonl"
    queue.write_text(json.dumps({"source": str(d), "stem": "d",
                                 "reason": "book-quality"}) + "\n")

    pdfs = [a, b, c, d]
    assert filter_pdfs_by_reconvert_reason(pdfs, ["ocr-failed"], out, src) == [a]
    assert filter_pdfs_by_reconvert_reason(pdfs, ["epub-failed"], out, src) == [b]
    assert filter_pdfs_by_reconvert_reason(pdfs, ["abandoned"], out, src) == [c]
    assert filter_pdfs_by_reconvert_reason(pdfs, ["quality-flagged"], out, src) == [d]
    # OR across the requested reasons; discovery order preserved.
    assert filter_pdfs_by_reconvert_reason(pdfs, ["abandoned", "ocr-failed"],
                                           out, src) == [a, c]
    queue.unlink()   # missing queue — never-a-hard-gate
    assert filter_pdfs_by_reconvert_reason(pdfs, ["quality-flagged"], out, src) == []
    assert filter_pdfs_by_reconvert_reason(pdfs, ["ocr-failed"], out, src) == [a]


def test_find_pdfs_recursive_sorted(tmp_path):
    """Tests find pdfs recursive sorted."""
    _touch(tmp_path / "sub" / "b.pdf")
    _touch(tmp_path / "a.pdf")
    _touch(tmp_path / "sub" / "c.PDF")  # case-insensitive
    (tmp_path / "ignore.txt").write_text("x")
    found = find_pdfs(tmp_path)
    assert [p.name for p in found] == ["a.pdf", "b.pdf", "c.PDF"]


def test_find_pdfs_no_pdfs_returns_empty(tmp_path):
    """Tests find pdfs no pdfs returns empty."""
    assert find_pdfs(tmp_path) == []


def test_md_path_for_nested_pdf():
    """Tests md path for nested pdf."""
    out = md_path_for(Path("/out"), Path("/src"), Path("/src/sub/book.pdf"))
    assert out == Path("/out/sub/book/book.md")


def test_epub_path_for_explicit_output():
    """Tests epub path for explicit output."""
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), True)
    assert p == Path("/out/sub/book/book.epub")


def test_epub_path_for_default_next_to_pdf():
    """Tests epub path for default next to pdf."""
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), False)
    assert p == Path("/src/sub/book.epub")


def test_exists_nonempty_helpers(tmp_path):
    """Tests md/epub exists-non-empty helpers: missing and empty are False, non-empty True."""
    from pdfs_to_epub.paths import epub_exists_nonempty, md_exists_nonempty

    assert md_exists_nonempty(tmp_path / "missing.md") is False
    assert epub_exists_nonempty(tmp_path / "missing.epub") is False

    empty = tmp_path / "empty.epub"
    empty.write_text("")
    assert epub_exists_nonempty(empty) is False

    full = tmp_path / "full.epub"
    full.write_text("x")
    assert epub_exists_nonempty(full) is True
    assert md_exists_nonempty(full) is True


def test_intact_helpers_accept_real_and_reject_truncated(tmp_path):
    """Roadmap 123: the integrity predicates accept intact deliverables and
    reject truncated ones — a mid-multibyte Markdown cut fails to decode, a
    zip tail cut loses the central directory, garbage is not a zip, and an
    archive with no OPF entry is not a usable EPUB."""
    import zipfile

    from helpers import build_epub

    from pdfs_to_epub.paths import epub_intact, md_intact

    md_ok = tmp_path / "a.md"
    md_ok.write_text("# title — café\n\nbody\n", encoding="utf-8")
    assert md_intact(md_ok) is True

    raw = md_ok.read_bytes()
    cut = raw.index(b"\xc3\xa9") + 1   # keep the é lead byte, drop the continuation
    md_trunc = tmp_path / "b.md"
    md_trunc.write_bytes(raw[:cut])
    assert md_intact(md_trunc) is False
    assert md_intact(tmp_path / "missing.md") is False

    epub_ok = build_epub(tmp_path / "c.epub")
    assert epub_intact(epub_ok) is True

    epub_trunc = tmp_path / "d.epub"
    data = epub_ok.read_bytes()
    epub_trunc.write_bytes(data[: len(data) // 2])   # tail cut — central directory gone
    assert epub_intact(epub_trunc) is False

    garbage = tmp_path / "e.epub"
    garbage.write_bytes(b"this is not a zip archive, just bytes")
    assert epub_intact(garbage) is False

    no_opf = tmp_path / "f.epub"
    with zipfile.ZipFile(no_opf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
    assert epub_intact(no_opf) is False


def test_process_pdf_dry_run_no_ocr_touch(tmp_path):
    """Tests process pdf dry run no ocr touch."""
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False, dry_run=True)
    assert result["status"] == "dry-run"
    assert result["stem"] == "book"
    assert not (out / "book" / "book.md").exists()  # dry-run writes nothing


def test_process_pdf_already_converted_skips(tmp_path):
    """Tests process pdf already converted skips."""
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    md = out / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("existing")
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False)
    assert result["status"] == "skipped"
    assert result["already_converted"] is True


def test_process_pdf_force_reruns_over_existing_markdown(tmp_path, monkeypatch):
    """Roadmap 85 (--reconvert): force=True bypasses the already-converted
    skip — the stage chain runs over the existing Markdown (overwrite in
    place); the default path still skips."""
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    md = out / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("existing")

    def fake_stages(ctx, chain):
        """Test helper: fake_stages — record the chain and rewrite the Markdown."""
        ctx.md_file.write_text("# reconverted\n")
        return ctx

    monkeypatch.setattr(pipeline, "_run_stages", fake_stages)
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False, force=True)
    assert result["status"] == "converted"
    assert result["already_converted"] is True
    assert md.read_text() == "# reconverted\n"  # overwritten in place


def test_cli_main_list_counts_nonempty_md_only(tmp_path, capsys):
    """B31: --list already_converted uses the non-empty rule.

    cli_main (python -m pdfs_to_epub.pipeline) counted any existing md;
    it now uses md_exists_nonempty — matching the CLI --list count in
    cli.py. A zero-byte md is not "already converted".
    """
    import json

    src = tmp_path / "src"
    src.mkdir()
    _touch(src / "a.pdf")
    _touch(src / "b.pdf")
    out = tmp_path / "out"
    out.mkdir()
    (out / "a" / "a.md").parent.mkdir(parents=True)
    (out / "a" / "a.md").write_text("")  # zero-byte → not converted
    (out / "b" / "b.md").parent.mkdir(parents=True)
    (out / "b" / "b.md").write_text("done")  # non-empty → converted

    rc = cli_main(["--list", "--source", str(src), "--output", str(out)])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total"] == 2
    assert payload["already_converted"] == 1


def test_order_pdfs_alpha_default(tmp_path):
    """Roadmap 68: the default ordering is the path sort find_pdfs returns."""
    _touch(tmp_path / "z.pdf")
    _touch(tmp_path / "a.pdf")
    found = find_pdfs(tmp_path)                     # [a, z] sorted
    assert [p.name for p in order_pdfs(found)] == ["a.pdf", "z.pdf"]
    assert order_pdfs(found, "alpha") == sorted(found)


def test_order_pdfs_size_smallest_first(tmp_path):
    """Roadmap 68: --order size sorts by file size ascending; equal sizes tie
    by path (deterministic dispatch)."""
    _touch(tmp_path / "big.pdf", data=b"%PDF-1.4" + b"x" * 200)
    _touch(tmp_path / "mid.pdf", data=b"%PDF-1.4" + b"x" * 100)
    _touch(tmp_path / "small.pdf", data=b"%PDF-1.4")
    found = find_pdfs(tmp_path)
    assert [p.name for p in order_pdfs(found, "size")] == \
        ["small.pdf", "mid.pdf", "big.pdf"]
    # Equal sizes tie-break by path.
    _touch(tmp_path / "a-2.pdf", data=b"%PDF-1.4")
    _touch(tmp_path / "a-1.pdf", data=b"%PDF-1.4")
    ordered = [p.name for p in order_pdfs(find_pdfs(tmp_path), "size")]
    assert ordered.index("a-1.pdf") < ordered.index("a-2.pdf")


def test_order_pdfs_size_unreadable_last(tmp_path):
    """Roadmap 68: unreadable sizes sort last (stat failure, never raises)."""
    _touch(tmp_path / "small.pdf", data=b"%PDF-1.4")
    ghost = tmp_path / "ghost.pdf"                  # listed but absent
    assert [p.name for p in order_pdfs([ghost, tmp_path / "small.pdf"], "size")][-1] \
        == "ghost.pdf"


def test_order_pdfs_empty(tmp_path):
    """Roadmap 68: empty input returns empty for every mode."""
    assert order_pdfs([], "size") == []
    assert order_pdfs([], "alpha") == []
    assert order_pdfs([], "pages", {}) == []


def test_order_pdfs_pages_ascending(tmp_path):
    """Roadmap 70: --order pages sorts by page count ascending; ties break
    by path; None/missing counts sort last (the unreadable-last convention)."""
    a, b, c = tmp_path / "a.pdf", tmp_path / "b.pdf", tmp_path / "c.pdf"
    counts = {a: 30, b: 10, c: None}
    assert [p.name for p in order_pdfs([a, b, c], "pages", counts)] == \
        ["b.pdf", "a.pdf", "c.pdf"]           # fewest pages first, None last
    tied = {a: 7, b: 7}
    assert [p.name for p in order_pdfs([b, a], "pages", tied)] == \
        ["a.pdf", "b.pdf"]                    # equal counts tie-break by path
    missing = {a: 5}                          # b has no recorded count
    assert [p.name for p in order_pdfs([b, a], "pages", missing)] == \
        ["a.pdf", "b.pdf"]                    # a missing count sorts last


def test_order_pdfs_pages_no_counts_falls_back_to_path(tmp_path):
    """Roadmap 70: no counts at all — every key is inf, so the path order
    wins (the unreadable-last convention generalised)."""
    a, b = tmp_path / "a.pdf", tmp_path / "b.pdf"
    assert order_pdfs([b, a], "pages") == [a, b]
    assert order_pdfs([b, a], "pages", {}) == [a, b]


def test_filter_pdfs_by_page_count_band():
    """Roadmap 90: inclusive band, AND-combined; undecidable and missing
    counts ride through (never a hard gate)."""
    from pdfs_to_epub.paths import filter_pdfs_by_page_count
    a, b, c = Path("/s/a.pdf"), Path("/s/b.pdf"), Path("/s/c.pdf")
    pdfs = [a, b, c]
    counts = {a: 100, b: 400, c: 900}
    assert filter_pdfs_by_page_count(pdfs, counts, 200, 500) == [b]        # AND band
    assert filter_pdfs_by_page_count(pdfs, counts, None, 400) == [a, b]    # max inclusive
    assert filter_pdfs_by_page_count(pdfs, counts, 400, None) == [b, c]    # min inclusive
    assert filter_pdfs_by_page_count(pdfs, counts, 500, 200) == []         # inverted band
    assert filter_pdfs_by_page_count(pdfs, counts, None, None) == pdfs     # no bounds
    # Undecidable (None) and a missing entry both ride through.
    counts2 = {a: None, b: 400}          # c missing entirely
    assert filter_pdfs_by_page_count(pdfs, counts2, 200, 500) == [a, b, c]


def test_filter_pdfs_by_page_count_undecidable_warns(caplog):
    """Roadmap 90: undecidable counts ride through with one warning line."""
    a = Path("/s/a.pdf")
    with caplog.at_level(logging.WARNING, logger="pdfs_to_epub.pipeline"):
        kept = filter_pdfs_by_page_count([a], {a: None}, 100)
    assert kept == [a]
    assert "undecidable" in caplog.text


def test_filter_pdfs_by_size_cap(tmp_path):
    """Roadmap 91: inclusive upper bound — over-cap PDFs are dropped,
    under-cap PDFs kept, discovery order preserved."""
    a = tmp_path / "a.pdf"
    a.write_bytes(b"x" * 500)            # 500 bytes — under the cap
    b = tmp_path / "b.pdf"
    b.write_bytes(b"x" * 5000)           # 5000 bytes — over the cap
    c = tmp_path / "c.pdf"
    c.write_bytes(b"x" * 1024)           # exactly the cap — inclusive
    kept = filter_pdfs_by_size([a, b, c], 1024)
    assert kept == [a, c]                # b dropped; order preserved


def test_filter_pdfs_by_size_unreadable_warns(tmp_path, caplog):
    """Roadmap 91: unreadable sizes ride through with one warning line
    (never a hard gate — the item 54/90 convention)."""
    a = tmp_path / "a.pdf"
    a.write_bytes(b"x" * 500)
    missing = tmp_path / "m.pdf"         # never created — stat fails
    with caplog.at_level(logging.WARNING, logger="pdfs_to_epub.pipeline"):
        kept = filter_pdfs_by_size([a, missing], 1024)
    assert kept == [a, missing]
    assert "1 PDF(s) unreadable" in caplog.text


# ── Coverage pins (roadmap 149) — cli_main's mode and error branches ────────

def test_cli_main_numeric_validation_errors(tmp_path, capsys):
    """cli_main validates numeric overrides before any mode dispatch — an
    out-of-range --parallel or a negative --cpu-cores exits 2 with the
    validation error on stderr (0 = auto skips the check)."""
    rc = cli_main(["--parallel", "999", "--detect"])
    err = capsys.readouterr().err
    assert rc == 2 and "parallel: must be in [1, 64]" in err

    rc = cli_main(["--cpu-cores", "-1", "--detect"])
    err = capsys.readouterr().err
    assert rc == 2 and "cpu-cores: must be >= 1" in err


def test_cli_main_detect_and_settings_modes(capsys):
    """cli_main --detect prints the hardware detection JSON and exits 0;
    --settings prints the settings defaults JSON and exits 0 — both are
    read-only info modes that never touch the conversion path."""
    rc = cli_main(["--detect"])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert {"cores", "gpu_vendor", "parallel"} <= set(payload)

    rc = cli_main(["--settings"])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert isinstance(payload, dict)


def test_cli_main_list_error_branches(tmp_path, capsys):
    """cli_main --list: a missing --source and a nonexistent source directory
    are usage errors (exit 2, message on stderr)."""
    rc = cli_main(["--list"])
    assert rc == 2 and "--source required for --list" in capsys.readouterr().err

    rc = cli_main(["--list", "--source", str(tmp_path / "missing")])
    assert rc == 2 and "does not exist" in capsys.readouterr().err


def test_cli_main_pdf_mode(tmp_path, monkeypatch, capsys):
    """cli_main --pdf processes a single PDF and prints the per-PDF JSON —
    exit 0 on success, exit 1 when the result is a failure. Usage errors
    (exit 2): a missing --source/--output pair, a nonexistent source, a
    non-file --pdf, a refused output directory, and a raising process_pdf."""
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    pdf = _touch(src / "book.pdf")
    base = ["--pdf", str(pdf), "--source", str(src), "--output", str(out),
            "--parallel", "1", "--cpu-cores", "4"]

    recorded: dict = {}

    def fake_process(pdf_arg, source_dir, output_dir, parallel, dpi, cpu_cores,
                     explicit_output, dry_run, verbose, **kw):
        """Test helper: fake_process — record the call, return a converted result."""
        recorded["pdf"] = pdf_arg
        return {"status": "converted", "rel_path": "book.pdf"}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    rc = cli_main(base)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "converted"
    assert recorded["pdf"] == pdf.resolve()

    def fail_process(pdf_arg, *a, **k):
        """Test helper: fail_process — a failed result (exit 1)."""
        return {"status": "failed", "error": "OCR boom"}

    monkeypatch.setattr(pipeline, "process_pdf", fail_process)
    rc = cli_main(base)
    assert rc == 1
    capsys.readouterr()

    # usage errors — every refusal exits 2 with its message on stderr
    rc = cli_main(["--pdf", str(pdf)])               # no --source/--output
    assert rc == 2 and "--pdf requires --source and --output" in capsys.readouterr().err

    rc = cli_main(["--pdf", str(pdf), "--source", str(tmp_path / "missing"),
                  "--output", str(out)])
    assert rc == 2 and "does not exist" in capsys.readouterr().err

    rc = cli_main(["--pdf", str(src), "--source", str(src), "--output", str(out)])
    assert rc == 2 and "not a file" in capsys.readouterr().err

    rc = cli_main(["--pdf", str(pdf), "--source", str(src),
                  "--output", "/usr/share/refused"])   # system path — refused
    assert rc == 2 and "refusing output directory inside system path" in capsys.readouterr().err

    def raising(pdf_arg, *a, **k):
        """Test helper: raising — process_pdf's ValueError maps to exit 2."""
        raise ValueError("bad source")

    monkeypatch.setattr(pipeline, "process_pdf", raising)
    rc = cli_main(base)
    assert rc == 2 and "bad source" in capsys.readouterr().err
