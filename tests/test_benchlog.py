"""Benchmark history (roadmap item 20) — shared schema, CLI flags, bench.py harness.

Hermetic: hardware probes, process_pdf, EPUB spawning, settings, and the
pipeline batch runner are monkeypatched; row assembly, append/load, path
resolution, report formatting, and the CLI/bench.py wiring run for real.
"""

import importlib.util
import json
import socket
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from helpers import fake_hw, no_conda, no_epubs, touch_pdf
from helpers import settings_file as mk_settings_file

import pdfs_to_epub.benchlog as benchlog
import pdfs_to_epub.hardware as hardware
import pdfs_to_epub.pipeline as pipeline
import pdfs_to_epub.platform as platform
import pdfs_to_epub.settings as settings_mod
from pdfs_to_epub.benchlog import (
    append_row,
    build_row,
    find_repo_root,
    format_report,
    jobs_recommendation,
    load_rows,
    page_count_for,
    record_file_row,
    resolve_history_path,
)
from pdfs_to_epub.cli import main

REPO = Path(__file__).resolve().parent.parent


# ── Row schema ──────────────────────────────────────────────────────────

def _sample_row(**overrides: Any) -> dict:
    """A complete build_row() result with the given keys overridden."""
    kwargs: dict[str, Any] = dict(
        version="9.9.9", backend="surya", source="/src", output="/out",
        pages="all", page_count=3, pdfs=1, durations={"a.pdf": 1.23456},
        wall_seconds=2.345, total=1, converted=1, skipped=0, failed=0,
        failures=[], hw={"os": "linux"},
    )
    kwargs.update(overrides)
    return build_row(**kwargs)


def test_build_row_schema_and_rounding():
    """build_row emits the full shared schema; durations round to 2dp, wall to 1dp."""
    row = _sample_row()
    assert set(row) == {
        "ts", "machine", "version", "backend", "source", "output", "pages",
        "page_count", "pdfs", "durations", "wall_seconds", "total", "converted",
        "skipped", "failed", "failures", "hw", "iteration", "power", "scope",
        "run_id", "jobs",
    }
    assert row["machine"] == socket.gethostname()
    assert row["version"] == "9.9.9"
    assert row["durations"] == {"a.pdf": 1.23}  # round(1.23456, 2)
    assert row["wall_seconds"] == 2.3  # round(2.345, 1)
    assert row["iteration"] is None  # CLI runs carry no iteration
    assert row["power"] is None  # unmeasured — the key stays present (stable schema)
    assert row["run_id"] is None  # roadmap 126: unstamped callers read as None (no backfill)
    assert row["jobs"] is None  # roadmap 137: unstamped callers read as None (no backfill)


def test_build_row_jobs():
    """jobs defaults to None and an explicit value rides through (roadmap 137)."""
    assert _sample_row()["jobs"] is None
    assert _sample_row(jobs=4)["jobs"] == 4


def test_build_row_power_section():
    """power measurements derive energy_wh + pages_per_kwh (item 43)."""
    row = _sample_row(
        power={"cpu_w": 30.0, "gpu_w": 20.0, "total_w": 50.0,
               "seconds": 72.0, "source": "rapl+nvidia"},
        page_count=10,
    )
    p = row["power"]
    assert p["energy_wh"] == 1.0           # 50 W × 72 s / 3600
    assert p["pages_per_kwh"] == 10000.0   # 10 pages / 0.001 kWh
    assert p["total_w"] == 50.0 and p["source"] == "rapl+nvidia"
    # Without a page count the Wh figure stands alone.
    assert "pages_per_kwh" not in _sample_row(power=p, page_count=None)["power"]


def test_build_row_power_unusable():
    """No power, zero total, or garbage values → the power section is None."""
    assert _sample_row()["power"] is None
    assert _sample_row(power={"total_w": 0, "seconds": 10.0})["power"] is None
    assert _sample_row(power={"total_w": "garbage"})["power"] is None


def test_build_row_iteration_for_bench():
    """bench.py rows carry the 1-based iteration field."""
    row = _sample_row(iteration=2)
    assert row["iteration"] == 2


def test_build_row_scope():
    """scope defaults to "run" (roadmap 63); an explicit "file" rides through."""
    assert _sample_row()["scope"] == "run"
    assert _sample_row(scope="file")["scope"] == "file"


# ── append / load ───────────────────────────────────────────────────────

