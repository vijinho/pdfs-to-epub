"""Hermetic tests for the batched pattern review queue (roadmap 56).

No OCR, no real LM — the correction-report fixtures are written directly.
Covers: extract_edits (space-repair instances + context, no-op empty, empty
input), classify_edit (every operation name), confidence_for tiers,
group_patterns (identical-pair grouping, reasoning, count-descending order),
make_batches (batch sizing + hard-case flagging), find_markdown (flat, nested,
glob-hostile stems, missing), record_decision (JSONL append), apply_accepted
(accepted patterns applied to rejected books + backup + spot-check), and
run_pattern_review's queue consumer (corrected books reviewed, missing pairs
skipped, malformed lines, no report). Plus the CLI wiring (--pattern-review,
--pattern-apply) and the GUI-bridge ignore.
"""

import json
import logging
from pathlib import Path

import yaml

import pdfs_to_epub.pattern_review as pr
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# ── extract_edits ──────────────────────────────────────────────────────────

def test_extract_edits_space_repair_with_context():
    """A fused-word join is one instance, classified space-repair, carrying
    the original text's locating context on both sides."""
    before = "a scan onhandmade paper shows"
    after = "a scan on handmade paper shows"
    edits = pr.extract_edits(before, after, context_chars=8)
    assert len(edits) == 1
    assert pr.classify_edit(edits[0]["before"], edits[0]["after"]) == "space-repair"
    assert edits[0]["prefix"] and edits[0]["suffix"]      # context kept


def test_extract_edits_noop_and_empty():
    """Identical texts yield no instances; an empty side yields none."""
    assert pr.extract_edits("same text", "same text") == []
    assert pr.extract_edits("", "something") == []
    assert pr.extract_edits("something", "") == []


# ── classify_edit ──────────────────────────────────────────────────────────

def test_classify_edit_operation_names():
    """Every operation name is pinned (the reasoning line's first word)."""
    assert pr.classify_edit("onhandmade", "on handmade") == "space-repair"
    assert pr.classify_edit("  x  ", "x") == "space-repair"     # skeleton-identical
    assert pr.classify_edit("hello,world", "hello;world") == "punctuation-repair"
    assert pr.classify_edit("HELLO", "hello") == "case-repair"
    assert pr.classify_edit("ca 't", "can't") == "word-repair"
    assert pr.classify_edit("same", "same") == "identical"


# ── confidence_for + group_patterns ────────────────────────────────────────

def test_confidence_tiers():
    """Frequency proxy: >=3 high, 2 medium, 1 low."""
    assert pr.confidence_for(3) == "high"
    assert pr.confidence_for(2) == "medium"
    assert pr.confidence_for(1) == "low"


def test_group_patterns_groups_identical_pairs():
    """Identical before/after pairs collapse into one pattern; recurring
    across books is stated in the reasoning; count-descending order."""
    instances = [
        {"before": "onhandmade", "after": "on handmade", "stem": "book-a",
         "source": "/a.pdf", "prefix": "", "suffix": ""},
        {"before": "onhandmade", "after": "on handmade", "stem": "book-b",
         "source": "/b.pdf", "prefix": "", "suffix": ""},
        {"before": "onhandmade", "after": "on handmade", "stem": "book-c",
         "source": "/c.pdf", "prefix": "", "suffix": ""},
        {"before": "ca 't", "after": "can't", "stem": "book-a",
         "source": "/a.pdf", "prefix": "", "suffix": ""},
    ]
    patterns = pr.group_patterns(instances)
    assert len(patterns) == 2
    top = patterns[0]
    assert top["count"] == 3 and top["confidence"] == "high"
    assert top["op"] == "space-repair"
    assert "recurring across books" in top["reasoning"]
    assert len(top["instances"]) == 3
    assert patterns[1]["confidence"] == "low"
    assert "single book" in patterns[1]["reasoning"]


def test_group_patterns_empty():
    """No instances, no patterns."""
    assert pr.group_patterns([]) == []


# ── make_batches ───────────────────────────────────────────────────────────

def test_make_batches_sizes_and_hard_flags():
    """Batches cap at the batch size; low-confidence patterns are flagged
    hard (the anti-rubber-stamping guard renders them distinctly)."""
    patterns = [{"confidence": "high" if i % 2 == 0 else "low",
                 "before": f"b{i}", "after": f"a{i}"} for i in range(25)]
    batches = pr.make_batches(patterns, batch_size=12)
    assert [b["size"] for b in batches] == [12, 12, 1]
    assert batches[0]["hard"] == [1, 3, 5, 7, 9, 11]     # odd indices low
    assert pr.make_batches([], batch_size=12) == []


# ── find_markdown ──────────────────────────────────────────────────────────

