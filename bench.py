#!/usr/bin/env python3
"""bench.py — Benchmark the pipeline (item 14).

Runs a fixture tree through pdfs_to_epub.pipeline N times and appends one
JSON row to benchmarks/history.jsonl per run (timestamp, seconds, counts,
CPU/RAM/VRAM columns collected by hardware.py).

Usage:
    python3 bench.py --source samples --runs 3 --output /tmp/bench-out
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent
HISTORY = REPO / "benchmarks" / "history.jsonl"


def build_row(runs: int, seconds: float, total: int, converted: int, failed: int,
              hardware: dict, source: str, output: str) -> dict:
    """Assemble one history row (pure — easy to test)."""
    return {
        "ts": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": str(source),
        "output": str(output),
        "runs": runs,
        "seconds": round(seconds, 3),
        "total": total,
        "converted": converted,
        "failed": failed,
        "cores": hardware.get("cores"),
        "ram_mb": hardware.get("ram_mb"),
        "vram_mb": hardware.get("vram_mb"),
        "gpu": hardware.get("gpu_name") or hardware.get("model"),
    }


def main() -> int:
    """Entry point: parse args, run the pipeline, append one history row."""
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

    from pdfs_to_epub.pipeline import hardware_json, run_pipeline

    output = args.output or (args.source / "bench-out")
    hw = hardware_json()

    t0 = time.time()
    total = converted = failed = 0
    for i in range(args.runs):
        if not args.no_repeat_clean and output.exists():
            import shutil
            shutil.rmtree(output)
        try:
            result = run_pipeline(args.source, output, args.parallel or 1, args.dpi or 96,
                                  explicit_output=True)
        except Exception as e:
            print(f"Error: run {i + 1}/{args.runs} failed: {e}", file=sys.stderr)
            return 1
        total += result.get("total", 0)
        converted += result.get("converted", 0)
        failed += result.get("failed", 0)
    seconds = time.time() - t0

    row = build_row(args.runs, seconds, total, converted, failed, hw, args.source, output)
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    with open(HISTORY, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    print(f"Appended row to {HISTORY}: {row}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