def test_append_load_roundtrip(tmp_path):
    """append_row + load_rows round-trip; blank and malformed lines are skipped."""
    hist = tmp_path / "nested" / "history.jsonl"  # parent folders are created
    append_row(hist, _sample_row())
    append_row(hist, _sample_row(page_count=None))
    with open(hist, "a", encoding="utf-8") as f:
        f.write("\nnot-json\n")  # torn/corrupt line — must not break loading
    rows = load_rows(hist)
    assert len(rows) == 2
    assert rows[0]["version"] == "9.9.9"
    assert rows[1]["page_count"] is None


def test_load_rows_missing_file(tmp_path):
    """A missing history file loads as empty (never raises)."""
    assert load_rows(tmp_path / "nope.jsonl") == []


# ── repo-root detection + path resolution ──────────────────────────────

def test_find_repo_root(tmp_path, monkeypatch):
    """find_repo_root walks up to the pyproject.toml marker; absent → None.

    B69: the None probe is hermetic — the real ancestor walk escapes
    tmp_path into /tmp and /, so whether it finds a marker depends on the
    environment (a checkout ancestor or a stray pyproject.toml makes the
    probe flaky). Stubbing the marker check pins the marker to the fixture.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\n")
    assert find_repo_root(repo / "pdfs_to_epub") == repo
    assert find_repo_root(repo) == repo

    # B69: seal the ancestor walk — the marker exists only at the fixture
    # (resolved, so a symlinked tmp ancestor still compares correctly).
    marker = str((repo / "pyproject.toml").resolve())
    monkeypatch.setattr(Path, "is_file", lambda self: str(self) == marker)
    assert find_repo_root(tmp_path / "elsewhere") is None


def test_resolve_history_path_priority(tmp_path, monkeypatch):
    """explicit PATH > repo-root benchmarks/history.jsonl > <output_dir>/history.jsonl."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\n")

    # Explicit PATH wins over everything.
    assert resolve_history_path(explicit=str(tmp_path / "custom.jsonl"), output_dir=tmp_path) == \
        tmp_path / "custom.jsonl"
    # An explicit directory gets history.jsonl appended.
    assert resolve_history_path(explicit=str(tmp_path)) == tmp_path / "history.jsonl"
    assert resolve_history_path(explicit=str(tmp_path) + "/") == tmp_path / "history.jsonl"

    # Repo-root beats output_dir when no explicit path is given.
    assert resolve_history_path(repo_root=repo, output_dir=tmp_path / "out") == \
        repo / "benchmarks" / "history.jsonl"

    # No repo → output_dir fallback; neither → cwd fallback.
    monkeypatch.setattr(benchlog, "find_repo_root", lambda start: None)
    assert resolve_history_path(output_dir=tmp_path / "out") == tmp_path / "out" / "history.jsonl"
    assert resolve_history_path() == Path.cwd() / "benchmarks" / "history.jsonl"


def test_resolve_history_path_auto_finds_real_repo():
    """Without injection, the auto-detection finds this checkout's repo root."""
    path = resolve_history_path()
    assert path == REPO / "benchmarks" / "history.jsonl"


# ── hardware fingerprint + page counts ──────────────────────────────────

def test_fingerprint_shape(monkeypatch):
    """fingerprint() merges hardware.py detection with the platform string."""
    monkeypatch.setattr(hardware, "detect_hardware", lambda: {
        "cores": 8, "model": "test cpu", "ram_mb": 32768, "vram_mb": 4096,
        "gpu_name": "test gpu", "gpu_vendor": "AMD",
        "npu": None, "mlx": False,
    })
    monkeypatch.setattr(platform, "detect_platform", lambda: "linux")
    fp = benchlog.fingerprint()
    assert fp == {"os": "linux", "cores": 8, "cpu": "test cpu", "ram_mb": 32768,
                  "vram_mb": 4096, "gpu": "test gpu", "gpu_vendor": "AMD",
                  "npu": None, "mlx": False}