def test_find_markdown_layouts(tmp_path):
    """Flat layout wins; nested layout found by literal stem match;
    glob-hostile stems work; missing returns None."""
    flat = tmp_path / "book" / "book.md"
    flat.parent.mkdir(parents=True)
    flat.write_text("x")
    assert pr.find_markdown(tmp_path, "book") == flat

    nested = tmp_path / "a" / "b" / "weird [title]" / "weird [title].md"
    nested.parent.mkdir(parents=True)
    nested.write_text("y")
    assert pr.find_markdown(tmp_path, "weird [title]") == nested

    assert pr.find_markdown(tmp_path, "missing") is None


# ── record_decision ────────────────────────────────────────────────────────

def test_record_decision_appends_jsonl(tmp_path):
    """One decision per line, appended (the sibling-report convention)."""
    path = tmp_path / ".pattern-decisions.jsonl"
    pr.record_decision(path, {"verdict": "accepted", "before": "x", "after": "y"})
    pr.record_decision(path, {"verdict": "rejected", "before": "p", "after": "q"})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["verdict"] == "accepted"


def test_record_decision_swallows_errors(tmp_path, caplog):
    """An unwritable path logs and never raises."""
    # B57: pin the logging half — the old test asserted nothing, so a silent
    # swallow passed. Same pattern as test_book_quality.py's queue test.
    caplog.set_level(logging.WARNING, logger="pdfs_to_epub.pattern_review")
    pr.record_decision(tmp_path / "no-such-dir" / "d.jsonl", {"verdict": "x"})
    assert any("Pattern decision append failed" in r.getMessage()
               for r in caplog.records)


# ── run_pattern_review (the queue consumer) ────────────────────────────────

def _corrected_book(out: Path, stem: str, original: str, corrected: str) -> None:
    """Write one corrected-book fixture: md + original backup + report record."""
    md = out / stem / f"{stem}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(corrected, encoding="utf-8")
    (md.parent / f"{stem}.lm-original.md").write_text(original, encoding="utf-8")


def test_run_pattern_review_builds_queue(tmp_path):
    """Corrected books are diffed, identical edits group into one pattern,
    and the queue JSONL carries the pattern record with its confidence tier."""
    out = tmp_path / "out"
    out.mkdir()
    _corrected_book(out, "book-a", "a scan onhandmade paper", "a scan on handmade paper")
    _corrected_book(out, "book-b", "b onhandmade paper here", "b on handmade paper here")
    (out / ".lm-correction.jsonl").write_text(
        json.dumps({"stem": "book-a", "source": "/a.pdf", "verdict": "corrected"}) + "\n"
        + json.dumps({"stem": "book-b", "source": "/b.pdf", "verdict": "corrected"}) + "\n"
        + "not-json\n"                                        # malformed line
        + json.dumps({"stem": "ghost", "source": "/g.pdf", "verdict": "corrected"}) + "\n"
        + json.dumps({"stem": "book-a", "source": "/a2.pdf", "verdict": "rejected"}) + "\n",
        encoding="utf-8")
    lines: list[str] = []
    summary = pr.run_pattern_review(out, emit=lambda *a: lines.append(" ".join(a)))
    assert summary["reviewed"] == 2
    assert summary["skipped_missing"] == 1                    # ghost has no md
    assert summary["patterns"] == 1
    assert summary["instances"] == 2                          # the pair recurs exactly twice
    assert summary["batches"] == 1
    # B66: count == 2 -> the medium tier exactly (high needs >= 3); both
    # branches pinned (the old disjunct accepted either tier alone).
    assert summary["medium"] == 1
    assert summary["high"] == 0
    queue = (out / ".pattern-review.jsonl").read_text(encoding="utf-8")
    rec = json.loads(queue)
    assert rec["count"] == 2 and rec["op"] == "space-repair"
    assert rec["confidence"] in ("medium", "high")
    assert any("Pattern review queue" in ln for ln in lines)


def test_run_pattern_review_no_report(tmp_path):
    """No correction report — empty summary, no crash, nothing written."""
    out = tmp_path / "out"
    out.mkdir()
    summary = pr.run_pattern_review(out)
    assert summary["reviewed"] == 0 and summary["patterns"] == 0
    assert not (out / ".pattern-review.jsonl").exists()


# ── apply_accepted ─────────────────────────────────────────────────────────

def test_apply_accepted_applies_to_rejected_books(tmp_path):
    """Accepted patterns apply in place to rejected books (untouched Markdown);
    the backup is preserved and the spot-check re-read confirms the result."""
    out = tmp_path / "out"
    out.mkdir()
    md = out / "badbook" / "badbook.md"
    md.parent.mkdir(parents=True)
    md.write_text("a scan onhandmade paper and another onhandmade sheet",
                  encoding="utf-8")
    (out / ".lm-correction.jsonl").write_text(
        json.dumps({"stem": "badbook", "source": "/bad.pdf",
                    "verdict": "rejected"}) + "\n", encoding="utf-8")
    (out / ".pattern-decisions.jsonl").write_text(
        json.dumps({"verdict": "accepted", "before": "onhandmade",
                    "after": "on handmade"}) + "\n"
        + json.dumps({"verdict": "rejected", "before": "x", "after": "y"}) + "\n",
        encoding="utf-8")
    lines: list[str] = []
    summary = pr.apply_accepted(out, emit=lambda *a: lines.append(" ".join(a)))
    assert summary["accepted_patterns"] == 1
    assert summary["books"] == 1
    assert summary["applications"] == 2
    assert summary["spot_check"] is True
    assert md.read_text(encoding="utf-8") == (
        "a scan on handmade paper and another on handmade sheet")
    assert (md.parent / "badbook.lm-original.md").exists()    # backup preserved


