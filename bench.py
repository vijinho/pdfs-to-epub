#!/usr/bin/env python3
"""bench.py — Benchmark the pipeline (roadmap items 14 + 20).

Runs a fixture tree through pdfs_to_epub.pipeline N times and appends one
JSON row per iteration to benchmarks/history.jsonl (timestamp, machine,
version, hardware fingerprint, backend, source/output, page spec + count,
per-file durations, wall time, counts, failures, and an `iteration` field).

The row schema is shared with the CLI's --benchmark flag via
pdfs_to_epub/benchlog.py — one history shape across both harnesses. This
script stays the deliberate N-iteration harness; the CLI flag is the
opportunistic single-run collector.

Usage:
    python3 bench.py --source samples --runs 3 --output /tmp/bench-out
"""
from __future__ import annotations

import argparse
import shutil
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent
HISTORY = REPO / "benchmarks" / "history.jsonl"


def main() -> int:
    """Entry point: parse args, run the pipeline once per iteration, append one row each."""
    parser = argparse.ArgumentParser(description="Benchmark the pdfs-to-epub pipeline.")
    parser.add_argument("--source", type=Path, required=True, help="Fixture tree to run")
    parser.add_argument("--output", type=Path, default=None, help="Output dir (default: <source>/bench-out)")
    parser.add_argument("--runs", type=int, default=1, help="Number of pipeline runs (default: 1)")
    parser.add_argument("--parallel", type=int, default=None)
    parser.add_argument("--dpi", type=int, default=None)
    parser.add_argument("--no-repeat-clean", action="store_true",
                        help="Do not wipe the output dir between runs")
    args = parser.parse_args()

    if args.runs < 1:
        print("Error: --runs must be >= 1", file=sys.stderr)
        return 2
    if not args.source.exists():
        print(f"Error: source not found: {args.source}", file=sys.stderr)
        return 2

    from pdfs_to_epub.benchlog import append_row, build_row, fingerprint, page_count_for
    from pdfs_to_epub.ocr import resolve_backend_name
    from pdfs_to_epub.pipeline import find_pdfs, run_pipeline
    from pdfs_to_epub.settings import load_settings
    from pdfs_to_epub.version import version as _version

    output = args.output or (args.source / "bench-out")
    # One fingerprint per invocation — the hardware does not change mid-run.
    hw = fingerprint()
    # Roadmap 126: one run id per harness invocation — all N iteration rows
    # carry it (the `iteration` field still distinguishes them), so the whole
    # harness pass is scoped as one run against earlier history.
    run_id = uuid.uuid4().hex
    # Record the backend the pipeline will actually resolve (settings/default).
    backend = resolve_backend_name(load_settings())
    pdfs = find_pdfs(args.source)

    for i in range(args.runs):
        # Wipe between iterations by default so each run measures fresh work,
        # not cache skips (--no-repeat-clean keeps the output for inspection).
        if not args.no_repeat_clean and output.exists():
            shutil.rmtree(output)
        t0 = time.time()
        try:
            result = run_pipeline(args.source, output, args.parallel or 1, args.dpi or 96,
                                  explicit_output=True)
        except Exception as e:
            print(f"Error: run {i + 1}/{args.runs} failed: {e}", file=sys.stderr)
            return 1
        wall = time.time() - t0

        # One row per iteration (item 20): the `iteration` field distinguishes
        # them inside the shared history schema.
        row = build_row(
            version=_version(), backend=backend, source=str(args.source), output=str(output),
            pages="all", page_count=page_count_for(pdfs), pdfs=len(pdfs),
            durations=result.get("durations", {}), wall_seconds=wall,
            total=result.get("total", 0), converted=result.get("converted", 0),
            skipped=result.get("skipped", 0), failed=result.get("failed", 0),
            failures=result.get("failures", []),
            hw=hw, iteration=i + 1, run_id=run_id,
        )
        append_row(HISTORY, row)
        print(f"Appended iteration {i + 1}/{args.runs} to {HISTORY}: "
              f"{row['wall_seconds']} s, {row['converted']}/{row['total']} converted")
    return 0


if __name__ == "__main__":
    sys.exit(main())