def _real_pdf(pages: int, path: Path) -> Path:
    """Write a real `pages`-page PDF via pypdfium2 (page-count probes need one).

    pypdfium2 is the optional `metadata` extra — importorskip so a
    dev-only venv skips the probe test instead of failing collection.
    """
    pdfium = pytest.importorskip("pypdfium2")
    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(612, 792)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def test_page_count_for(tmp_path):
    """page_count_for counts real pages, honours page_range, None on failure."""
    pdf = _real_pdf(3, tmp_path / "src" / "a.pdf")
    assert page_count_for([pdf]) == 3
    assert page_count_for([pdf], [1, 2]) == 2  # requested range only
    assert page_count_for([pdf], [3]) == 1
    # The placeholder stub (b"%PDF-1.4") fails to open → None, never a partial sum.
    assert page_count_for([touch_pdf(tmp_path / "stub.pdf")]) is None


def test_record_file_row(tmp_path):
    """record_file_row appends one scope-"file" row (roadmap 63): the file's
    duration in both durations and wall_seconds, a probed page_count, and the
    caller's hw fingerprint — no power section (the sampler is run-level)."""
    pdf = _real_pdf(4, tmp_path / "src" / "book.pdf")
    hist = tmp_path / "hist.jsonl"
    hw = {"os": "linux", "cores": 8}
    out = record_file_row(version="9.9.9", backend="surya", source="/src",
                          output_dir=tmp_path / "out", pdf=pdf, rel="book.pdf",
                          seconds=12.5, hw=hw, explicit=hist, run_id="rid-file")
    assert out == hist
    rows = load_rows(hist)
    assert len(rows) == 1
    row = rows[0]
    assert row["scope"] == "file"
    assert row["run_id"] == "rid-file"  # roadmap 126: the invocation's id stamps the row
    assert row["jobs"] is None  # roadmap 137: per-file rows carry the key (unstamped)
    assert row["pdfs"] == 1 and row["total"] == 1 and row["converted"] == 1
    assert row["durations"] == {"book.pdf": 12.5}
    assert row["wall_seconds"] == 12.5
    assert row["page_count"] == 4  # probed from the real PDF
    assert row["hw"] == hw  # the caller's fingerprint, not a re-probe
    assert row["power"] is None  # per-file rows carry timing only
    # An unreadable source still records the duration — page_count degrades to None.
    stub = touch_pdf(tmp_path / "src" / "stub.pdf")
    record_file_row(version="9.9.9", backend="surya", source="/src",
                    output_dir=tmp_path / "out", pdf=stub, rel="stub.pdf",
                    seconds=3.0, hw=hw, explicit=hist)
    assert load_rows(hist)[1]["page_count"] is None


# ── report formatting (pure) ────────────────────────────────────────────

def test_format_report_groups_and_stats():
    """Per-machine latest + wall mean/min/max + s/page throughput."""
    rows = [
        _sample_row(wall_seconds=10.0, page_count=5, machine="host-a"),    # older
        _sample_row(wall_seconds=20.0, page_count=5, machine="host-a"),    # latest
        _sample_row(wall_seconds=30.0, page_count=15, machine="host-b"),
        _sample_row(wall_seconds=40.0, page_count=None, machine="host-b"),  # no throughput
    ]
    report = format_report(rows)
    # Machine grouping, latest-run identity (same ts within one second → the
    # later-inserted row is latest; stable sort makes this deterministic).
    assert "host-a: 2 run(s)" in report
    assert "host-b: 2 run(s)" in report
    host_a_seg = report.split("host-a:")[1].split("host-b:")[0]
    host_b_seg = report.split("host-b:")[1]
    assert "wall 20.0 s" in host_a_seg
    # mean/min/max over host-a's walls: mean 15.0, min 10.0, max 20.0.
    assert "mean 15.0 s | min 10.0 s | max 20.0 s" in host_a_seg
    # Throughput: host-a (10/5 + 20/5)/2 = 3.0 s/page; host-b 30/15 = 2.0 s/page
    # (the 40 s row has no page count and is excluded).
    assert "mean 3.0 s/page" in host_a_seg
    assert "mean 2.0 s/page" in host_b_seg


def test_format_report_energy_line():
    """Rows that measured power add the mean energy + pages/kWh line (item 43)."""
    rows = [
        _sample_row(machine="m1", power={"cpu_w": 30.0, "gpu_w": 20.0, "total_w": 50.0,
                                          "seconds": 72.0, "source": "rapl+nvidia"},
                    page_count=10),
        _sample_row(machine="m1"),  # no power — excluded from the mean
    ]
    report = format_report(rows)
    assert "energy: mean 1.00 Wh | pages/kWh mean 10000.0" in report