def test_apply_accepted_no_decisions(tmp_path):
    """No decision report — nothing applied, no crash."""
    out = tmp_path / "out"
    out.mkdir()
    summary = pr.apply_accepted(out)
    assert summary["accepted_patterns"] == 0 and summary["books"] == 0


# ── CLI wiring ─────────────────────────────────────────────────────────────

def test_cli_pattern_review(tmp_path, capsys):
    """--pattern-review builds the queue and exits 0 before conversion work."""
    out = tmp_path / "out"
    out.mkdir()
    _corrected_book(out, "book-a", "a scan onhandmade paper", "a scan on handmade paper")
    (out / ".lm-correction.jsonl").write_text(
        json.dumps({"stem": "book-a", "source": "/a.pdf",
                    "verdict": "corrected"}) + "\n", encoding="utf-8")
    assert main(["--pattern-review", str(out)]) == 0
    assert "Pattern review queue" in capsys.readouterr().out
    assert (out / ".pattern-review.jsonl").exists()


def test_cli_pattern_review_bad_dir(tmp_path, capsys):
    """A non-directory root is a usage error (exit 2), never a silent 0."""
    assert main(["--pattern-review", str(tmp_path / "missing")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_cli_pattern_apply(tmp_path, capsys):
    """--pattern-apply applies the accepted patterns to the rejected books
    and exits 0 before conversion work (roadmap 102 — the consumer half of
    the light-editing loop, same root resolution as --pattern-review)."""
    out = tmp_path / "out"
    out.mkdir()
    md = out / "badbook" / "badbook.md"
    md.parent.mkdir(parents=True)
    md.write_text("a scan onhandmade paper", encoding="utf-8")
    (out / ".lm-correction.jsonl").write_text(
        json.dumps({"stem": "badbook", "source": "/bad.pdf",
                    "verdict": "rejected"}) + "\n", encoding="utf-8")
    (out / ".pattern-decisions.jsonl").write_text(
        json.dumps({"verdict": "accepted", "before": "onhandmade",
                    "after": "on handmade"}) + "\n", encoding="utf-8")
    assert main(["--pattern-apply", str(out)]) == 0
    assert "[APPLIED] badbook" in capsys.readouterr().out
    assert md.read_text(encoding="utf-8") == "a scan on handmade paper"
    assert (md.parent / "badbook.lm-original.md").exists()   # backup preserved


def test_cli_pattern_apply_json(tmp_path, capsys):
    """--pattern-apply honours --json: the apply summary is machine-readable."""
    out = tmp_path / "out"
    out.mkdir()
    md = out / "badbook" / "badbook.md"
    md.parent.mkdir(parents=True)
    md.write_text("a scan onhandmade paper", encoding="utf-8")
    (out / ".lm-correction.jsonl").write_text(
        json.dumps({"stem": "badbook", "source": "/bad.pdf",
                    "verdict": "rejected"}) + "\n", encoding="utf-8")
    (out / ".pattern-decisions.jsonl").write_text(
        json.dumps({"verdict": "accepted", "before": "onhandmade",
                    "after": "on handmade"}) + "\n", encoding="utf-8")
    assert main(["--pattern-apply", str(out), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["accepted_patterns"] == 1
    assert data["books"] == 1
    assert data["applications"] == 1
    assert data["spot_check"] is True


def test_cli_pattern_apply_bad_dir(tmp_path, capsys):
    """A non-directory root is a usage error (exit 2), never a silent 0."""
    assert main(["--pattern-apply", str(tmp_path / "missing")]) == 2
    assert "not a directory" in capsys.readouterr().err


# ── GUI bridge: CLI-only flag ──────────────────────────────────────────────

def test_gui_bridge_pattern_review_ignored(tmp_path, capsys):
    """Roadmap 56: --pattern-review is CLI-only — the bridge reports it
    ignored and writes nothing (the GUI has no review-queue surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--pattern-review", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--pattern-review" in capsys.readouterr().err


def test_gui_bridge_pattern_apply_ignored(tmp_path, capsys):
    """Roadmap 102: --pattern-apply is CLI-only — the bridge reports it
    ignored and writes nothing (the GUI has no apply surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--pattern-apply", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--pattern-apply" in capsys.readouterr().err