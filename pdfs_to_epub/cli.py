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
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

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
        pass
    try:
        out = subprocess.check_output(
            ["git", "-C", str(Path(__file__).resolve().parent.parent), "describe", "--tags", "--always"],
            stderr=subprocess.DEVNULL, text=True,
        ).strip()
        if out:
            return out
    except Exception:
        pass
    return "unknown"


def _activate_conda() -> None:
    """Activate the markerpdf conda env if marker_single is not already in PATH (marker backend only)."""
    if os.environ.get("CONDA_DEFAULT_ENV") == CONDA_ENV:
        return
    if shutil.which("marker_single"):
        return
    print(f"Not in conda env '{CONDA_ENV}' — attempting to activate…", file=sys.stderr)
    home = Path.home()
    conda_sh = None
    for candidate in [
        home / "miniconda3/etc/profile.d/conda.sh",
        home / "anaconda3/etc/profile.d/conda.sh",
        home / "miniforge3/etc/profile.d/conda.sh",
        home / "mambaforge/etc/profile.d/conda.sh",
        home / ".conda/etc/profile.d/conda.sh",
    ]:
        if candidate.exists():
            conda_sh = candidate
            break
    if conda_sh is None:
        conda_bin = shutil.which("conda")
        if conda_bin:
            try:
                base = subprocess.check_output([conda_bin, "info", "--base"], text=True).strip()
                candidate = Path(base) / "etc/profile.d/conda.sh"
                if candidate.exists():
                    conda_sh = candidate
            except Exception:
                pass
    if conda_sh is None:
        print("WARNING: conda not found — continuing anyway.", file=sys.stderr)
        return
    # Activate in a subprocess: conda activate does not persist to this process,
    # so we prepend the env's bin dir to PATH instead.
    try:
        env_bin = subprocess.check_output(
            ["bash", "-c", f"source {conda_sh} && conda activate {CONDA_ENV} && echo $CONDA_PREFIX"],
            text=True,
        ).strip()
        if env_bin:
            bin_dir = str(Path(env_bin) / "bin")
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
            print(f"Activated conda env '{CONDA_ENV}'.", file=sys.stderr)
    except Exception:
        print("WARNING: could not activate conda env — continuing anyway.", file=sys.stderr)
    if not shutil.which("marker_single"):
        print("WARNING: marker_single not found in PATH — OCR will likely fail.", file=sys.stderr)
        print(f"         Activate the env manually: conda activate {CONDA_ENV}", file=sys.stderr)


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
    time.sleep(wait_secs)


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
    args = parser.parse_args(argv)

    if args.version:
        print(f"pdfs-to-epub {_version()}")
        return 0

    if args.source_dir is None:
        parser.print_help()
        return 0

    # When --json, suppress human-readable output (warnings still go to stderr)
    def _print(*a, **kw):
        if not args.json:
            print(*a, **kw)

    from .json_utils import emit_json
    from .ocr import get_backend, resolve_backend_name
    from .pipeline import find_pdfs, hardware_json, process_pdf, settings_json
    from .progress import load_progress, set_status

    # Hardware detection
    hw = hardware_json()
    cores = hw["cores"]
    ram = hw["ram_mb"]
    vram = hw["vram_mb"]
    gpu = hw["gpu_name"]
    hw_parallel = hw["parallel"]
    hw_batch = hw["detector_batch_size"]

    # Settings.yaml defaults (CLI option > env var > settings.yaml > auto-detect)
    settings = settings_json(args.settings) if args.settings else settings_json()
    env_parallel = os.environ.get("SURYA_INFERENCE_PARALLEL")
    env_batch = os.environ.get("DETECTOR_BATCH_SIZE")

    backend_name = resolve_backend_name(settings, args.ocr_backend)
    try:
        backend = get_backend(backend_name)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if backend_name == "marker":
        _activate_conda()
    elif not backend.is_available():
        print(f"WARNING: OCR backend '{backend_name}' is not available — OCR will likely fail.", file=sys.stderr)

    parallel = args.parallel or (int(env_parallel) if env_parallel else None) or settings.get("parallel") or hw_parallel
    detector_batch_size = args.detector_batch_size or (int(env_batch) if env_batch else None) or settings.get("detector_batch_size") or hw_batch
    dpi = args.dpi if args.dpi is not None else (settings.get("dpi") or 96)
    keep_markdown = settings.get("keep_markdown", True)
    strict_epub = bool(settings.get("strict_epub", False)) or bool(args.strict_epub)

    # Thread counts — respect existing env vars, otherwise use all cores
    for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        if not os.environ.get(var):
            os.environ[var] = str(cores)

    # Resolve source and output directories
    source = args.source_dir
    if source.is_file():
        source = source.parent
    source = source.resolve()
    if not source.exists():
        print(f"Error: Source directory '{source}' does not exist.", file=sys.stderr)
        return 1

    output = args.output_dir or args.output or settings.get("output_dir") or (source / "output")
    if args.dry_run:
        output = Path(output)
    else:
        output = Path(output).resolve()
        output.mkdir(parents=True, exist_ok=True)

    explicit_output = bool(args.output_dir or args.output or settings.get("output_dir"))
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
    epub_procs: list[subprocess.Popen] = []
    per_pdf: list[dict] = []
    failures: list[dict] = []
    generated_markdowns: list[Path] = []

    for pdf in pdfs:
        _wait_for_window(window_end_hour, args.dry_run, window_count, total, skipped, settings_start)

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
            epub_procs.append(_make_epub_bg(Path(md_file), Path(epub_file), strict_epub))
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
        epub_procs.append(_make_epub_bg(Path(md_file), Path(epub_file), strict_epub))
        generated_markdowns.append(Path(md_file))

    # Wait for background EPUB jobs
    _print()
    _print("━" * 64)
    _print()
    if args.dry_run:
        _print("Dry run — no EPUB generation.")
    else:
        _print("Waiting for EPUB generation (up to 3 hours)…")
        epub_failures = 0
        for proc in epub_procs:
            try:
                proc.wait(timeout=3 * 3600)
                if proc.returncode != 0:
                    epub_failures += 1
            except subprocess.TimeoutExpired:
                epub_failures += 1
                proc.kill()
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

    if args.json:
        emit_json({
            "total": total,
            "converted": total_converted,
            "skipped": skipped,
            "failed": len(failures),
            "window_count": window_count,
            "per_pdf": per_pdf,
            "failures": failures,
        })

    return 0


if __name__ == "__main__":
    sys.exit(main())