def test_format_report_scope_grouping():
    """Per-file rows (roadmap 63) aggregate separately and never enter the
    run-row statistics; rows predating the scope key read as "run"."""
    run_a = _sample_row(machine="m1", wall_seconds=10.0, page_count=5)
    run_b = _sample_row(machine="m1", wall_seconds=30.0, page_count=10)
    file_a = _sample_row(machine="m1", wall_seconds=6.0, page_count=3,
                         durations={"f1.pdf": 6.0}, scope="file")
    file_b = _sample_row(machine="m1", wall_seconds=14.0, page_count=7,
                         durations={"f2.pdf": 14.0}, scope="file")
    # A machine with only per-file rows renders without a run segment.
    only_file = _sample_row(machine="m2", wall_seconds=8.0, page_count=4,
                            durations={"x.pdf": 8.0}, scope="file")
    report = format_report([run_a, run_b, file_a, file_b, only_file])
    assert "(2 run + 3 per-file)" in report  # header counts both scopes
    m1_seg = report.split("m1:")[1].split("m2:")[0]
    assert "m1: 2 run(s) + 2 per-file row(s)" in report
    # The run stats ignore the file rows: mean (10+30)/2 = 20.0, not (10+30+6+14)/4.
    assert "mean 20.0 s | min 10.0 s | max 30.0 s" in m1_seg
    # Throughput over run rows only: 10/5 + 30/10 → mean 2.5 s/page.
    assert "mean 2.5 s/page" in m1_seg
    # The per-file aggregate: mean (6/3 + 14/7)/2 = 2.0 s/page; total 20 s.
    assert "per-file: 2 file(s) | mean 2.0 s/page (2 with known pages) | total 20 s (0.01 h)" in m1_seg
    m2_seg = report.split("m2:")[1]
    assert "m2: 0 run(s) + 1 per-file row(s)" in report
    assert "per-file: 1 file(s) | mean 2.0 s/page (1 with known pages) | total 8 s" in m2_seg
    assert "latest:" not in m2_seg  # no run rows → no run identity line


def test_format_report_scope_default_reads_as_run():
    """Rows without a scope key (predating roadmap 63) are run rows."""
    legacy = _sample_row(machine="m1", wall_seconds=12.0, page_count=6)
    legacy.pop("scope")  # the pre-63 shape
    report = format_report([legacy])
    assert "m1: 1 run(s)" in report
    assert "per-file" not in report


def test_format_report_empty():
    """Empty history renders a placeholder, never raises."""
    assert format_report([]) == "(no rows)"


# ── Per-machine jobs recommendation (roadmap 148) ───────────────────────

def _jr_row(jobs: Any, wall: float, pdfs: int, machine: str = "testbox") -> dict:
    """A minimal history row for the recommendation probe (machine default)."""
    return {"machine": machine, "jobs": jobs, "wall_seconds": wall, "pdfs": pdfs}


def test_jobs_recommendation_finds_best_variant():
    """Two measured variants on this machine: the lower-mean jobs value is
    recommended (iteration averaging over wall times), and the message names
    both means plus the current value — guidance, never a clamp."""
    rows = [
        _jr_row(1, 100.0, 6), _jr_row(1, 80.0, 6),   # mean 90
        _jr_row(2, 60.0, 6), _jr_row(2, 40.0, 6),    # mean 50 → best
    ]
    msg = jobs_recommendation(rows, "testbox", 1)
    assert msg is not None
    assert "jobs=2 fastest" in msg
    assert "50s mean vs 90s at jobs=1" in msg
    assert "guidance only" in msg
    assert "this run uses jobs=1" in msg


def test_jobs_recommendation_silent_when_current_is_best():
    """The current jobs value is already the measured best — no news."""
    rows = [_jr_row(2, 50.0, 6), _jr_row(4, 90.0, 6)]
    assert jobs_recommendation(rows, "testbox", 2) is None


def test_jobs_recommendation_silent_on_thin_history():
    """Empty, single-variant, and other-machine-only histories stay silent."""
    assert jobs_recommendation([], "testbox", 1) is None
    # One variant only — nothing to compare.
    assert jobs_recommendation([_jr_row(2, 50.0, 6)], "testbox", 1) is None
    # Two variants but on another machine — this machine's history is empty.
    rows = [_jr_row(2, 50.0, 6, machine="other"), _jr_row(4, 90.0, 6, machine="other")]
    assert jobs_recommendation(rows, "testbox", 1) is None


