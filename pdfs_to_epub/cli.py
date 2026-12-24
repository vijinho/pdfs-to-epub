"""pdfs-to-epub CLI — Convert PDFs to Markdown + EPUB3 books.

Thin orchestration layer over pdfs_to_epub.pipeline:
  - conda activation (if marker_single is not already available)
  - window-pausing (sleep until midnight when outside the processing window)
  - background EPUB jobs (non-blocking, waited at the end)

Usage:
    pdfs-to-epub [options] <source_dir> [output_dir]
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

CONDA_ENV = "markerpdf"

# Window name → end hour (exclusive). All windows start at midnight.
WINDOWS = {
    "default": 7,    # 00:00–06:59
    "economy7": 8,   # 00:00–07:59
    "off": 24,       # no pause
    "none": 24,
}


def _version() -> str:
    """Return the package version: importlib.metadata, then git describe, then fallback."""
    try:
        from importlib.metadata import version
        return version("pdfs-to-epub")
    except Exception:
        logger.debug("importlib.metadata version failed", exc_info=True)
    try:
        out = subprocess.check_output(
            ["git", "-C", str(Path(__file__).resolve().parent.parent), "describe", "--tags", "--always"],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
        if out:
            return out
    except Exception:
        logger.debug("git describe failed", exc_info=True)
    return "unknown"


def _activate_conda() -> None:
    """Activate the markerpdf conda env if marker_single is not already in PATH (marker backend only)."""
    from .conda import activate_conda_env

    if os.environ.get("CONDA_DEFAULT_ENV") == CONDA_ENV:
        return
    if shutil.which("marker_single"):
        return
    print(f"Not in conda env '{CONDA_ENV}' — attempting to activate…", file=sys.stderr)
    if activate_conda_env(CONDA_ENV):
        print(f"Activated conda env '{CONDA_ENV}'.", file=sys.stderr)
    else:
        print("WARNING: could not activate conda env — continuing anyway.", file=sys.stderr)
        print(f"         Activate the env manually: conda activate {CONDA_ENV}", file=sys.stderr)
    if not shutil.which("marker_single"):
        print("WARNING: marker_single not found in PATH — OCR will likely fail.", file=sys.stderr)




def _setup_report() -> dict:
    """Probe the environment and return a report dict (B3: setup/doctor)."""
    from .hardware import (
        detect_cpu_cores,
        detect_gpu_vendor_and_name,
        detect_ram_mb,
        detect_vram_mb,
    )
    from .platform import detect_platform

    hw = {}
    try:
        _, gpu = detect_gpu_vendor_and_name()
        hw = {"cores": detect_cpu_cores(), "ram_mb": detect_ram_mb(), "vram_mb": detect_vram_mb(), "gpu": gpu}
    except Exception:
        logger.debug("hardware probe failed", exc_info=True)

    tools = []

    def _check(name, required, hint, cmd=None):
        path = shutil.which(cmd or name)
        tools.append({"tool": name, "required": required, "status": "ok" if path else "missing",
                      "path": path, "hint": hint})

    _check("python3", True, "Install Python 3.10+", "python3")
    _check("marker_single", True, "conda activate markerpdf  (conda create -y -n markerpdf python=3.11 && pip install marker-pdf torch)")
    _check("pandoc", True, "sudo apt-get install pandoc (or brew/choco/pkg)")
    _check("epubcheck", False, "Optional EPUB validation")
    _check("conda", False, "Install miniconda/mambaforge")
    try:
        import pypdfium2  # noqa: F401
        tools.append({"tool": "pypdfium2", "required": False, "status": "ok", "path": None, "hint": ""})
    except ImportError:
        tools.append({"tool": "pypdfium2", "required": False, "status": "missing", "path": None, "hint": "pip install pypdfium2"})
    try:
        import torch  # noqa: F401
        tools.append({"tool": "torch", "required": False, "status": "ok", "path": None, "hint": ""})
    except ImportError:
        tools.append({"tool": "torch", "required": False, "status": "missing", "path": None, "hint": "pip install torch"})

    return {
        "platform": detect_platform(),
        "python": sys.version.split()[0],
        "cores": hw.get("cores"), "ram_mb": hw.get("ram_mb"),
        "gpu": hw.get("gpu"), "vram_mb": hw.get("vram_mb"),
        "tools": tools,
    }


def _print_setup_report(report: dict) -> None:
    print(f"Platform:  {report['platform']}")
    print(f"Python:    {report['python']}")
    if report.get("cores"):
        print(f"Hardware:  {report['cores']} cores, {report['ram_mb']} MB RAM, {report.get('gpu') or 'no GPU'} ({report.get('vram_mb') or 0} MB VRAM)")
    print()
    print(f"{'Tool':<16}{'Status':<10}{'Hint'}")
    for t in report["tools"]:
        mark = "✓" if t["status"] == "ok" else "✗"
        print(f"{mark} {t['tool']:<14}{t['status']:<10}{t['hint']}")


def _window_bounds(args_window: str, settings: dict) -> tuple[str, int, int | None]:
    """Return (name, window_end_hour, settings_start_hour).

    When --window is left at its default ("off") and settings enable
    running_hours, honor settings.start_hour/stop_hour instead of no window.
    """
    if args_window != "off":
        return args_window, WINDOWS[args_window], None
    if settings.get("running_hours_enabled"):
        start = settings.get("start_hour")
        stop = settings.get("stop_hour")
        return "settings", int(stop) if stop is not None else 8, int(start) if start is not None else 0
    return args_window, WINDOWS[args_window], None


def _wait_for_window(window_end_hour: int, dry_run: bool, count: int, total: int, skipped: int,
                     start_hour: int | None = None) -> None:
    """Sleep until the processing window opens if the current time is outside it."""
    if dry_run:
        return
    now = datetime.now()
    in_window = True
    if start_hour is None:
        # Midnight-start window: 00:00–(end-1):59
        in_window = now.hour < window_end_hour
        wait_secs = None
        if not in_window:
            seconds_since_midnight = now.hour * 3600 + now.minute * 60 + now.second
            wait_secs = 86400 - seconds_since_midnight
    else:
        # Settings window: start..stop, wrapping midnight (e.g. 22–6)
        start = start_hour
        stop = window_end_hour
        if start == stop:
            in_window = True
        elif start < stop:
            in_window = start <= now.hour < stop
        else:
            in_window = now.hour >= start or now.hour < stop
        wait_secs = None
        if not in_window:
            # Time until the window next opens
            if now.hour < start:
                wait_secs = (start - now.hour) * 3600 - now.minute * 60 - now.second
            else:
                wait_secs = (start - now.hour) % 24 * 3600 - now.minute * 60 - now.second
                if wait_secs < 0:
                    wait_secs += 86400
    if in_window:
        return
    remaining = total - count - skipped
    print(f"  [PAUSE] Converted {count} file(s) this window.")
    print(f"          {remaining} PDF(s) remaining in queue.")
    if start_hour is None:
        print(f"          Outside processing window (00:00–{window_end_hour - 1:02d}:59). Sleeping {wait_secs // 3600}h {(wait_secs % 3600) // 60}m…")
    else:
        print(f"          Outside processing window ({start_hour:02d}:00–{window_end_hour:02d}:00). Sleeping {wait_secs // 3600}h {(wait_secs % 3600) // 60}m…")
    _interruptible_sleep(wait_secs)


_stop_requested = False


def _interruptible_sleep(wait_secs: int) -> None:
    """Sleep in short intervals, honoring SIGINT/SIGTERM so Ctrl-C exits promptly."""
    global _stop_requested
    def _handler(sig, frame):
        global _stop_requested
        _stop_requested = True
    old_int = signal.signal(signal.SIGINT, _handler)
    old_term = signal.signal(signal.SIGTERM, _handler)
    try:
        remaining = wait_secs
        while remaining > 0 and not _stop_requested:
            step = min(1.0, remaining)
            time.sleep(step)
            remaining -= step
    finally:
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)


def _make_epub_bg(md_file: Path, epub_file: Path, strict_epub: bool = False) -> subprocess.Popen:
    """Launch a background EPUB job (non-blocking)."""
    cmd = [sys.executable, "-m", "pdfs_to_epub.epub", str(md_file), "--output", str(epub_file)]
    if strict_epub:
        cmd.append("--strict-epub")
    return subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert PDFs to Markdown + EPUB3 books.",
        epilog="Example: pdfs-to-epub --window economy7 /path/to/pdfs ./output",
    )
    parser.add_argument("source_dir", type=Path, nargs="?", default=None,
                        help="Folder containing the PDFs (or a single PDF file)")
    parser.add_argument("output_dir", type=Path, nargs="?", default=None,
                        help="Folder for Markdown files (default: <source>/output)")
    parser.add_argument("--window", choices=sorted(WINDOWS), default="off",
                        help="Processing window: off (no pause, default), default (00:00–06:59), economy7 (00:00–07:59)")
    parser.add_argument("--parallel", type=int, default=None,
                        help="SURYA_INFERENCE_PARALLEL (default: auto-detected)")
    parser.add_argument("--dpi", type=int, default=None,
                        help="SURYA OCR/LAYOUT/DETECTOR DPI (default: 96)")
    parser.add_argument("--detector-batch-size", type=int, default=None,
                        help="DETECTOR_BATCH_SIZE (default: auto-detected)")
    parser.add_argument("--output", type=Path, default=None,
                        help="Output directory for Markdown files (default: <source>/output)")
    parser.add_argument("--settings", type=Path, default=None,
                        help="Path to settings.yaml (default: ~/.config/pdfs-to-epub/settings.yaml)")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be done without doing it")
    parser.add_argument("--verbose", "-v", action="store_true", help="Print extra debug output")
    parser.add_argument("--version", "-V", action="store_true", help="Print the version and exit")
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable JSON summary to stdout")
    parser.add_argument("--strict-epub", action="store_true", help="Fail the EPUB job if epubcheck reports ERROR/FATAL")
    parser.add_argument("--ocr-backend", default=None, metavar="NAME",
                        help="OCR backend (default: settings.yaml ocr_backend, else 'marker')")
    parser.add_argument("--setup", action="store_true", help="Check + report environment and exit")
    parser.add_argument("--snapshot", action="store_true",
                        help="Record the current environment into the lockfile and exit")
    parser.add_argument("--verify", action="store_true",
                        help="Diff live environment against the lockfile; exit 0 match / 1 required drift / 2 optional-only drift")
    parser.add_argument("--verify-restore", action="store_true",
                        help="Print exact reinstall commands for drifting tools (never modifies anything; refuses mid-run)")
    parser.add_argument("--lock", type=Path, default=None,
                        help="Path to environment.lock (default: <repo root>/environment.lock)")
    args = parser.parse_args(argv)

    if args.version:
        print(f"pdfs-to-epub {_version()}")
        return 0

    if args.setup:
        report = _setup_report()
        if args.json:
            from .json_utils import emit_json
            emit_json(report)
        else:
            _print_setup_report(report)
        required_missing = any(t["required"] and t["status"] != "ok" for t in report["tools"])
        optional_missing = any(not t["required"] and t["status"] != "ok" for t in report["tools"])
        if required_missing:
            return 1
        if optional_missing:
            return 2
        return 0

    if args.snapshot or args.verify or args.verify_restore:
        from .verify import (
            LOCKFILE_NAME,
            load_lock,
            mid_run_check,
            probe_environment,
            restore_commands,
            verify_environment,
            write_lock,
        )

        lock_path = args.lock or (Path(__file__).resolve().parent.parent / LOCKFILE_NAME)
        if args.snapshot:
            try:
                data = probe_environment()
                write_lock(lock_path, data)
            except Exception as e:
                print(f"Error: could not snapshot environment: {e}", file=sys.stderr)
                return 2
            print(f"Snapshot recorded: {lock_path}")
            return 0

        lock = load_lock(lock_path)
        if not lock:
            print(f"Error: lockfile missing or unreadable: {lock_path} — run --snapshot first.", file=sys.stderr)
            return 2

        if args.verify_restore:
            from .settings import load_settings

            output = None
            try:
                output = load_settings().get("output_dir")
            except Exception:
                output = None
            if output:
                mid = mid_run_check(Path(output))
                if mid:
                    print(f"Error: conversion appears in progress in {mid['output_dir']} ({mid['pending']} pending) — refusing to print restore commands.", file=sys.stderr)
                    return 1
            for line in restore_commands(lock):
                print(line)
            return 0

        result = verify_environment(lock)
        for m in result["mismatches"]:
            kind = m["kind"].upper()
            print(f"[{kind}] {m['key']}: {m['detail']}")
        if result["status"] == "match":
            print("Environment matches lockfile.")
            return 0
        print(f"Environment drift ({result['status']}): {len(result['mismatches'])} mismatch(es)")
        return 1 if result["status"] == "drift" else 2

    if args.source_dir is None:
        parser.print_help()
        return 0

    # When --json, suppress human-readable output (warnings still go to stderr)
    def _print(*a, **kw):
        if not args.json:
            print(*a, **kw)

    from .json_utils import emit_json
    from .pipeline import find_pdfs, process_pdf
    from .progress import load_progress, set_status
    from .settings import resolve_context

    # Resolve source directory (must exist before the facade can resolve the output)
    source = args.source_dir
    if source.is_file():
        source = source.parent
    source = source.resolve()
    if not source.exists():
        print(f"Error: Source directory '{source}' does not exist.", file=sys.stderr)
        return 1

    # Option resolution (CLI option > env var > settings.yaml > auto-detect),
    # via the shared facade — one place resolves settings, backend, hardware,
    # and the validated output dir for the CLI, pipeline, and GUI.
    env_parallel = os.environ.get("SURYA_INFERENCE_PARALLEL")
    env_batch = os.environ.get("DETECTOR_BATCH_SIZE")
    overrides: dict = {}
    if args.parallel is not None:
        overrides["parallel"] = args.parallel
    elif env_parallel:
        overrides["parallel"] = int(env_parallel)
    if args.detector_batch_size is not None:
        overrides["detector_batch_size"] = args.detector_batch_size
    elif env_batch:
        overrides["detector_batch_size"] = int(env_batch)
    if args.dpi is not None:
        overrides["dpi"] = args.dpi
    if args.ocr_backend:
        overrides["ocr_backend"] = args.ocr_backend
    if args.strict_epub:
        overrides["strict_epub"] = True

    try:
        ctx = resolve_context(
            source, args.output_dir or args.output,
            settings_file=args.settings, overrides=overrides,
        )
    except ValueError as e:
        # Unknown backend -> 2; output refusal -> 1 (same contract as before)
        msg = str(e)
        print(f"Error: {msg}", file=sys.stderr)
        return 2 if "OCR backend" in msg else 1

    settings = ctx["settings"]
    backend = ctx["backend"]
    backend_name = ctx["backend_name"]
    if backend_name == "marker":
        _activate_conda()
    elif not backend.is_available():
        print(f"WARNING: OCR backend '{backend_name}' is not available — OCR will likely fail.", file=sys.stderr)

    cores = ctx["cores"]
    ram = ctx["ram_mb"]
    vram = ctx["vram_mb"]
    gpu = ctx["gpu_name"]
    parallel = ctx["parallel"]
    detector_batch_size = ctx["detector_batch_size"]
    dpi = ctx["dpi"]
    keep_markdown = ctx["keep_markdown"]
    strict_epub = ctx["strict_epub"]
    output = ctx["output_dir"]
    explicit_output = ctx["explicit_output"]

    # Thread counts — respect existing env vars, otherwise use all cores
    for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        if not os.environ.get(var):
            os.environ[var] = str(cores)

    if not args.dry_run:
        output.mkdir(parents=True, exist_ok=True)
    window_name, window_end_hour, settings_start = _window_bounds(args.window, settings)

    _print(f"Hardware:  {cores} CPU cores, {ram} MB RAM, {gpu} ({vram} MB VRAM)")
    _print(f"Threads:   OMP/MKL/OPENBLAS = {cores} (cores: {cores})")
    _print(f"OCR:       {backend_name}")
    _print(f"Parallel:  {parallel}  |  Detector batch: {detector_batch_size}  |  DPI: {dpi}")
    _print()
    _print(f"Source:  {source}")
    _print(f"Output:  {output}")
    if not explicit_output:
        _print("EPUBs:   same folder as source PDF (default)")
    if settings_start is None:
        _print(f"Window:  {window_name} (00:00–{window_end_hour - 1:02d}:59)")
    else:
        _print(f"Window:  settings ({settings_start:02d}:00–{window_end_hour:02d}:00)")
    _print()

    # Main processing loop
    pdfs = find_pdfs(source)
    total = len(pdfs)
    progress = load_progress(output)
    already = sum(1 for p in pdfs if (output / p.relative_to(source).parent / p.stem / f"{p.stem}.md").exists())

    _print("=== Phase 1: Converting PDFs to Markdown (OCR) ===")
    _print()
    _print(f"Found {total} PDF(s) in {source}")
    _print(f"Already converted: {already} / {total}")
    _print()

    count = 0
    skipped = 0
    window_count = 0
    total_converted = 0
    epub_procs: list[tuple[subprocess.Popen, str]] = []
    per_pdf: list[dict] = []
    failures: list[dict] = []
    generated_markdowns: list[Path] = []

    for pdf in pdfs:
        _wait_for_window(window_end_hour, args.dry_run, window_count, total, skipped, settings_start)
        if _stop_requested:
            _print("\nInterrupted — exiting.")
            break

        # Resume: skip PDFs marked done; retry pending/failed;
        # fall back to the Markdown-existence check for untracked PDFs
        key = str(pdf)
        status = progress.get(key)
        if status == "done":
            skipped += 1
            per_pdf.append({"pdf": str(pdf.relative_to(source)), "status": "skipped"})
            _print()
            _print("━" * 64)
            _print(f"  [SKIPPED] {pdf.relative_to(source)} (already done)")
            continue

        result = process_pdf(
            pdf, source, output,
            parallel, dpi, detector_batch_size, cores,
            explicit_output, args.dry_run, args.verbose,
            backend=backend,
        )

        status = result["status"]
        rel_path = result["rel_path"]
        md_file = result["md_file"]
        epub_file = result["epub_file"]

        _print()
        _print("━" * 64)

        if status == "dry-run":
            if result["already_converted"]:
                skipped += 1
                per_pdf.append({"pdf": rel_path, "status": "skipped"})
                _print(f"  [DRY-RUN] would skip (already converted) and generate EPUB: {Path(epub_file).name}")
            else:
                count += 1
                per_pdf.append({"pdf": rel_path, "status": "pending"})
                _print(f"  [DRY-RUN] would run {backend_name} OCR on: {rel_path}")
                _print(f"  [DRY-RUN] would inject PDF metadata into {Path(md_file).name}")
                _print(f"  [DRY-RUN] would generate EPUB: {Path(epub_file).name}")
            continue

        if status == "skipped":
            skipped += 1
            set_status(output, key, "done")
            per_pdf.append({"pdf": rel_path, "status": "skipped"})
            _print(f"  [SKIPPED] {rel_path}")
            epub_procs.append((_make_epub_bg(Path(md_file), Path(epub_file), strict_epub), rel_path))
            continue

        if status == "failed":
            set_status(output, key, "failed")
            per_pdf.append({"pdf": rel_path, "status": "failed"})
            failures.append({"pdf": rel_path, "error": result.get("error", "OCR failed")})
            _print(f"  [WARN]    {rel_path} — OCR failed")
            continue

        # status == "converted"
        count += 1
        window_count += 1
        total_converted += 1
        set_status(output, key, "done")
        per_pdf.append({"pdf": rel_path, "status": "converted"})
        _print(f"  [CONVERT] {rel_path}")
        epub_procs.append((_make_epub_bg(Path(md_file), Path(epub_file), strict_epub), rel_path))
        generated_markdowns.append(Path(md_file))

    # Wait for background EPUB jobs
    _print()
    _print("━" * 64)
    _print()
    epub_failures = 0
    if args.dry_run:
        _print("Dry run — no EPUB generation.")
    else:
        _print("Waiting for EPUB generation (up to 3 hours)…")
        for proc, rel in epub_procs:
            try:
                proc.wait(timeout=3 * 3600)
                rc = proc.returncode
            except subprocess.TimeoutExpired:
                proc.kill()
                rc = -1
            if rc != 0:
                epub_failures += 1
                failures.append({"pdf": rel, "error": f"epub failed (exit {rc})"})
        if epub_failures:
            print(f"WARNING: {epub_failures} EPUB job(s) failed.", file=sys.stderr)

    # Delete intermediary Markdown for files created this run, unless kept
    if not keep_markdown and not args.dry_run and generated_markdowns:
        folders = {md.parent for md in generated_markdowns}
        deleted = 0
        for folder in folders:
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
                deleted += 1
            outer = folder.parent
            if outer.is_dir():
                try:
                    if not any(outer.iterdir()):
                        outer.rmdir()
                except OSError:
                    pass
        _print(f"Deleted {deleted} intermediary markdown folder(s).")

    # Summary
    _print()
    _print("━" * 64)
    _print()
    if args.dry_run:
        _print("✅ Dry run complete — nothing was converted.")
        _print(f"   Would convert:     {count}")
        _print(f"   Already converted: {skipped}")
    else:
        _print("✅ Conversion complete!")
        _print(f"   Total converted:   {total_converted}")
        _print(f"   Skipped (done):    {skipped}")
    _print(f"   This window:       {window_count}")
    _print()
    if explicit_output:
        _print(f"   EPUBs saved to:    {output}")
    else:
        _print("   EPUBs saved to:    same folder as source PDF (default)")
    _print(f"   Markdowns:         {source} → {output} (organized)")
    _print("━" * 64)

    if _stop_requested:
        _print("Interrupted.")
        return 130
    if args.json:
        emit_json({
            "total": total,
            "converted": total_converted,
            "skipped": skipped,
            "failed": len(failures),
            "epub_failures": epub_failures,
            "window_count": window_count,
            "per_pdf": per_pdf,
            "failures": failures,
        })

    return 0


if __name__ == "__main__":
    sys.exit(main())