def test_jobs_recommendation_corpus_guard():
    """Wall times only compare within one corpus size: the most frequent
    pdfs count wins, and a tie breaks to the smaller corpus (deterministic
    over row order)."""
    # Majority corpus (pdfs=6, 3 rows) beats the minority (pdfs=3, 2 rows):
    # the jobs=2 win inside the majority corpus drives the pick even though
    # a faster jobs=8 row exists in the minority corpus.
    rows = [
        _jr_row(2, 50.0, 6), _jr_row(4, 90.0, 6), _jr_row(2, 60.0, 6),
        _jr_row(8, 10.0, 3), _jr_row(1, 100.0, 3),
    ]
    msg = jobs_recommendation(rows, "testbox", 1)
    assert msg is not None
    assert "jobs=2 fastest" in msg
    # Tie on frequency (2 vs 2): the smaller corpus (pdfs=3) wins, so the
    # jobs=8 row inside it drives the recommendation.
    rows_tie = [_jr_row(2, 50.0, 6), _jr_row(4, 90.0, 6),
                _jr_row(8, 10.0, 3), _jr_row(1, 100.0, 3)]
    msg2 = jobs_recommendation(rows_tie, "testbox", 1)
    assert msg2 is not None
    assert "jobs=8 fastest" in msg2


def test_jobs_recommendation_unmeasured_current_value():
    """The current jobs value has no measured variant — the message names
    the best and states the gap explicitly."""
    rows = [_jr_row(2, 50.0, 6), _jr_row(4, 90.0, 6)]
    msg = jobs_recommendation(rows, "testbox", 3)
    assert msg is not None
    assert "jobs=2 fastest" in msg
    assert "no measured variant at jobs=3" in msg
    assert "this run uses jobs=3" in msg


def test_jobs_recommendation_malformed_rows_ignored():
    """Rows with unusable fields are skipped, not fatal: non-int jobs,
    bool jobs, zero/negative wall, zero/negative pdfs, missing machine
    match under a named machine."""
    rows = [
        {"machine": "testbox", "jobs": "2", "wall_seconds": 50.0, "pdfs": 6},
        {"machine": "testbox", "jobs": True, "wall_seconds": 40.0, "pdfs": 6},
        {"machine": "testbox", "jobs": 2, "wall_seconds": 0, "pdfs": 6},
        {"machine": "testbox", "jobs": 2, "wall_seconds": -5.0, "pdfs": 6},
        {"machine": "testbox", "jobs": 2, "wall_seconds": 50.0, "pdfs": 0},
        _jr_row(4, 90.0, 6),
        _jr_row(2, 30.0, 6),
    ]
    msg = jobs_recommendation(rows, "testbox", 1)
    # Only the two well-formed rows (jobs=4 @90, jobs=2 @30) survive.
    assert msg is not None
    assert "jobs=2 fastest" in msg


# ── CLI end-to-end ──────────────────────────────────────────────────────

@pytest.fixture
def bench_env(monkeypatch, tmp_path):
    """A one-PDF source + settings + neutralized conda/EPUB for CLI runs."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "a.pdf")
    return src, mk_settings_file(tmp_path)


def _slow_convert(md, tmp_path, delay=0.12):
    """A process_pdf fake that sleeps `delay` then reports converted."""
    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        time.sleep(delay)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": "a.pdf", "stem": "a",
                "md_file": str(md), "epub_file": str(tmp_path / "a.epub"),
                "already_converted": False}
    return fake_process


def test_cli_benchmark_appends_history_row(monkeypatch, bench_env, tmp_path, capsys):
    """--benchmark PATH appends one schema-conformant row and logs the location."""
    src, sf = bench_env
    hist = tmp_path / "hist.jsonl"
    monkeypatch.setattr(pipeline, "process_pdf",
                        _slow_convert(tmp_path / "out" / "a" / "a.md", tmp_path))
    rc = main(["--benchmark", str(hist), "--settings", str(sf), "--jobs", "4",
               str(src), str(tmp_path / "out")])
    assert rc == 0
    captured = capsys.readouterr()
    err = captured.err
    assert f"Benchmark: appended history row to {hist}" in err
    rows = load_rows(hist)
    # Roadmap 63: one per-file row (appended as the file completes) plus the
    # run-end row — same file, distinguished by the scope marker.
    assert len(rows) == 2
    file_row = next(r for r in rows if r.get("scope") == "file")
    row = next(r for r in rows if r.get("scope", "run") == "run")
    assert file_row["scope"] == "file"
    assert file_row["pdfs"] == 1 and file_row["total"] == 1 and file_row["converted"] == 1
    assert set(file_row["durations"]) == {"a.pdf"}
    assert file_row["wall_seconds"] >= 0.1  # the fake process slept 0.12 s
    assert file_row["power"] is None  # per-file rows carry timing only
    assert row["backend"] == "surya"
    assert row["source"] == str(src)
    assert row["output"] == str(tmp_path / "out")
    assert row["pages"] == "all"
    assert row["pdfs"] == 1
    assert set(row["durations"]) == {"a.pdf"}
    assert row["durations"]["a.pdf"] >= 0.1  # the fake process slept 0.12 s
    assert row["wall_seconds"] >= 0.1
    assert row["converted"] == 1
    assert row["failed"] == 0
    assert row["failures"] == []
    assert row["iteration"] is None
    # Roadmap 126: both rows carry the invocation's run id, and the
    # RUN-START/RUN-END log delimiters name the same id — one id scopes
    # "this run" against the accumulated history ("ever").
    assert row["run_id"] and file_row["run_id"] == row["run_id"]
    # Roadmap 137: the run-end row carries the resolved --jobs value; the
    # per-file row carries the key unstamped (None — stable schema).
    assert row["jobs"] == 4
    assert file_row["jobs"] is None
    out = captured.out
    assert f"[RUN-START] {row['run_id']}" in out
    assert f"[RUN-END] {row['run_id']}" in out
    assert f"rows in {hist}" in out  # the delimiter names the written history
    assert set(row["hw"]) == {"os", "cores", "cpu", "ram_mb", "vram_mb", "gpu",
                              "gpu_vendor", "npu", "mlx"}


def test_cli_run_delimiters_without_benchmark(monkeypatch, bench_env, tmp_path, capsys):
    """Roadmap 126: the RUN-START/RUN-END delimiters carry the run id on
    every normal run — --benchmark off included (the id scopes the run in
    logs/monitoring even when no history rows are written)."""
    src, sf = bench_env
    monkeypatch.setattr(pipeline, "process_pdf",
                        _slow_convert(tmp_path / "out" / "a" / "a.md", tmp_path))
    rc = main(["--settings", str(sf), str(src), str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    start = [line for line in out.splitlines() if line.startswith("[RUN-START]")]
    end = [line for line in out.splitlines() if line.startswith("[RUN-END]")]
    assert len(start) == 1 and len(end) == 1
    rid = start[0].split()[1]
    assert end[0].startswith(f"[RUN-END] {rid} ")
    assert "rows in" not in end[0]  # no --benchmark → no history named
    assert "converted 1/1" in end[0]


def test_cli_benchmark_row_carries_power(monkeypatch, bench_env, tmp_path, capsys):
    """--benchmark runs sample power (item 43); the row carries the measurements."""
    import pdfs_to_epub.power as power_mod
    src, sf = bench_env
    hist = tmp_path / "hist.jsonl"
    monkeypatch.setattr(pipeline, "process_pdf",
                        _slow_convert(tmp_path / "out" / "a" / "a.md", tmp_path))

    class FakeSampler:
        """Test helper: a sampler returning fixed measurements."""

        def start(self) -> None:
            """Test helper: start."""

        def add_inactive(self, seconds: float) -> None:
            """Test helper: add_inactive."""

        def stop(self) -> dict:
            """Test helper: stop."""
            return {"cpu_w": 30.0, "gpu_w": 20.0, "total_w": 50.0,
                    "seconds": 42.0, "source": "rapl+nvidia"}

    monkeypatch.setattr(power_mod, "PowerSampler", FakeSampler)
    rc = main(["--benchmark", str(hist), "--settings", str(sf), str(src), str(tmp_path / "out")])
    assert rc == 0
    rows = load_rows(hist)
    file_row = next(r for r in rows if r.get("scope") == "file")
    row = next(r for r in rows if r.get("scope", "run") == "run")
    # The power sampler is run-level (item 43): the run-end row carries it,
    # the per-file row (roadmap 63) does not.
    assert file_row["power"] is None
    assert row["power"]["source"] == "rapl+nvidia"
    assert row["power"]["total_w"] == 50.0
    assert row["power"]["energy_wh"] == pytest.approx(50.0 * 42.0 / 3600.0, abs=0.01)


def test_cli_json_per_pdf_carries_seconds(monkeypatch, bench_env, tmp_path, capsys):
    """--json per_pdf entries carry the measured per-file seconds."""
    src, sf = bench_env
    monkeypatch.setattr(pipeline, "process_pdf",
                        _slow_convert(tmp_path / "out" / "a" / "a.md", tmp_path))
    rc = main(["--json", "--settings", str(sf), str(src), str(tmp_path / "out")])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["per_pdf"][0]["status"] == "converted"
    assert data["per_pdf"][0]["seconds"] >= 0.1


def test_cli_human_summary_lists_durations(monkeypatch, bench_env, tmp_path, capsys):
    """The human summary prints per-file durations and per-line timings."""
    src, sf = bench_env
    monkeypatch.setattr(pipeline, "process_pdf",
                        _slow_convert(tmp_path / "out" / "a" / "a.md", tmp_path))
    rc = main(["--settings", str(sf), str(src), str(tmp_path / "out")])
    assert rc == 0
    out = capsys.readouterr().out
    assert "Per-file durations:" in out
    assert "a.pdf:" in out
    assert "[CONVERT] a.pdf (" in out  # the completion line carries the timing


def test_cli_benchmark_skipped_on_dry_run(monkeypatch, bench_env, tmp_path, capsys):
    """A dry run measures nothing — no history row is appended."""
    src, sf = bench_env
    hist = tmp_path / "hist.jsonl"
    main(["--benchmark", str(hist), "--dry-run", "--settings", str(sf),
          str(src), str(tmp_path / "out")])
    assert not hist.exists()


def test_cli_benchmark_without_source_errors(monkeypatch):
    """--benchmark with no source directory is a usage error (exit 2)."""
    rc = main(["--benchmark"])
    assert rc == 2


def test_cli_bench_report_formats_history(monkeypatch, tmp_path, capsys):
    """--bench-report PATH prints the per-machine trend report; missing file → exit 2."""
    hist = tmp_path / "hist.jsonl"
    append_row(hist, _sample_row(machine="m1", wall_seconds=10.0, page_count=5))
    append_row(hist, _sample_row(machine="m1", wall_seconds=20.0, page_count=5))
    rc = main(["--bench-report", str(hist)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "m1: 2 run(s)" in out
    assert "wall: mean 15.0 s | min 10.0 s | max 20.0 s" in out
    assert "throughput: mean 3.0 s/page" in out

    missing = main(["--bench-report", str(tmp_path / "nope.jsonl")])
    assert missing == 2

    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    rc = main(["--bench-report", str(empty)])
    assert rc == 0
    assert "No benchmark rows" in capsys.readouterr().out


def test_cli_jobs_recommendation_in_main(monkeypatch, bench_env, tmp_path, capsys):
    """Roadmap 148 end-to-end: main() surfaces the per-machine jobs
    recommendation on stderr when the machine's benchmark history measured
    a different jobs value faster (the explicit --benchmark PATH resolves
    to the same history the run would write), and stays silent when the
    current value is already the measured best — guidance, never a clamp
    (rc 0 either way)."""
    src, _sf = bench_env
    monkeypatch.setattr(socket, "gethostname", lambda: "testbox")
    hist = tmp_path / "hist.jsonl"
    # One JSON object per line — the JSONL shape load_jsonl parses (a
    # single array line would be skipped as non-dict).
    hist.write_text(json.dumps(_jr_row(2, 50.0, 6)) + "\n"
                + json.dumps(_jr_row(4, 90.0, 6)) + "\n")
    # Current jobs=1 (unmeasured): the message names the measured best.
    sfile = mk_settings_file(tmp_path, "jobs: 1\n")
    rc = main(["--dry-run", "--benchmark", str(hist), "--settings", str(sfile),
               str(src), str(tmp_path / "out")])
    assert rc == 0
    err = capsys.readouterr().err
    assert "jobs=2 fastest" in err
    assert "no measured variant at jobs=1" in err
    # Current jobs=2 (the measured best): silent.
    sfile2 = mk_settings_file(tmp_path, "jobs: 2\n")
    rc = main(["--dry-run", "--benchmark", str(hist), "--settings", str(sfile2),
               str(src), str(tmp_path / "out2")])
    assert rc == 0
    assert "measured jobs=" not in capsys.readouterr().err


# ── bench.py harness ────────────────────────────────────────────────────

def _load_bench_module():
    """Load the repo-root bench.py as a module (its imports are lazy inside main())."""
    spec = importlib.util.spec_from_file_location("bench_under_test", REPO / "bench.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_bench_py_one_row_per_iteration(monkeypatch, tmp_path):
    """bench.py --runs 2 appends two rows with iteration 1 and 2 (shared schema)."""
    bench = _load_bench_module()
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "a.pdf")
    hist = tmp_path / "hist.jsonl"

    def fake_run_pipeline(source_dir, output_dir, parallel, dpi, *a, **k):
        """Test helper: fake_run_pipeline."""
        return {"total": 1, "converted": 1, "skipped": 0, "failed": 0,
                "durations": {"a.pdf": 1.5}, "failures": []}

    monkeypatch.setattr(pipeline, "run_pipeline", fake_run_pipeline)
    monkeypatch.setattr(settings_mod, "load_settings", lambda **kw: {})
    monkeypatch.setattr(benchlog, "fingerprint", lambda: {"os": "linux"})
    monkeypatch.setattr(bench, "HISTORY", hist)
    monkeypatch.setattr(sys, "argv", ["bench.py", "--source", str(src),
                                      "--runs", "2", "--output", str(tmp_path / "out"),
                                      "--no-repeat-clean"])
    assert bench.main() == 0
    rows = load_rows(hist)
    assert len(rows) == 2
    assert [r["iteration"] for r in rows] == [1, 2]
    assert rows[0]["durations"] == {"a.pdf": 1.5}
    assert rows[0]["backend"] == "surya"  # resolved default via settings
    assert rows[0]["hw"] == {"os": "linux"}
    assert rows[0]["page_count"] is None  # stub PDF — pypdfium2 cannot open it


def test_bench_py_jobs_sweep(monkeypatch, tmp_path, capsys):
    """bench.py --jobs-sweep 1,2 runs one CLI pass per variant with an
    isolated settings file (jobs key only) and a per-variant output dir;
    each variant's run-end row carries that variant's jobs value and a
    distinct run id (roadmap 141, riding 137/126)."""
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    bench = _load_bench_module()
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "a.pdf")
    hist = tmp_path / "hist.jsonl"

    def fake_process(pdf, source, output, *a, **k):
        """Convert the one PDF."""
        md = output / "a" / "a.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": "a.pdf", "stem": "a",
                "md_file": str(md), "epub_file": str(tmp_path / "a.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", fake_process)
    monkeypatch.setattr(bench, "HISTORY", hist)
    monkeypatch.setattr(sys, "argv", ["bench.py", "--source", str(src),
                                      "--output", str(tmp_path / "out"),
                                      "--jobs-sweep", "1,2"])
    assert bench.main() == 0
    assert "jobs-sweep variant 1" in capsys.readouterr().out
    rows = load_rows(hist)
    run_rows = [r for r in rows if r.get("scope", "run") == "run"]
    assert sorted(r["jobs"] for r in run_rows) == [1, 2]
    assert len({r["run_id"] for r in run_rows}) == 2  # one id per variant
    # per-variant output dirs carry the converted book
    assert (tmp_path / "out" / "jobs-1" / "a" / "a.md").exists()
    assert (tmp_path / "out" / "jobs-2" / "a" / "a.md").exists()
    # isolated settings carry only the jobs key (no leftover values)
    assert (tmp_path / "out" / "jobs-1.settings.yml").read_text().strip() == "jobs: 1"


def test_bench_py_jobs_sweep_validation(monkeypatch, tmp_path):
    """Roadmap 141: invalid values and --runs alongside --jobs-sweep are
    usage errors (rc 2)."""
    bench = _load_bench_module()
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "a.pdf")
    monkeypatch.setattr(bench, "HISTORY", tmp_path / "hist.jsonl")
    monkeypatch.setattr(sys, "argv", ["bench.py", "--source", str(src),
                                      "--jobs-sweep", "1,abc"])
    assert bench.main() == 2
    monkeypatch.setattr(sys, "argv", ["bench.py", "--source", str(src),
                                      "--runs", "3", "--jobs-sweep", "1,2"])
    assert bench.main() == 2