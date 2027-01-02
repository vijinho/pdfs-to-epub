"""pdfs-to-epub CLI — Convert PDFs to Markdown + EPUB3 books.

Purpose: the thin command-line orchestration layer over pdfs_to_epub.pipeline.
It does not do OCR or EPUB assembly itself; it wires the pieces together:
  - conda activation (if surya_ocr is not already available)
  - window-pausing (sleep until midnight when outside the processing window)
  - background EPUB jobs (non-blocking, waited at the end)
  - environment snapshot/verify/restore (lockfile-based doctor)
  - setup/doctor report, dry-run, JSON summary output

Inputs: one source folder (or a single PDF file), optional output folder,
optional settings.yml, plus CLI flags (--window, --parallel, --jobs, --dpi, --dry-run,
--json, --calibre, --setup, --snapshot, --verify, etc.).

Outputs: organized Markdown files under the output dir, EPUBs saved next to the
source PDF (default) or in the explicit output dir, a .progress.json resume file
in the output dir, and a human-readable (or --json machine-readable) summary.

Pipeline position: this is the entry point (`pdfs-to-epub` console script) that
calls pipeline.process_pdf (OCR + metadata injection) and epub_jobs for EPUB
builds; it sits above pipeline/ and below the console-script wrapper.

Usage:
    pdfs-to-epub [options] <source_dir> [output_dir]
"""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from .constants import CONDA_ENV
from .epub_jobs import launch_epub_job, retry_failed_epubs, run_completion_hook, wait_with_progress
from .paths import RECONVERT_REASONS  # roadmap 95: canonical reconvert-reason vocabulary
from .pipeline import cover_for
from .validation import (
    check_dpi,
    check_lang,
    check_parallel,
    resolve_existing_file,
)
from .version import version as _canonical_version
from .walltime_policy import DEFAULT_MAX_HOURS  # roadmap 89: per-book wall-time cap default
from .window_hours import WINDOWS, in_window, seconds_until_open, settings_bounds

logger = logging.getLogger(__name__)


def _version() -> str:
    """Canonical project version — cli's entry point for the version string.

    Delegates to version.version (the canonical owner, moved to
    pdfs_to_epub/version.py in the cohesion pass), passing this module's
    derived repo root and this module's subprocess probe so the version tests'
    patches of ``cli.__file__`` and ``cli.subprocess`` drive the derivation
    unchanged. The body lives outside cli so the GUI worker and bench.py can
    import version.version directly instead of pulling in the whole CLI module.
    """
    return _canonical_version(Path(__file__).resolve().parent.parent,
                              check_output=subprocess.check_output)


def _activate_conda() -> None:
    """Activate the pdfs-to-epub conda env if surya_ocr is not already in PATH (surya backend only)."""
    from .conda import ensure_surya_env
    from .surya_worker import surya_ocr_path

    if os.environ.get("CONDA_DEFAULT_ENV") == CONDA_ENV:
        # Already inside the pdfs-to-epub env — no activation needed.
        return
    if surya_ocr_path():
        # surya_ocr resolves from the current environment — nothing to do.
        return
    print(f"Not in conda env '{CONDA_ENV}' — attempting to activate…", file=sys.stderr)
    if ensure_surya_env():
        print(f"Activated conda env '{CONDA_ENV}'.", file=sys.stderr)
    else:
        # Activation failed — continue anyway; the warning below flags the likely OCR failure.
        print("WARNING: could not activate conda env — continuing anyway.", file=sys.stderr)
        print(f"         Activate the env manually: conda activate {CONDA_ENV}", file=sys.stderr)
    if not surya_ocr_path():
        # Final check: warn loudly because OCR will almost certainly fail.
        print("WARNING: surya_ocr not found — OCR will likely fail.", file=sys.stderr)




def _setup_report() -> dict[str, Any]:
    """Probe the environment and return a report dict (B3: setup/doctor)."""
    from .pipeline import hardware_json
    from .platform import detect_platform

    hw = {}
    try:
        dj = hardware_json()
        hw = {"cores": dj["cores"], "ram_mb": dj["ram_mb"], "vram_mb": dj["vram_mb"], "gpu": dj["gpu_name"]}
    except Exception:
        # Hardware probe is best-effort — report proceeds without CPU/GPU details.
        logger.debug("hardware probe failed", exc_info=True)

    tools = []

    def _check(name: str, required: bool, hint: str, cmd: str | None = None) -> None:
        """Record one tool's presence (or absence) in the tools list."""
        path = shutil.which(cmd or name)
        tools.append({"tool": name, "required": required, "status": "ok" if path else "missing",
                      "path": path, "hint": hint})

    def _check_surya() -> None:
        """Record surya_ocr's presence via the conda-env resolution."""
        from .surya_worker import surya_ocr_path
        path = surya_ocr_path()
        tools.append({"tool": "surya_ocr", "required": True,
                      "status": "ok" if path else "missing",
                      "path": path,
                      "hint": "conda activate pdfs-to-epub  (conda create -y -n pdfs-to-epub python=3.12 && pip install surya-ocr)"})

    _check("python3", True, "Install Python 3.10+", "python3")
    _check_surya()
    _check("pandoc", True, "install pandoc: pacman (Arch/CachyOS), apt-get (Debian/Ubuntu), or brew (macOS)")
    _check("epubcheck", False, "Optional EPUB validation")
    _check("conda", False, "Install miniconda/mambaforge")
    try:
        import pypdfium2  # noqa: F401
        tools.append({"tool": "pypdfium2", "required": False, "status": "ok", "path": None, "hint": ""})
    except ImportError:
        # Optional rasterizer missing — record as optional-missing with an install hint.
        tools.append({"tool": "pypdfium2", "required": False, "status": "missing", "path": None, "hint": "pip install pypdfium2"})
    _check("llama-server", False, "Build llama.cpp with ROCm: https://github.com/ggml-org/llama.cpp — put llama-server on PATH")

    return {
        "version": _version(),
        "platform": detect_platform(),
        "python": sys.version.split()[0],
        "cores": hw.get("cores"), "ram_mb": hw.get("ram_mb"),
        "gpu": hw.get("gpu"), "vram_mb": hw.get("vram_mb"),
        "tools": tools,
    }


def _print_setup_report(report: dict[str, Any]) -> None:
    """Human-readable setup/doctor report (version, platform, python, hw, tools)."""
    print(f"Version:   {report.get('version', 'unknown')}")
    print(f"Platform:  {report['platform']}")
    print(f"Python:    {report['python']}")
    if report.get("cores"):
        # Only print the hardware line when the probe succeeded.
        print(f"Hardware:  {report['cores']} cores, {report['ram_mb']} MB RAM, {report.get('gpu') or 'no GPU'} ({report.get('vram_mb') or 0} MB VRAM)")
    print()
    print(f"{'Tool':<16}{'Status':<10}{'Hint'}")
    for t in report["tools"]:
        mark = "✓" if t["status"] == "ok" else "✗"
        print(f"{mark} {t['tool']:<14}{t['status']:<10}{t['hint']}")


def _info_report() -> dict[str, Any]:
    """Build the OS/arch/CPU/RAM/GPU/NPU/MLX detection report (shared source of truth)."""
    from .hardware import detect_arch, detect_hardware, gpu_backend_lib, gpu_enabled
    from .platform import detect_platform

    hw = detect_hardware()
    return {
        "os": detect_platform(),
        "arch": detect_arch(),
        "cpu": hw["model"],
        "cores": hw["cores"],
        "ram_mb": hw["ram_mb"],
        "gpu": hw["gpu_name"],
        "gpu_vendor": hw["gpu_vendor"],
        "vram_mb": hw["vram_mb"],
        "gpu_enabled": gpu_enabled(),
        "backend_lib": gpu_backend_lib(),
        "npu": hw.get("npu"),
        "mlx": hw.get("mlx"),
        "python": sys.version.split()[0],
    }


def _print_info(report: dict[str, Any]) -> None:
    """Human-readable detection table (the hardware-profiles table format)."""
    vram = report["vram_mb"]
    print(f"OS:          {report['os']}")
    print(f"Arch:        {report['arch']}")
    print(f"CPU:         {report['cpu']} ({report['cores']} cores)")
    print(f"RAM:         {report['ram_mb']} MB")
    print(f"GPU:         {report['gpu']} ({report['gpu_vendor']})")
    # Apple Silicon (roadmap 32): the VRAM probe reports unified memory as
    # the GPU-addressable pool — label the approximation where it is shown
    # (docs/user/surya.md §5 documents the same).
    vram_note = " (unified memory — approximation)" if vram and report["os"] == "macos" else ""
    print(f"VRAM:        {vram} MB{vram_note}" if vram else "VRAM:        (not probeable)")
    print(f"GPU enabled: {'yes' if report['gpu_enabled'] else 'no'}")
    print(f"Backend lib: {report['backend_lib'] or '(none found)'}")
    # Accelerator state (NPU/MLX) — report-only; the MLX opt-in and the
    # machine-class-conditional win are documented in docs/user/surya.md §7.
    npu = report.get("npu")
    print(f"NPU:         {npu}" if npu else "NPU:         (none detected)")
    if report.get("mlx"):
        print("MLX:         installed (opt-in via SURYA_INFERENCE_BACKEND=mlx — docs/user/surya.md §7)")
    else:
        print("MLX:         not installed")


def _gpu_not_enabled_warning(report: dict[str, Any] | None = None) -> str | None:
    """Warning text when a GPU is detected but not usable by the project.

    Returns None when no GPU is detected (nothing to warn about) or when the
    GPU is usable. The warning text mirrors the backend warning pattern:
    single-line, printed to stderr. Accelerator context (NPU/MLX) is appended
    so the "CPU will be used for inference" claim covers every accelerator
    path — an installed MLX stack is a real GPU path on Apple Silicon even
    when the ggml backend lib is missing (docs/user/surya.md §7).
    """
    report = report if report is not None else _info_report()
    name = (report.get("gpu") or "").strip()
    vendor = (report.get("gpu_vendor") or "").strip()
    if vendor == "unknown" and (not name or name == "unknown"):
        # Nothing attributable — do not invent a warning.
        return None
    if report.get("gpu_enabled"):
        return None
    label = f"{name or 'GPU'} ({vendor})" if vendor != "unknown" else (name or "GPU")
    warn = (f"WARNING: GPU {label} detected but not enabled for this project — "
            "GPU not being utilized; CPU will be used for inference. "
            "Check the llama.cpp ggml backend (ROCm/CUDA/Metal) and GPU drivers.")
    npu = (report.get("npu") or "").strip()
    if npu:
        warn += (f" NPU {npu} detected — not used by the OCR stack "
                 "(no NPU inference path yet).")
    if report.get("mlx"):
        warn += (" MLX is installed — opt-in GPU path on Apple Silicon "
                 "(SURYA_INFERENCE_BACKEND=mlx, docs/user/surya.md §7).")
    return warn


def _mlx_not_active_warning(report: dict[str, Any] | None = None) -> str | None:
    """Report-only nudge when Apple Silicon has MLX installed but it is not opted in.

    MLX is surya's experimental Apple Silicon backend; on the fleet M6 16 GB Mac
    it measured ~2.4x faster than the default llama.cpp stack (parity on the
    M1 Pro 32 GB) — docs/user/surya.md §7. Fires only when the GPU is enabled (the
    disabled case is already covered by _gpu_not_enabled_warning's MLX note).
    Two shapes: not opted in at all (nudge toward the opt-in), or opted in
    (`SURYA_INFERENCE_BACKEND=mlx`) but missing `SURYA_MLX_MODEL` — surya's MLX
    backend refuses to start without it (SpawnError per file), so the warning
    names the missing half of the opt-in instead of letting every file fail with
    a raw traceback (B41). Never blocks; one stderr line.
    """
    report = report if report is not None else _info_report()
    if report.get("os") != "macos":
        return None
    if not report.get("gpu_enabled"):
        return None  # GPU disabled — _gpu_not_enabled_warning covers the MLX note.
    if not report.get("mlx"):
        return None
    backend = os.environ.get("SURYA_INFERENCE_BACKEND", "").strip().lower()
    if backend == "mlx":
        # Opted in — but the model half is required for the backend to start.
        # Warn on the incomplete opt-in rather than silent per-file failures.
        if not os.environ.get("SURYA_MLX_MODEL", "").strip():
            return ("WARNING: SURYA_INFERENCE_BACKEND=mlx is set but SURYA_MLX_MODEL "
                    "is not — the MLX backend will fail on every file. Complete the "
                    "opt-in: export SURYA_MLX_MODEL (e.g. kltng/surya-ocr-2.5-mlx-8bit) "
                    "and HF_HUB_CACHE=\"$HOME/.cache/hf-mlx\" (docs/user/surya.md §7).")
        return None  # opted in and complete.
    return ("NOTE: MLX is installed but not active — it measured ~2.4x faster on "
            "the M6 16 GB Mac (parity on the M1 Pro 32 GB). Opt in via "
            "SURYA_INFERENCE_BACKEND=mlx + SURYA_MLX_MODEL (docs/user/surya.md §7).")


def _stale_parallel_warning(settings_file: str | Path | None = None) -> str | None:
    """Report-only nudge when settings.yml pins parallel below the hardware suggestion.

    settings.yml wins over auto-detection (precedence: CLI > env > settings.yml >
    auto). The pin is deliberate intent (auto-derived values are stripped on save —
    settings._strip_auto_derived), but it can go stale: pin parallel=2 on an old
    machine, upgrade the hardware, and the run stays silently slower. Fires only
    when the current hardware suggests at least twice the pinned value (a close
    pin or a pin above the suggestion is left alone). Warn-only, never blocks;
    one stderr line (mirrors _gpu_not_enabled_warning / _mlx_not_active_warning).
    """
    from .hardware import parallel_default
    from .settings import explicit_parallel

    pinned = explicit_parallel(settings_file)
    if pinned is None:
        return None
    suggested = parallel_default()
    if suggested < 2 * pinned:
        return None
    return (f"NOTE: settings.yml pins parallel={pinned} but the detected hardware "
            f"suggests {suggested} — remove the 'parallel' key to track hardware "
            "automatically (docs/user/settings.md).")


def _calibre_warning(settings: dict[str, Any]) -> str | None:
    """Report-only nudge when calibre is enabled but the target is unusable.

    The push is fire-and-forget at completion (a failure warns, never aborts —
    by design), so an unusable target (calibredb missing from PATH, library
    folder missing) would otherwise surface only after a long conversion, when
    every push fails. This checks once before any work starts (roadmap 110) —
    warn-only, never blocks; one stderr line (mirrors _stale_parallel_warning).
    """
    if not settings.get("calibre"):
        return None
    from .calibre import calibre_available
    if calibre_available():
        return None
    return ("WARNING: calibre is enabled but the target is unusable — "
            "calibredb not found in PATH, or the library folder is missing. "
            "EPUB pushes will warn at completion; install calibre or turn the "
            "calibre setting off.")


def _unknown_keys_warning(settings_file: str | Path | None = None) -> str | None:
    """Report-only nudge naming the settings.yml keys that were ignored.

    Unknown keys are dropped on load (settings.validate_settings) and erased
    on the next save (migrate_settings), so a typo'd key (e.g. 'parallelism'
    for 'parallel') does nothing with no feedback. This names them before any
    work starts (roadmap 114) — warn-only, never blocks; one stderr line
    (mirrors _stale_parallel_warning).
    """
    from .settings import unknown_keys

    unknown = unknown_keys(settings_file)
    if not unknown:
        return None
    return (f"NOTE: settings.yml carries unrecognized key(s): {', '.join(unknown)} "
            "— ignored, and dropped on the next save; check for typos "
            "(docs/user/settings.md).")


def _run_summary(source: Path, single_pdf: Path | None, pages_raw: str | None,
                 total: int, converted: int, skipped: int, failures: list[dict[str, Any]],
                 epub_failures: int, window_count: int, wall_seconds: float,
                 backend_name: str, gpu: str, vram: int, cores: int, gpu_enabled: bool,
                 backend_lib: str | None, python_ver: str, date: str,
                 quarantined: list[dict[str, Any]] | None = None,
                 power: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the machine-readable run summary shared by the markdown and --json outputs.

    power (item 43) is the PowerSampler measurement when a --benchmark run
    sampled it, None otherwise — the key is present either way (stable
    schema, mirroring quarantined).
    """
    return {
        "machine": socket.gethostname(),
        "date": date,
        "sample": single_pdf.name if single_pdf else f"{total} PDF(s) in {source.name}",
        "pages": pages_raw or "all",
        "total": total,
        "converted": converted,
        "skipped": skipped,
        "failed": len(failures),
        "epub_failures": epub_failures,
        "window_count": window_count,
        "wall_seconds": round(wall_seconds, 1),
        "backend": backend_name,
        "gpu": gpu,
        "vram_mb": vram,
        "cores": cores,
        "gpu_enabled": gpu_enabled,
        "backend_lib": backend_lib,
        "python": python_ver,
        # Inbox quarantine record (roadmap 38) — empty outside --inbox mode.
        "quarantined": quarantined or [],
        "power": power,
    }


def _markdown_summary(s: dict[str, Any]) -> str:
    """Render a copy/paste-ready markdown results table for docs/user/benchmarking.md.

    Appends an energy line (item 43) when the summary carries power
    measurements (--benchmark runs with a sampled source); the Wh figure is
    total_w × net seconds — pages/kWh lives in the history row and
    --bench-report, which know the page count.
    """
    gpu_cell = s["gpu"] or "(not detected)"
    if s["gpu_enabled"] is False and gpu_cell != "(not detected)" and gpu_cell != "unknown":
        gpu_cell = f"{gpu_cell} (GPU not enabled)"
    lib = s["backend_lib"] or "(none found)"
    row = (
        f"| {s['machine']} | {s['sample']} | {s['pages']} | {s['converted']} | "
        f"{s['failed']} | {s['epub_failures']} | {s['wall_seconds']} s | "
        f"{s['backend']} | {gpu_cell} | {lib} |"
    )
    lines = [
        "## Run summary",
        "",
        "| Machine | Sample | Pages | Converted | Failed | EPUB failures | Wall time | Backend | GPU | Backend lib |",
        "|---|---|---|---|---|---|---|---|---|---|",
        row,
    ]
    p = s.get("power")
    if isinstance(p, dict) and p.get("total_w"):
        energy_wh = float(p["total_w"]) * float(p.get("seconds") or 0) / 3600.0
        detail = []
        if p.get("cpu_w") is not None:
            detail.append(f"CPU {p['cpu_w']} W")
        if p.get("gpu_w") is not None:
            detail.append(f"GPU {p['gpu_w']} W")
        detail_s = f" ({' + '.join(detail)} avg)" if detail else ""
        lines.append("")
        lines.append(f"Energy: {energy_wh:.2f} Wh{detail_s} over {p.get('seconds')} s")
    return "\n".join(lines)


def _window_bounds(args_window: str, settings: dict[str, Any]) -> tuple[str, int, int | None]:
    """Return (name, window_end_hour, settings_start_hour).

    When --window is left at its default ("off") and settings enable
    running_hours, honor settings.start_hour/stop_hour instead of no window.
    """
    if args_window != "off":
        # Explicit CLI window wins over settings — map to end hour, no settings start.
        return args_window, WINDOWS[args_window], None
    sb = settings_bounds(settings)
    if sb is not None:
        # CLI left default but settings define a window — honor them.
        start, stop = sb
        return "settings", stop, start
    return args_window, WINDOWS[args_window], None


_JSON_MODE = False  # toggled by main() so module-level printers silence with --json


def _emit(*a: Any, **kw: Any) -> None:
    """Print human-readable output, silenced when --json is active."""
    if not _JSON_MODE:
        print(*a, **kw)


def _wait_for_window(window_end_hour: int, dry_run: bool, count: int, total: int, skipped: int,
                     start_hour: int | None = None) -> None:
    """Sleep until the processing window opens if the current time is outside it."""
    if dry_run:
        # Dry runs must never block — return immediately.
        return
    start = start_hour if start_hour is not None else 0
    now = datetime.now()
    if in_window(start, window_end_hour, now):
        # Already inside the window — no sleep needed.
        return
    wait_secs: int | None = seconds_until_open(start, window_end_hour, now)
    if wait_secs is None:  # unreachable in practice — guard, keep never-None
        return
    remaining = total - count - skipped
    _emit(f"  [PAUSE] Converted {count} file(s) this window.")
    _emit(f"          {remaining} PDF(s) remaining in queue.")
    if start_hour is None:
        _emit(f"          Outside processing window (00:00–{window_end_hour:02d}:00). Sleeping {wait_secs // 3600}h {(wait_secs % 3600) // 60}m…")
    else:
        _emit(f"          Outside processing window ({start_hour:02d}:00–{window_end_hour:02d}:00). Sleeping {wait_secs // 3600}h {(wait_secs % 3600) // 60}m…")
    _interruptible_sleep(wait_secs)


_stop_requested = False


def _interruptible_sleep(wait_secs: int) -> None:
    """Sleep in short intervals, honoring SIGINT/SIGTERM so Ctrl-C exits promptly."""
    global _stop_requested
    def _handler(sig: int, frame: Any) -> None:
        """Flag stop requested while the user waits out a --window interval."""
        global _stop_requested
        _stop_requested = True
    old_int = signal.signal(signal.SIGINT, _handler)
    old_term = signal.signal(signal.SIGTERM, _handler)
    try:
        remaining = float(wait_secs)
        while remaining > 0 and not _stop_requested:
            step = min(1.0, remaining)
            time.sleep(step)
            remaining -= step
    finally:
        # Restore original handlers so the loop can exit cleanly and Ctrl-C works normally afterwards.
        signal.signal(signal.SIGINT, old_int)
        signal.signal(signal.SIGTERM, old_term)


def _install_run_handlers() -> tuple[Any, Any]:
    """Install run-wide SIGINT/SIGTERM handlers; return the previous pair.

    B106: the stop handlers existed only during the --window sleep, so a
    SIGINT during conversion fell through to the default disposition — which
    a background launch (non-job-control shell) inherits as SIG_IGN, making
    `kill -INT` a no-op on those hosts while a foreground launch drains.
    Installing an explicit handler for the whole run makes the stop request
    host-independent; every blocking point polls the flag (run_state
    dispatch/drain + the EPUB wait), so a stop request drains instead of
    being ignored. Same install/restore shape as _interruptible_sleep, which
    nests inside it during the window pause.
    """
    def _handler(sig: int, frame: Any) -> None:
        """Flag the stop request — every blocking point of the run polls it."""
        global _stop_requested
        _stop_requested = True

    old_int = signal.signal(signal.SIGINT, _handler)
    old_term = signal.signal(signal.SIGTERM, _handler)
    return old_int, old_term


def _restore_run_handlers(previous: tuple[Any, Any]) -> None:
    """Restore the handler pair saved by _install_run_handlers."""
    signal.signal(signal.SIGINT, previous[0])
    signal.signal(signal.SIGTERM, previous[1])


def _make_epub_bg(md_file: Path, epub_file: Path, strict_epub: bool = False,
                  cover: Path | None = None, force: bool = False) -> subprocess.Popen[bytes] | None:
    """Launch a background EPUB job (non-blocking) — shared epub_jobs (D3).

    Returns the Popen, or None when the EPUB already exists (skipped) — callers
    must tolerate a None handle and not tracker.add() it. ``force`` bypasses
    the exists-skip (roadmap 85 --reconvert: deliverables overwrite in place).
    """
    # launch_epub_job carries no return annotation yet (its owner adds it), so
    # the call yields Any — the declared local pins the documented
    # (Popen | None) contract so the return below stays typed.
    proc: subprocess.Popen[bytes] | None
    proc, _status = launch_epub_job(md_file, epub_file, strict_epub, cover=cover,
                                    force=force)
    return proc


def _print_corpus_report(summary: dict[str, Any]) -> None:
    """Print the corpus-verifier summary (human-readable, roadmap 58).

    Lists up to 20 flagged books (name + finding count) for immediate triage;
    the full per-book detail lives in the aggregate JSONL.
    """
    print(f"Corpus audit: {summary['audited']} EPUB(s) under {summary['root']} — "
          f"{summary['clean']} clean, {summary['with_findings']} with findings "
          f"({summary['findings_total']} finding(s))")
    for row in summary["flagged"][:20]:
        print(f"  [{row['findings']}] {row['book']}")
    if len(summary["flagged"]) > 20:
        print(f"  ... and {len(summary['flagged']) - 20} more — see the JSONL")
    print(f"Aggregate JSONL: {summary['jsonl']}")


def _backup_ext(args: argparse.Namespace) -> str | None:
    """Derive the backup extension for a repair mode from the CLI flags.

    Returns None when --no-backup disables backups; otherwise the
    --backup[=EXT] value with leading dots stripped, falling back to
    repair.BACKUP_EXT_DEFAULT (.bak) for a blank value. The conflict
    validation (--backup with --no-backup, no repair mode present) already
    ran in main() — see the roadmap 71/72 backup-flag checks.
    """
    from .repair import BACKUP_EXT_DEFAULT

    if args.no_backup:
        return None
    return (args.backup or "").strip().lstrip(".") or BACKUP_EXT_DEFAULT


def _early_exit_root(args: argparse.Namespace, flag: str) -> Path | None:
    """Resolve an early-exit mode's root directory; None + error when invalid.

    Shared by --pattern-review and --pattern-apply (roadmap 102): an explicit
    DIR value wins, else the output dir, else the source dir (a single PDF
    file resolves to its parent), else the working directory. Returns None
    (after printing the error) when the resolved path is not a directory.
    """
    explicit = getattr(args, flag.lstrip("-").replace("-", "_"))
    if explicit:
        root = Path(explicit)
    elif args.output_dir is not None:
        root = Path(args.output_dir)
    elif args.source_dir is not None:
        root = Path(args.source_dir)
        if root.is_file():
            root = root.parent
    else:
        root = Path.cwd()
    if not root.is_dir():
        print(f"Error: {flag} '{root}' is not a directory.", file=sys.stderr)
        return None
    return root


def _run_repair_mode(args: argparse.Namespace, value: str | None,
                     run: Callable[..., dict[str, Any]], **extra: Any) -> int:
    """Run one early-exit repair mode (--fix-markdown / --fix-epub).

    Shared flow (release-readiness A25): resolve the target (``value`` —
    the flag's PATH, bare flag → cwd), run the mode's repair function
    (``run`` — the caller passes its own runner plus any mode-specific
    kwargs), map a ``ValueError`` (bad path / wrong file type / nothing
    found) or ``OSError`` (an IO failure on the target path) to the usage
    exit code, emit the summary as JSON under ``--json``, and return the
    triage exit code. Per-file failures inside the runners record status
    ``failed`` and never reach here (B89). The callers keep their own
    target semantics — documented at the call sites.
    """
    from .repair import EXIT_ERROR, exit_code_for

    target = Path(value) if value else Path.cwd()
    try:
        summary = run(target, backup_ext=_backup_ext(args),
                      dry_run=args.dry_run,
                      emit=None if args.json else print, **extra)
    except (ValueError, OSError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return EXIT_ERROR
    if args.json:
        from .json_utils import emit_json
        emit_json(summary)
    return exit_code_for(summary)


def _report_modes(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int | None:
    """Run the early-exit modes; None when none matched.

    Every mode here exits before the conversion work: --setup (environment
    doctor), --list-backends, --cleanup/--cleanup-dry-run, --corpus-verify
    (post-run EPUB QA audit), --fix-markdown/--fix-epub (on-demand
    Markdown/EPUB repair), --copy-back (fold a remote worker's finished EPUBs
    into the production tree), --info, --bench-report, --check, the lockfile
    tools (--snapshot/--verify/--verify-restore), and --watch (live tail of
    .progress.json). Returning None tells the caller (main) to continue with
    the conversion path.
    """
    if args.setup:
        # Environment doctor: JSON for machines, human report otherwise.
        report = _setup_report()
        if args.json:
            from .json_utils import emit_json
            emit_json(report)
        else:
            _print_setup_report(report)
        # Exit codes: 1 if anything required is missing, else 2 for optional-only, else 0.
        required_missing = any(t["required"] and t["status"] != "ok" for t in report["tools"])
        optional_missing = any(not t["required"] and t["status"] != "ok" for t in report["tools"])
        if required_missing:
            return 1
        if optional_missing:
            return 2
        return 0

    if args.list_backends:
        # Read-only backend inventory: cheap availability probes only (no env
        # bootstrap), so a slow conda activate never happens on a list call.
        from .ocr import available_backends, get_backend, resolve_backend_name
        from .settings import load_settings
        settings = load_settings(settings_file=args.settings)
        default_name = resolve_backend_name(settings)
        rows = []
        for name in available_backends():
            backend = get_backend(name)
            try:
                if name == "surya":
                    # Cheap probe (PATH/conda-env path lookup) — is_available()
                    # would activate the conda env, which we don't want on a list call.
                    from .surya_worker import surya_ocr_path
                    ok = surya_ocr_path() is not None
                else:
                    ok = bool(backend.is_available())
            except Exception:
                ok = False
            rows.append({"name": name, "available": ok, "default": name == default_name})
        if args.json:
            from .json_utils import emit_json
            emit_json({"backends": rows, "default": default_name})
        else:
            print("Available OCR backends:")
            for r in rows:
                mark = "*" if r["default"] else " "
                print(f" {mark}{r['name']:<16}{'available' if r['available'] else 'unavailable'}")
        return 0

    if args.cleanup or args.cleanup_dry_run:
        from .cleanup import sweep_orphans
        root = args.source_dir or Path.cwd()
        if args.source_dir and args.source_dir.is_file():
            root = args.source_dir.parent
        swept = sweep_orphans(root, dry_run=args.cleanup_dry_run)
        verb = "Would remove" if args.cleanup_dry_run else "Removed"
        for s_ in swept:
            print(f"{verb}: {s_}")
        print(f"{verb} {len(swept)} orphan file(s) under {root}")
        return 0

    if args.corpus_verify is not None:
        # Post-run QA audit over converted EPUBs (roadmap 58) — read-only,
        # exits before any conversion work. Root resolution mirrors
        # epub_path_for: an explicit DIR wins, else the output dir (EPUBs
        # beside the Markdown), else the source dir (EPUBs beside the source
        # PDFs), else the working directory.
        from .corpus_verify import EXIT_FINDINGS, audit_corpus

        if args.corpus_verify:
            root = Path(args.corpus_verify)
        elif args.output_dir is not None:
            root = Path(args.output_dir)
        elif args.source_dir is not None:
            root = Path(args.source_dir)
            if root.is_file():
                root = root.parent
        else:
            root = Path.cwd()
        if not root.is_dir():
            print(f"Error: --corpus-verify '{root}' is not a directory.", file=sys.stderr)
            return 2
        try:
            summary = audit_corpus(root)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        if args.json:
            from .json_utils import emit_json
            emit_json(summary)
        else:
            _print_corpus_report(summary)
        if summary["audited"] == 0:
            # An empty corpus is a usage error — the operator pointed the
            # audit at the wrong place (exit 2, never a silent 0).
            print(f"No EPUBs found under {root}.")
            return 2
        return 0 if summary["findings_total"] == 0 else EXIT_FINDINGS

    if args.pattern_review is not None:
        # Batched pattern review queue (roadmap 56) — builds the review queue
        # from the corrected books' diff pairs and exits before any conversion
        # work. Root resolution mirrors --corpus-verify: an explicit DIR wins,
        # else the output dir, else the source dir, else the working directory.
        from .pattern_review import run_pattern_review

        root = _early_exit_root(args, "--pattern-review")
        if root is None:
            return 2
        # Under --json the human-readable lines are silenced so stdout stays
        # pure JSON (same contract as the repair modes).
        summary = run_pattern_review(root, emit=None if args.json else print)
        if args.json:
            from .json_utils import emit_json
            emit_json(summary)
        return 0

    if args.pattern_apply is not None:
        # Apply the accepted patterns (roadmap 102) — the consumer half of the
        # light-editing loop: reads .pattern-decisions.jsonl and applies the
        # accepted verdicts in place to the books the LM did not repair. Same
        # root resolution and exit-code mapping as --pattern-review; exits
        # before any conversion work.
        from .pattern_review import apply_accepted

        root = _early_exit_root(args, "--pattern-apply")
        if root is None:
            return 2
        # Under --json the human-readable lines are silenced so stdout stays
        # pure JSON (same contract as the repair modes).
        summary = apply_accepted(root, emit=None if args.json else print)
        if args.json:
            from .json_utils import emit_json
            emit_json(summary)
        return 0

    if args.fix_markdown is not None:
        # On-demand Markdown repair (roadmap 71) — early-exit mode. PATH is a
        # single .md file or a folder walked for *.md; bare --fix-markdown
        # uses the working directory. Unlike --corpus-verify there is no
        # output/source fallback chain: the repair target is the user's own
        # markdown tree, not the conversion output layout. --dry-run (the
        # global flag) computes the repairs and writes nothing — the same
        # code path as the real run via repair.run_fix_markdown. Roadmap 135:
        # --plain-markdown rides through as the emphasis-escape opt-out.
        from .repair import run_fix_markdown

        return _run_repair_mode(args, args.fix_markdown, run_fix_markdown,
                                plain_markdown=args.plain_markdown)

    if args.fix_epub is not None:
        # Post-hoc EPUB repair (roadmap 72) — early-exit mode. PATH is a
        # single .epub file or a folder walked for *.epub; bare --fix-epub
        # uses the working directory. Same target semantics as --fix-markdown
        # (no output/source fallback chain). --dry-run computes the repairs
        # and writes nothing — the same code path as the real run via
        # repair.run_fix_epub.
        from .repair import run_fix_epub

        # Roadmap 77: --jobs bounds the per-file repair thread pool
        # (validated to [1, 64] above; None = 1 — serial, today's
        # behaviour); --no-epubcheck skips every probe the mode triggers.
        return _run_repair_mode(args, args.fix_epub, run_fix_epub,
                                rebuild=args.rebuild,
                                epubcheck=not args.no_epubcheck,
                                jobs=args.jobs if args.jobs is not None else 1)

    if args.undo is not None:
        # Undo a completed repair pass (roadmap 103) — early-exit mode.
        # PATH is a folder walked for backups; bare --undo uses the working
        # directory. Same target semantics as the repair modes (no
        # output/source fallback chain). --dry-run reports without touching.
        # The exit code is the undo's own mapping (a failed restore → 1) —
        # not exit_code_for, whose findings/restored terms carry repair
        # triage semantics, not undo success.
        from .constants import EXIT_CLEAN, EXIT_ERROR, EXIT_FINDINGS
        from .repair import run_undo

        target = Path(args.undo) if args.undo else Path.cwd()
        try:
            summary = run_undo(target, backup_ext=_backup_ext(args),
                               dry_run=args.dry_run,
                               emit=None if args.json else print)
        except (ValueError, OSError) as e:
            print(f"Error: {e}", file=sys.stderr)
            return EXIT_ERROR
        if args.json:
            from .json_utils import emit_json
            emit_json(summary)
        return EXIT_CLEAN if not summary["failed"] else EXIT_FINDINGS

    if args.copy_back:
        # Copy-back (roadmap 128) — fold a remote worker's finished EPUBs into
        # the production tree + resume state and exit. Early-exit mode: pure
        # file work (rsync + copy + verify + progress merge), no conversion, no conda
        # env. Optional staging phase (--copy-back-stage: HOST:REMOTE_DIR ssh
        # form or a bare local directory path, roadmap 151) rsyncs the output
        # tree into --copy-back-staging first; the merge then reads the staged
        # tree. The structural validation (source vs stage, required roots,
        # resolver requirements, bad mappings) lives in copyback — ValueError
        # / OSError / subprocess failures → exit 2 (same contract as the
        # repair modes).
        from .constants import EXIT_CLEAN, EXIT_ERROR
        from .copyback import parse_mappings, run_copy_back, stage_remote
        from .settings import load_settings

        # Roadmap 159: the stable deployment values (output root, library
        # root, resolver, layout) may come from their copy_back settings keys,
        # so a scheduled invocation carries only the per-run source/stage
        # flags. Precedence unchanged — CLI flag > settings key (the
        # copy-back flags carry no env vars, so the chain stops there); the
        # source/stage stay arguments (per-run, per-host values).
        settings = load_settings(settings_file=args.settings)
        copy_back_output = args.copy_back_output or settings.get("copy_back_output") or ""
        copy_back_library = args.copy_back_library or settings.get("copy_back_library") or ""
        copy_back_resolver = args.copy_back_resolver or settings.get("copy_back_resolver") or ""
        copy_back_layout = args.copy_back_layout or settings.get("copy_back_layout") or ""

        try:
            if args.copy_back_stage and args.copy_back_source:
                raise ValueError("--copy-back-source and --copy-back-stage "
                                 "are mutually exclusive — run one per invocation")
            if not args.copy_back_stage and not args.copy_back_source:
                raise ValueError("--copy-back requires --copy-back-source PATH "
                                 "or --copy-back-stage HOST:REMOTE_DIR|PATH")
            if not copy_back_output or not copy_back_library:
                raise ValueError("--copy-back requires --copy-back-output PATH and "
                                 "--copy-back-library PATH (flags, or the copy_back_output "
                                 "and copy_back_library settings keys)")
            if args.copy_back_stage:
                if not args.copy_back_staging:
                    raise ValueError("--copy-back-stage requires --copy-back-staging PATH")
                stage_remote(args.copy_back_stage, Path(args.copy_back_staging))
                source = Path(args.copy_back_staging)
            else:
                source = Path(args.copy_back_source)
            summary = run_copy_back(
                source=source,
                output=Path(copy_back_output),
                library=Path(copy_back_library),
                resolver=copy_back_resolver or "path",
                mappings=parse_mappings(args.copy_back_map),
                matcher=Path(args.copy_back_matcher) if args.copy_back_matcher else None,
                layout=copy_back_layout or "foldered",
                marker=args.copy_back_marker or "copy-back",
                dry_run=args.dry_run,
                emit=None if args.json else print)
        except (ValueError, OSError, subprocess.SubprocessError) as e:
            print(f"Error: {e}", file=sys.stderr)
            return EXIT_ERROR
        if args.json:
            from .json_utils import emit_json
            emit_json(summary)
        return EXIT_CLEAN

    if args.info:
        from .json_utils import emit_json

        report = _info_report()
        if args.json:
            emit_json(report)
        else:
            _print_info(report)
        return 0

    if args.bench_report is not None:
        # Trend report over the benchmark history — read-only formatting;
        # exits before any conversion work. Explicit PATH wins, else the
        # auto-resolved location (repo-root history when in a checkout).
        from .benchlog import format_report, load_rows, resolve_history_path

        hist = resolve_history_path(explicit=args.bench_report or None)
        if not hist.is_file():
            print(f"Error: no benchmark history at {hist} — run with --benchmark first or pass a PATH.",
                  file=sys.stderr)
            return 2
        rows = load_rows(hist)
        if not rows:
            # Empty history is not an error — say so and exit cleanly.
            print(f"No benchmark rows in {hist}.")
            return 0
        print(format_report(rows))
        return 0

    if args.check:
        from .verify import conda_env_state, probe_missing
        # Identify the reporting build first (roadmap 33): one canonical
        # version derivation, so fleet checks say which version probed.
        print(f"pdfs-to-epub {_version()}")
        missing = probe_missing()
        for m in missing:
            print(f"[{m['kind'].upper()}] {m['key']} — missing")
        # A launcher-resolved env is "available", not "active": the shims exec the
        # env python directly, so CONDA_DEFAULT_ENV is unset even on a healthy
        # machine. Say so explicitly instead of leaving it silent or reading as
        # "missing" (roadmap 24). Informational only — it never changes the exit
        # code, which is driven solely by the missing tools above.
        if conda_env_state() == "available":
            print("[INFO] conda_env — available (not active)")
        if not missing:
            print("Environment OK — all tools present.")
            return 0
        print(f"Environment incomplete: {len(missing)} missing")
        return 1

    if args.snapshot or args.verify or args.verify_restore:
        # Lockfile tools (snapshot/verify/restore) — all bail out before the conversion work.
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
                # Snapshot is best-effort — report failure and exit 2.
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
                output = load_settings(settings_file=args.settings).get("output_dir")
            except Exception:
                # Settings load is best-effort — refuse-mid-run check simply falls back to None.
                output = None
            if output:
                # Refuse to print restore commands while a conversion is in progress — they would be misleading.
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
        # Exit 1 for required drift, 2 for optional-only drift.
        return 1 if result["status"] == "drift" else 2

    if args.watch:
        # Live-tail mode: positional positional is the output dir.
        output_watch = args.source_dir
        if output_watch is None:
            print("Error: --watch needs an output directory as the positional argument.", file=sys.stderr)
            parser.print_help()
            return 2
        from .viewer import watch
        try:
            watch(Path(output_watch))
        except Exception as e:
            print(f"Error: watch failed: {e}", file=sys.stderr)
            return 2
        return 0

    # No report mode matched — the caller continues with the conversion path.
    return None


def _non_negative_int(value: str) -> int:
    """Parse a non-negative integer (page-count band bounds, roadmap 90).

    argparse type function — a non-numeric or negative value is a usage
    error (exit 2), matching the ``--retries`` precedent.
    """
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"expected a non-negative integer, got '{value}'") from None
    if n < 0:
        raise argparse.ArgumentTypeError(
            f"expected a non-negative integer, got {n}")
    return n


def _retries_setting(value: str) -> str | int:
    """Parse --retries (roadmap 88): 'auto' or a fixed cap N >= 0.

    'auto' selects the size-tiered default (the maintainer's policy — the
    tiers live in retry_policy.RETRY_TIERS); an integer overrides the tiering
    with a fixed retry cap. Anything else is a usage error (argparse exits 2).
    """
    if value == "auto":
        return "auto"
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--retries expects 'auto' or a non-negative integer, got '{value}'") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"--retries must be >= 0, got {n}")
    return n


def _max_hours_setting(value: str) -> float:
    """Parse --max-hours (roadmap 89): a non-negative float N in hours.

    The flag default is None — without it the ``max_hours`` settings key
    applies (roadmap 96), falling back to ``DEFAULT_MAX_HOURS`` (3.0, the
    always-on cap); any flag value raises the cap, and 0 disables it (which
    also re-attempts previously abandoned books). Negative or unparseable
    values are usage errors (argparse exits 2).
    """
    try:
        n = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--max-hours expects a non-negative number of hours, got '{value}'") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"--max-hours must be >= 0, got {n}")
    return n


def _max_size_setting(value: str) -> str | int:
    """Parse --max-size (roadmap 91): 'auto' or a fixed ceiling N in whole MB.

    'auto' selects the hardware-calibrated estimate
    (``hardware.max_size_default_mb`` — the memory-proportional formula); an
    integer is a fixed ceiling in whole MB (parsed to bytes internally at
    filter time). 0 disables the filter (no size bound). Negative or
    unparseable values are usage errors (argparse exits 2 — the ``--retries``
    precedent).
    """
    if value == "auto":
        return "auto"
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"--max-size expects 'auto' or a non-negative integer number of MB, got '{value}'") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"--max-size must be >= 0, got {n}")
    return n


def main(argv: list[str] | None = None) -> int:
    """Entry point: parse args, run the pipeline, report results (exit 0/1/2)."""
    # Roadmap 130: line-buffer stdout so piped logs stream live — Python
    # block-buffers a pipe (multi-KB chunks), so `pdfs-to-epub … | tee run.log`
    # left the log empty until chunks accumulated (the fleet launchers exported
    # PYTHONUNBUFFERED=1 as a workaround). On a terminal stdout is already
    # line-buffered — identical behaviour. Guarded: a replaced stdout (test
    # capture, embedded callers) may lack reconfigure.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    parser = argparse.ArgumentParser(
        description="Convert PDFs to Markdown + EPUB3 books.",
        epilog="Example: pdfs-to-epub --window default /path/to/pdfs ./output",
    )
    parser.add_argument("source_dir", type=Path, nargs="?", default=None,
                        help="Folder containing the PDFs (or a single PDF file)")
    parser.add_argument("output_dir", type=Path, nargs="?", default=None,
                        help="Folder for Markdown files (default: <source>/output)")
    # Options are added in alphabetical order (hyphen-insensitive) — the
    # --help listing follows this order; keep it sorted when adding flags.
    # Every option carries a single-dash short alias (AGENTS.md §Conventions
    # "CLI help surface"): first letter of the flag, lowercase then
    # uppercase, else the next free letter alphabetically — keep them
    # unique. Pinned by tests/test_cli_help.py.
    parser.add_argument("--allow-mount-output", action="store_true",
                        help="Accept an explicitly named output directory under /mnt "
                             "(also via allow_mount_output in settings.yml)")
    parser.add_argument("--backup", "-k", nargs="?", const="", default=None, metavar="EXT",
                        help="With --fix-markdown/--fix-epub: override the pre-repair backup "
                              "extension (default .bak — book.md backs up to book.bak, book.epub "
                              "to book.bak; --backup=orig gives book.orig); an existing backup wins "
                              "(never overwritten)")
    parser.add_argument("--benchmark", "-b", nargs="?", const="", default=None, metavar="PATH",
                        help="Append benchmark history rows — one per completed file during the "
                             "run and one for the run at the end (per-file durations, wall time, "
                             "hardware fingerprint, failures); optional explicit JSONL path — see "
                             "docs/user/benchmarking.md")
    parser.add_argument("--bench-report", "-B", nargs="?", const="", default=None, metavar="PATH",
                        help="Print a trend report over the benchmark history (JSONL) and exit")
    parser.add_argument("--calibre", "-c", action="store_true", help="Push finished EPUBs into the Calibre library")
    parser.add_argument("--check", "-C", action="store_true",
                        help="Probe the environment, list missing tools, exit (never writes files)")
    parser.add_argument("--cleanup", "-u", action="store_true",
                        help="Sweep orphan .tmp/.lock/.progress.json files older than 24h under the given dir (never touches .run.lock) and exit")
    parser.add_argument("--cleanup-dry-run", "-U", action="store_true",
                        help="Report what --cleanup would remove without deleting (implies --cleanup)")
    parser.add_argument("--consensus", "-n", action="store_true",
                        help="Opt-in cross-engine consensus: re-transcribe low-confidence/degenerate "
                             "pages with Tesseract and flag disagreements in quality.json "
                             "(requires the tesseract binary; default single-engine path untouched)")
    # No short aliases — the single-character space is exhausted (see --fresh);
    # tests/test_cli_help.py pins the exception for the whole copy-back block.
    parser.add_argument("--copy-back", action="store_true",
                        help="Fold a remote worker's finished EPUBs into the production tree and exit: "
                             "merge every done book from a staged output tree into the output root and "
                             "mark it done in .progress.json (idempotent — re-run until every merge "
                             "sticks). Requires --copy-back-source or --copy-back-stage, plus "
                             "--copy-back-output and --copy-back-library (flags, or their copy_back "
                             "settings keys; the resolver and layout also default to copy_back "
                             "settings keys)")
    parser.add_argument("--copy-back-layout", choices=("flat", "foldered"), default=None, metavar="LAYOUT",
                        help="With --copy-back (path resolver): the staged tree's layout — foldered "
                             "mirrors the library's relative layout, flat keys off the stem alone "
                             "(default: foldered; settings default: copy_back_layout)")
    parser.add_argument("--copy-back-library", metavar="PATH", default=None,
                        help="With --copy-back: the library root — merge keys are library-relative "
                             "against it, and the skip checks read this tree's source layout "
                             "(default: the copy_back_library settings key)")
    parser.add_argument("--copy-back-map", metavar="PREFIX=LOCAL_PREFIX", action="append", default=None,
                        help="With --copy-back (path resolver), repeatable: map an absolute remote "
                             "progress key under PREFIX to the same relative path under LOCAL_PREFIX "
                             "(the legacy form on older remote hosts; source-relative keys need no mapping)")
    parser.add_argument("--copy-back-marker", metavar="TEXT", default=None,
                        help="With --copy-back: the created_at marker written for merged progress "
                             "entries (an existing dict timestamp entry's created_at wins; a legacy "
                             "plain-string entry is dropped on read — the progress reader's shape "
                             "contract — so the marker applies; default: copy-back)")
    parser.add_argument("--copy-back-matcher", metavar="PATH", default=None,
                        help="With --copy-back (match resolver): a matcher executable run with --json; "
                             "rows {stem, status, candidates[{path, score}]} — matched/probable rows "
                             "with a best candidate resolve a book to its library folder")
    parser.add_argument("--copy-back-output", metavar="PATH", default=None,
                        help="With --copy-back: the production EPUB root to merge into (holds "
                             ".progress.json — the merged done marks are written there under the "
                             "progress lock; default: the copy_back_output settings key)")
    parser.add_argument("--copy-back-resolver", choices=("path", "match"), default=None, metavar="RESOLVER",
                        help="With --copy-back: how a done key maps to a library entry — path: a "
                             "prefix overlay (--copy-back-map; source-relative keys resolve "
                             "library-relative); match: an external matcher (--copy-back-matcher) "
                             "(default: path; settings default: copy_back_resolver)")
    parser.add_argument("--copy-back-source", metavar="PATH", default=None,
                        help="With --copy-back: the staged remote output tree to merge from (holds "
                             ".progress.json — its done keys are the merge input). Mutually "
                             "exclusive with --copy-back-stage")
    parser.add_argument("--copy-back-stage", metavar="HOST:REMOTE_DIR|PATH", default=None,
                        help="With --copy-back: rsync the output tree into --copy-back-staging "
                             "first, then merge from it — HOST:REMOTE_DIR (ssh alias form) or a "
                             "bare local directory path; the tree's contents, excluding "
                             "*.lock and .checkpoint")
    parser.add_argument("--copy-back-staging", metavar="PATH", default=None,
                        help="With --copy-back --copy-back-stage: the local staging directory "
                             "(created when missing)")
    parser.add_argument("--corpus-verify", "-q", nargs="?", const="", default=None, metavar="DIR",
                        help="Read-only QA audit over converted EPUBs under DIR (default: the "
                             "output dir, else the source dir, else the working directory): "
                             "epubcheck strict, title-page date vs curated date, literal-"
                             "asterisk residue, U+FFFD/page-span/malformed-tag artifacts, "
                             "image references vs files in the EPUB; writes .corpus-verify.jsonl; "
                             "exit 0 clean / 1 findings / 2 error")
    parser.add_argument("--dpi", "-d", type=int, default=None,
                        help="IMAGE_DPI_HIGHRES (default: auto-detected)")
    parser.add_argument("--dry-run", "-D", action="store_true", help="Print what would be done without doing it")
    # No short alias — the single-character space is exhausted (see --fresh);
    # rides long-form (tests/test_cli_help.py pins NO_SHORT).
    parser.add_argument("--epub-inline", action="store_true",
                        help="Launch each book's EPUB as soon as its Markdown is final — "
                              "the pandoc build overlaps the remaining books' OCR. Bounded "
                              "concurrent builds; every EPUB still lands exactly once (a "
                              "failed inline launch is rebuilt at the drain). Default: all "
                              "EPUBs build after conversion.")
    parser.add_argument("--files-from", "-F", type=Path, default=None, metavar="PATH",
                        help="Newline-separated list of source PDF paths (absolute, or relative "
                             "to the working directory); convert only those — fleet splits. "
                             "Resume state (.progress.json) unchanged.")
    parser.add_argument("--fix-epub", "-E", nargs="?", const="", default=None, metavar="PATH",
                        help="Repair built EPUBs in place — PATH is a single .epub file or a folder "
                              "walked for *.epub (default: the working directory). Unzips each "
                              "archive, applies the XHTML-level repairs to every content document "
                              "(U+FFFE/FFFF strip, bare <br> normalisation, malformed <img> "
                              "normalisation, unclosed block-tag balancing, crossed inline-tag "
                              "repair — NOT the pandoc-specific Markdown-syntax passes), and "
                              "re-zips preserving EPUB ordering (mimetype first, stored "
                              "uncompressed); epubcheck runs before/after via the shared probe; a "
                              "repair that raises the ERROR/FATAL count above the pre-repair "
                              "count is auto-restored (status 'restored' — a repair never "
                              "makes a book worse). Each file gets a post-repair triage verdict "
                              "against the epubcheck baseline (clean / repaired / partial / "
                              "needs-reconversion / undecidable) — needs-reconversion means "
                              "re-convert, not re-repair. Backup semantics as --fix-markdown. "
                              "--rebuild re-derives each EPUB from the source <stem>.md beside it "
                              "instead (see --rebuild). "
                              "--dry-run computes the repairs "
                              "and prints a table plus epubcheck counts before/after without "
                              "writing; exit 0 clean / 1 findings (incl. residual epubcheck "
                              "ERROR/FATAL lines) / 2 error")
    parser.add_argument("--fix-markdown", "-a", nargs="?", const="", default=None, metavar="PATH",
                        help="Repair OCR markdown in place — PATH is a single .md file or a folder "
                              "walked for *.md (default: the working directory). Applies the "
                              "sanitize_markdown repairs (page-anchor spans, empty-src images, raw "
                              "<math>, emphasis escapes under the legacy-emphasis gate, bare <br>, "
                              "crossed inline tags, malformed <img>, U+FFFE/FFFF strip); files with "
                              "findings are backed up before their repair write (a clean file gets "
                              "no backup; --backup[=EXT] overrides the extension, "
                              "--no-backup disables; an existing backup wins — the true original is "
                              "never overwritten). The repair write is atomic — a crash mid-write "
                              "never leaves a half-written file. Each file gets a post-repair "
                              "triage verdict (clean / repaired / partial / needs-reconversion / "
                              "undecidable) — needs-reconversion means re-convert, not re-repair. "
                              "--dry-run computes the repairs and prints a "
                              "repairs-by-category table without writing; exit 0 clean / 1 findings / "
                              "2 error. Designed for OCR-derived markdown feeding pandoc — not a "
                              "general-purpose formatter: hand-written markdown below the "
                              "legacy-emphasis gate gets its asterisks/underscores escaped "
                              "(deliberate; the default .bak backup preserves the original)")
    parser.add_argument("--force-ocr", "-f", action="store_true",
                        help="OCR every page (skip the born-digital text-layer fast path)")
    # No short alias: the single-character space is exhausted (51 flags hold
    # a-z/A-Z; the built-in -h help surface holds the last free letter) —
    # evicting -h would regress `pdfs-to-epub -h`, so --fresh rides long-form
    # with its --no-resume alias (tests/test_cli_help.py pins the exception).
    parser.add_argument("--fresh", "--no-resume", action="store_true",
                        help="Clean restart: reconvert every discovered book, ignoring done marks "
                             "and existing deliverables (they overwrite in place). Cannot be "
                             "combined with --reconvert.")
    parser.add_argument("--inbox", "-i", type=Path, default=None, metavar="DIR",
                        help="Inbox watcher mode: watch DIR for arriving PDFs and convert everything "
                             "present in one shot (drain-first, cron-friendly); failures are quarantined "
                             "to <DIR>/quarantine with a fingerprint record; a re-dropped quarantined name "
                             "converts again only if its content changed")
    parser.add_argument("--inbox-wait", "-I", type=int, default=0, metavar="SECONDS",
                        help="With --inbox: observe for up to SECONDS before draining (watchdog-based "
                             "arrival detection); 0 = pure one-shot (default)")
    parser.add_argument("--info", "-N", action="store_true",
                        help="Print OS / arch / CPU / GPU detection table and exit")
    parser.add_argument("--jobs", "-j", type=int, default=None,
                        help="Cross-PDF thread count (default: 1, serial); without the flag the "
                             "`jobs` settings key applies")
    parser.add_argument("--json", "-J", action="store_true", help="Emit a machine-readable JSON summary to stdout")
    parser.add_argument("--lang", "-l", default=None, metavar="BCP47", help="EPUB language tag (default: en; settings lang key)")
    parser.add_argument("--layout", "-L", action="store_true",
                        help="Opt-in layout-aware structure pass over OCR'd pages: surya's own block "
                             "labels/heading levels restructure the Markdown (boilerplate stripped, "
                             "lists rendered); optional Docling refinement (layout extra) adds "
                             "footnote/code regions; predictions cached; born-digital pages untouched")
    parser.add_argument("--list-backends", "-g", action="store_true",
                        help="List available OCR backends (name, availability, default) and exit")
    parser.add_argument("--lm-correct", "-x", action="store_true",
                        help="Opt-in quality-gated LM post-correction: after conversion, "
                              "correct flagged books from the reprocessing queue (.reprocess.jsonl) with "
                              "a small local LM (MLX backend; PDFS_EPUB_LM_MODEL overrides the model), "
                              "self-verify (rewrite cap + word-form non-regression), and rebuild verified "
                              "EPUBs; rejected books stay flagged for review; needs the mlx-lm package")
    parser.add_argument("--lock", "-y", type=Path, default=None,
                        help="Path to environment.lock (default: <repo root>/environment.lock)")
    parser.add_argument("--max-hours", "-H", type=_max_hours_setting, default=None, metavar="N",
                        help="Per-book wall-time cap in hours: the default 3 bounds every book's "
                             "attempt measured from its worker start (queue wait never counts); when the cap "
                             "binds the book is marked abandoned — no retry event is recorded (manager-kill "
                             "semantics, it resumes for free) and it is deferred on every resume unless the "
                             "current cap is strictly higher. Raising the cap converts it; 0 disables the cap "
                             "and re-attempts abandoned books. Without the flag the `max_hours` settings key "
                             "applies (its default is 3). Per-call budgets stay.")
    parser.add_argument("--max-pages", "-M", type=_non_negative_int, default=None, metavar="N",
                        help="Convert only PDFs with at most N pages (inclusive) — "
                             "the upper side of the page-count band; combines with --min-pages "
                             "(AND). Same count resolution and undecidable-rides-through "
                             "convention; resume state unchanged. Without the flag the `max_pages` "
                             "settings key applies.")
    parser.add_argument("--max-size", "-z", type=_max_size_setting, default=None, metavar="{auto,N}",
                        help="Skip PDFs larger than N MB at discovery — a per-run file-size cap: "
                             "'auto' estimates the ceiling from available RAM/VRAM + the hardware tier (the "
                             "memory-proportional formula, hardware.auto_max_size_mb); N is a fixed whole-MB "
                             "ceiling (0 = no filter). Books too large to finish inside one run's wall-time "
                             "cap (--max-hours) still consume a slot on every resume; the cap skips them "
                             "instead. Composes with --min-pages/--max-pages (AND); resume state unchanged. "
                             "Without the flag the `max_size` settings key applies.")
    parser.add_argument("--min-pages", "-m", type=_non_negative_int, default=None, metavar="N",
                        help="Convert only PDFs with at least N pages (inclusive) — "
                             "a discovery-stage page-count band; combines with --max-pages (AND). "
                             "Counts resolve through the .progress.json page-count cache "
                             "(probe-and-persist); undecidable counts ride through with "
                             "a warning. Applied after the --files-from/--reconvert restrictions; "
                             "resume state unchanged. Without the flag the `min_pages` settings key "
                             "applies.")
    parser.add_argument("--no-backup", "-A", action="store_true",
                        help="With --fix-markdown/--fix-epub: skip the pre-repair backup")
    parser.add_argument("--no-epubcheck", "-Z", action="store_true",
                        help="With --fix-epub: skip every epubcheck probe (before/after counts "
                             "stay None, triage undecidable); with --rebuild the build-time check "
                             "is suppressed too — the repair runs without any epubcheck wait")
    parser.add_argument("--ocr-backend", "--backend", "-O", dest="ocr_backend", default=None, metavar="NAME",
                        help="OCR backend override (default: settings ocr_backend key); persists to settings.yml; use --list-backends to see registered names")
    parser.add_argument("--on-complete", "-o", default=None, metavar="SCRIPT",
                        help="Run a user script after each EPUB build completes, receiving the "
                             "EPUB/Markdown/source paths as arguments (warn-only; settings on_complete key)")
    parser.add_argument("--order", "-G", choices=["alpha", "size", "pages"], default="alpha",
                        help="Processing order: alpha (default, by path), size (smallest first — "
                             "large books last, restart-friendly; ties by path, unreadable last), "
                             "or pages (fewest pages first — counts measured once and cached in "
                             ".progress.json; ties by path, unreadable last). "
                             "Resume state unchanged — ordering steers dispatch only.")
    parser.add_argument("--pages", "-P", type=str, default=None, metavar="RANGE",
                        help="1-indexed inclusive page range to OCR (e.g. 1-50,83)")
    parser.add_argument("--parallel", "-p", type=int, default=None,
                        help="SURYA_INFERENCE_PARALLEL (default: auto-detected)")
    # No short alias: the single-character space is exhausted (see the
    # --fresh comment above) — rides long-form (tests/test_cli_help.py pins
    # the exception in NO_SHORT).
    parser.add_argument("--pattern-apply", nargs="?", const="", default=None, metavar="DIR",
                        help="Apply the accepted patterns recorded in DIR's .pattern-decisions.jsonl "
                             "(default: the output dir, else the source dir, else the working "
                             "directory) to the books the LM did not repair — the pre-application "
                             "Markdown is preserved as <stem>.lm-original.md when absent, with a "
                             "spot-check re-read; exits before conversion work")
    parser.add_argument("--pattern-review", "-t", nargs="?", const="", default=None, metavar="DIR",
                        help="Build the batched pattern review queue under DIR (default: the "
                             "output dir, else the source dir, else the working directory): diff "
                             "each corrected book's original backup against its corrected "
                             "Markdown, group identical edits into patterns, and write "
                             ".pattern-review.jsonl for the light-editing review prompts "
                             "(editor.md §Light-editing); exits before conversion work")
    # No short alias: the single-character space is exhausted (see the
    # --fresh comment above) — rides long-form (tests/test_cli_help.py pins
    # the exception in NO_SHORT).
    parser.add_argument("--plain-markdown", action="store_true",
                        help="With --fix-markdown: treat the Markdown as hand-written — skip the "
                             "emphasis-escape pass so asterisk and underscore runs stay raw (the "
                             "default path escapes them unless the legacy-emphasis gate keeps "
                             "real emphasis raw)")
    parser.add_argument("--rebuild", "-R", action="store_true",
                        help="With --fix-epub: re-derive each EPUB from the source <stem>.md "
                              "beside it through the pandoc build path (make_epub, force — the "
                              "freshness skip is bypassed; the cached cover-<stem>.png beside the "
                              "Markdown is embedded when present, otherwise the original EPUB's "
                              "cover is extracted from its OPF so the book keeps it across a "
                              "rebuild), producing a structurally clean book; a failed or regressed "
                              "build restores the original. EPUBs with no source Markdown fall "
                              "back to in-place patching (reported)")
    parser.add_argument("--reconvert", "-K", action="store_true",
                        help="Re-run conversion for the sources named in the reprocessing queue "
                             "(.reprocess.jsonl beside the output root — quality "
                             "flags and repair-triage records). Done marks and existing "
                             "Markdown are bypassed; deliverables overwrite in place. Every "
                             "queue reason triggers; an unreadable queue warns and converts "
                             "everything discovered.")
    parser.add_argument("--reconvert-reason", "-Q", action="append", default=None,
                        metavar="REASON", choices=RECONVERT_REASONS,
                        help="Repeatable — reconvert only the books whose recorded evidence "
                             "matches REASON: ocr-failed, epub-failed, "
                             "retries-exhausted or abandoned (the .progress.json statuses the "
                             "failure stages record — an EPUB-build failure records an "
                             "'epub failed' reason through the same retry-cap owner, "
                             "separating it from an OCR failure) or "
                             "quality-flagged (the queue's quality flags). "
                             "A deferred book (server health) records no "
                             "reason — it resumes for free. Replaces the "
                             "--reconvert queue restriction when given (the reason is the "
                             "selector; --files-from still intersects); requires --reconvert; "
                             "resume state unchanged.")
    parser.add_argument("--retries", "-r", type=_retries_setting, default="auto", metavar="{auto,N}",
                        help="Cross-resume retry cap: 'auto' (default) caps a failed book by "
                             "size tier — <250 pp: 3 retries, 251-500: 2, 501-1000: 1, 1001+: 0 — across both "
                             "the extraction and EPUB-creation stages; N is a fixed cap override (0 = no "
                             "retries). Only terminal failure events count — a restart/kill consumes none; "
                             "at the cap the book is marked retries-exhausted and skipped on resume")
    parser.add_argument("--settings", "-s", type=Path, default=None,
                        help="Path to settings.yml (default: ~/.config/pdfs-to-epub/settings.yml)")
    parser.add_argument("--setup", "-S", action="store_true", help="Check + report environment and exit")
    parser.add_argument("--snapshot", "-T", action="store_true",
                        help="Record the current environment into the lockfile and exit")
    parser.add_argument("--strict-epub", "-e", action="store_true", help="Fail the EPUB job if epubcheck reports ERROR/FATAL")
    # No short alias — the single-character space is exhausted (see --fresh).
    parser.add_argument("--undo", nargs="?", const="", default=None, metavar="PATH",
                        help="Undo completed repair passes — PATH is a folder walked for backups "
                              "(default: the working directory). Restores every backup of the chosen "
                              "extension (see --backup) onto its original — located by sniffing the "
                              "backup's bytes — then removes the backup. --dry-run reports without "
                              "touching")
    parser.add_argument("--verbose", "-v", action="store_true", help="Print extra debug output")
    parser.add_argument("--verify", "-X", action="store_true",
                        help="Diff live environment against the lockfile; exit 0 match / 1 required drift / 2 optional-only drift")
    parser.add_argument("--verify-restore", "-Y", action="store_true",
                        help="Print exact reinstall commands for drifting tools (never modifies anything; refuses mid-run)")
    parser.add_argument("--version", "-V", action="store_true", help="Print the version and exit")
    parser.add_argument("--watch", "-W", action="store_true",
                        help="Live-tail .progress.json in the output dir (Ctrl-C to exit); positional arg = output dir")
    parser.add_argument("--window", "-w", choices=sorted(WINDOWS), default="off",
                        help="Processing window: off (no pause, default), default (00:00–07:00)")
    args = parser.parse_args(argv)

    # Inbox watcher mode (roadmap 38): --inbox DIR is the drain source — the
    # batch path consumes it verbatim (source resolution, default output,
    # resume, EPUB jobs all reuse the existing machinery). Conflicts and
    # misuse fail fast (exit 2), like every other option validation.
    if args.inbox is not None:
        if not args.inbox.is_dir():
            print(f"Error: --inbox '{args.inbox}' is not a directory.", file=sys.stderr)
            return 2
        if args.source_dir is not None and Path(args.source_dir).resolve() != args.inbox.resolve():
            print("Error: --inbox DIR conflicts with the positional source directory.",
                  file=sys.stderr)
            return 2
        args.source_dir = args.inbox
    if args.inbox_wait and args.inbox is None:
        print("Error: --inbox-wait requires --inbox.", file=sys.stderr)
        return 2
    if args.inbox_wait < 0:
        print("Error: --inbox-wait must be ≥ 0.", file=sys.stderr)
        return 2

    # The repair/undo/copy-back modes are separate early-exit paths —
    # _report_modes dispatches --fix-markdown before --fix-epub, then --undo,
    # then --copy-back, so passing two would silently pre-order (B92): fail
    # fast instead, like every other option conflict (exit 2). This also
    # closes the --rebuild silent-ignore case: two mode flags → conflict
    # error before any mode dispatch.
    chosen_modes = [name for name, on in (
        ("--fix-markdown", args.fix_markdown is not None),
        ("--fix-epub", args.fix_epub is not None),
        ("--undo", args.undo is not None),
        ("--copy-back", args.copy_back)) if on]
    if len(chosen_modes) > 1:
        print("Error: " + " and ".join(chosen_modes)
              + " are mutually exclusive — run one mode per invocation.",
              file=sys.stderr)
        return 2

    # Copy-back (roadmap 128) — the --copy-back-* flags belong to --copy-back;
    # passing them without the mode would be a silent-ignore trap on the
    # conversion path (exit 2, like every other option conflict). The deeper
    # structural validation (source vs stage, required roots, resolver
    # requirements, bad mappings) lives in copyback.run_copy_back / the mode
    # dispatch — ValueError reaches the exit-2 path there.
    cb_given = [name for name in ("copy_back_source", "copy_back_stage", "copy_back_staging",
                                  "copy_back_output", "copy_back_library", "copy_back_resolver",
                                  "copy_back_map", "copy_back_marker", "copy_back_matcher",
                                  "copy_back_layout")
                if getattr(args, name) not in (None, [], "")]
    if cb_given and not args.copy_back:
        print("Error: --copy-back-* flags require --copy-back.", file=sys.stderr)
        return 2

    # Backup flags (roadmap 71/72/103) tune the repair/undo modes — one of
    # them must be present, and --backup/--no-backup together is a conflict
    # (fail fast, exit 2, like every other option validation).
    if args.backup is not None or args.no_backup:
        if args.fix_markdown is None and args.fix_epub is None and args.undo is None:
            print("Error: --backup/--no-backup require --fix-markdown, --fix-epub, or --undo.",
                  file=sys.stderr)
            return 2
        if args.backup is not None and args.no_backup:
            print("Error: --backup conflicts with --no-backup.",
                  file=sys.stderr)
            return 2

    # --rebuild (roadmap 74) is a modifier on --fix-epub only.
    if args.rebuild and args.fix_epub is None:
        print("Error: --rebuild requires --fix-epub.", file=sys.stderr)
        return 2

    # --no-epubcheck (roadmap 77) is a modifier on --fix-epub only — the
    # probe skip has no work under --fix-markdown (no probes there) or any
    # other mode (fail fast, exit 2, like every other option validation).
    if args.no_epubcheck and args.fix_epub is None:
        print("Error: --no-epubcheck requires --fix-epub.", file=sys.stderr)
        return 2

    # --plain-markdown (roadmap 135) is a modifier on --fix-markdown only —
    # the emphasis-escape opt-out has no work in any other mode (fail fast,
    # exit 2, like every other option validation).
    if args.plain_markdown and args.fix_markdown is None:
        print("Error: --plain-markdown requires --fix-markdown.", file=sys.stderr)
        return 2

    # --reconvert-reason (roadmap 95) is a modifier on --reconvert only.
    if args.reconvert_reason and not args.reconvert:
        print("Error: --reconvert-reason requires --reconvert.", file=sys.stderr)
        return 2

    # --fresh is a whole-run clean restart; --reconvert restricts to the
    # reprocessing queue (roadmap 122). The two discovery scopes contradict —
    # pick one.
    if args.fresh and args.reconvert:
        print("Error: --fresh reconverts every discovered book; --reconvert "
              "restricts to the reprocessing queue — pass one or the other.",
              file=sys.stderr)
        return 2

    # Validate every user-specified option value that reaches the pipeline/subprocess
    try:
        if args.parallel is not None:
            args.parallel = check_parallel(args.parallel)
        if args.jobs is not None:
            args.jobs = check_parallel(args.jobs, name="jobs")
        if args.dpi is not None:
            args.dpi = check_dpi(args.dpi)
        if args.lang:
            args.lang = check_lang(args.lang)
        if args.settings is not None:
            args.settings = resolve_existing_file(args.settings, "settings")
        if args.lock is not None and not args.snapshot:
            args.lock = resolve_existing_file(args.lock, "lock")
        if args.pages is not None:
            from .validation import parse_pages_range
            args.pages_raw = args.pages
            args.pages = parse_pages_range(args.pages)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    # Reset the stop flag per invocation — _stop_requested is module-global state.
    global _stop_requested
    _stop_requested = False

    if args.version:
        print(f"pdfs-to-epub {_version()}")
        return 0

    # Early-exit report modes (setup/info/backends/cleanup/bench/check/
    # lockfile tools/watch) — one dispatcher keeps main() focused on the
    # conversion path.
    rc = _report_modes(args, parser)
    if rc is not None:
        return rc

    if args.benchmark is not None and args.source_dir is None:
        # --benchmark needs a run to measure — without a source there is nothing to do.
        print("Error: --benchmark needs a source directory (and an optional output directory).",
              file=sys.stderr)
        return 2

    if args.source_dir is None:
        # No source given — print help and exit cleanly.
        parser.print_help()
        return 0

    # When --json, suppress human-readable output (warnings still go to stderr).
    # _emit() below is the single printer for the whole run — the nested
    # duplicate was removed so both paths share one silenced-printer.
    global _JSON_MODE
    _JSON_MODE = args.json

    _run_start = time.time()

    # Roadmap 126: one run id per CLI invocation — every benchmark row this
    # process writes carries it, and the RUN-START/RUN-END log delimiters
    # name it, so monitoring and post-run reporting can scope to "this run"
    # instead of "ever" (the bench jsonl accumulates across runs/restarts
    # while .progress.json done is the current resume state — the two
    # diverge without a shared id). Old rows read as run_id=None (no
    # backfill).
    run_id = uuid.uuid4().hex

    # Energy sampling for --benchmark runs (item 43): wraps the measured
    # window; window sleeps are subtracted at the wait_for_window call site
    # so the energy figure reflects conversion work, not idle pause time.
    _power_sampler = None
    if args.benchmark is not None and not args.dry_run:
        from .power import PowerSampler
        _power_sampler = PowerSampler()
        _power_sampler.start()

    from .cleanup import delete_intermediate_markdown, should_cleanup
    from .json_utils import emit_json
    from .ocr import backend_unavailable_warning
    from .paths import filter_pdfs_by_file_list
    from .pipeline import find_pdfs, md_exists_nonempty, md_path_for, order_pdfs, process_pdf
    from .progress import (
        init_resume,
        set_epub_done,
    )
    from .settings import resolve_context

    if args.ocr_backend:
        # A --backend/--ocr-backend flag persists to settings.yml so the next
        # run (CLI or GUI) honors it without re-passing the flag.
        try:
            from .settings import persist_backend
            persist_backend(args.ocr_backend, settings_file=args.settings)
        except Exception as e:
            print(f"Warning: could not persist OCR backend to settings.yml: {e}", file=sys.stderr)

    # Resolve source directory (must exist before the facade can resolve the output).
    # A single PDF file → keep it as the only target; its parent folder is the
    # source context for output/relative-path resolution.
    source = args.source_dir
    single_pdf = None
    if source.is_file():
        single_pdf = source.resolve()
        source = source.parent
    source = source.resolve()
    if not source.exists():
        print(f"Error: Source directory '{source}' does not exist.", file=sys.stderr)
        return 1

    # Option resolution (CLI option > env var > settings.yml > auto-detect),
    # via the shared facade — one place resolves settings, backend, hardware,
    # and the validated output dir for the CLI, pipeline, and GUI.
    env_parallel = os.environ.get("SURYA_INFERENCE_PARALLEL")
    overrides: dict[str, Any] = {}
    if args.parallel is not None:
        overrides["parallel"] = args.parallel
    elif env_parallel:
        try:
            overrides["parallel"] = int(env_parallel)
        except ValueError:
            # Ignore a malformed env var — warn and fall back to auto-detect.
            print(f"Warning: ignoring invalid SURYA_INFERENCE_PARALLEL={env_parallel!r} — using auto", file=sys.stderr)
    if args.allow_mount_output:
        # Roadmap 133: the flag rides the settings allow_mount_output key
        # (no env var); the flag beats settings.yml — standard precedence.
        overrides["allow_mount_output"] = True
    if args.jobs is not None:
        # Roadmap 118: the --jobs flag rides the settings `jobs` key (no env
        # var — jobs has none). The flag beats settings.yml: RunConfig reads
        # settings["jobs"] below, so the precedence is --jobs > settings > 1.
        overrides["jobs"] = args.jobs
    env_dpi = os.environ.get("IMAGE_DPI_HIGHRES")
    if args.dpi is not None:
        overrides["dpi"] = args.dpi
    elif env_dpi:
        try:
            overrides["dpi"] = check_dpi(int(env_dpi))
        except (ValueError, TypeError):
            # Ignore a malformed env var — warn and fall back to settings/auto.
            print(f"Warning: ignoring invalid IMAGE_DPI_HIGHRES={env_dpi!r} — using settings/auto", file=sys.stderr)
    if args.strict_epub:
        overrides["strict_epub"] = True
    if args.lang:
        overrides["lang"] = args.lang
    if args.calibre:
        overrides["calibre"] = True
    if args.on_complete:
        overrides["on_complete"] = str(args.on_complete)
    if args.ocr_backend:
        overrides["ocr_backend"] = args.ocr_backend

    try:
        ctx = resolve_context(
            source, args.output_dir,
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
    if backend_name == "surya":
        _activate_conda()
    elif (warn := backend_unavailable_warning(backend_name, backend=backend)):
        # Non-surya backend missing — warn but continue (backend may be usable another way).
        print(warn, file=sys.stderr)

    report = _info_report()
    if warn := _gpu_not_enabled_warning(report):
        # GPU present but unusable — GPU unused, fall back to CPU (warn, never block).
        print(warn, file=sys.stderr)
    if warn := _mlx_not_active_warning(report):
        # Apple Silicon with MLX installed but not opted in — nudge to opt in (warn, never block).
        print(warn, file=sys.stderr)
    if "parallel" not in overrides and (warn := _stale_parallel_warning(args.settings)):
        # settings.yml pins parallel below the hardware suggestion — nudge to unpin
        # (warn, never block). Skipped when this run already overrides parallel via
        # CLI flag or SURYA_INFERENCE_PARALLEL env (both land in `overrides`).
        print(warn, file=sys.stderr)
    if warn := _unknown_keys_warning(args.settings):
        # settings.yml carries keys the schema doesn't recognize — name them
        # before the next save erases them (warn, never block; roadmap 114).
        print(warn, file=sys.stderr)

    cores = ctx["cores"]
    ram = ctx["ram_mb"]
    vram = ctx["vram_mb"]
    gpu = ctx["gpu_name"]
    parallel = ctx["parallel"]
    dpi = ctx["dpi"]
    keep_markdown = ctx["keep_markdown"]
    strict_epub = ctx["strict_epub"]
    lang = ctx.get("lang") or "en"
    calibre = bool(ctx.get("calibre"))
    if warn := _calibre_warning(ctx):
        # calibre enabled but calibredb/library unusable — nudge before any
        # work starts (warn, never block; roadmap 110).
        print(warn, file=sys.stderr)
    output = ctx["output_dir"]
    explicit_output = ctx["explicit_output"]

    # Roadmap 96: the caps' settings keys feed the CLI when the flag is absent
    # (precedence: CLI flag > settings.yml > default — parallel/dpi ride the
    # same chain through resolve_context; no env vars exist for these caps).
    # An explicit flag always wins; the key never overrides it. max_hours
    # coerces defensively (the settings loader already validated it).
    max_hours = (args.max_hours if args.max_hours is not None
                 else float(settings.get("max_hours", DEFAULT_MAX_HOURS)))
    min_pages = args.min_pages if args.min_pages is not None else settings.get("min_pages")
    max_pages = args.max_pages if args.max_pages is not None else settings.get("max_pages")
    max_size = args.max_size if args.max_size is not None else settings.get("max_size")

    # Per-output-dir run lock: fail fast (not silently race) when another
    # instance (CLI or GUI) is already converting into this output folder.
    # Skipped for dry-run (touches nothing). Roadmap 131: while held, the
    # lock file carries the run identity ({"pid", "started_at"}) so a
    # watchdog identifies the primary CLI; the try/finally below releases it
    # on every return, so a clean exit REMOVES the record — a killed run
    # leaves a stale pid behind (check liveness with kill -0 before acting).
    _run_lock = None
    if not args.dry_run:
        from .run_lock import acquire_run_lock
        _run_lock = acquire_run_lock(output)
        if _run_lock is None:
            print(f"Error: output folder is locked by another instance: {output}", file=sys.stderr)
            print(f"       (lock file: {output / '.run.lock'})", file=sys.stderr)
            return 1

    # B106: run-wide stop handlers — _install_run_handlers. Installed after
    # the early-exit report modes (they returned above and keep their own
    # KeyboardInterrupt boundaries) and before the run-lock try block; the
    # finally below restores them alongside the lock release.
    _old_handlers = _install_run_handlers()

    try:
        # Thread counts — respect existing env vars, otherwise use all cores
        for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
            if not os.environ.get(var):
                os.environ[var] = str(cores)

        if not args.dry_run:
            # Create the output tree only when actually converting — dry-run touches nothing.
            output.mkdir(parents=True, exist_ok=True)
        window_name, window_end_hour, settings_start = _window_bounds(args.window, settings)

        _emit(f"Hardware:  {cores} CPU cores, {ram} MB RAM, {gpu} ({vram} MB VRAM)")
        _emit(f"Threads:   OMP/MKL/OPENBLAS = {cores} (cores: {cores})")
        _emit(f"OCR:       {backend_name}")
        _emit(f"Parallel:  {parallel}  |  DPI: {dpi}")
        _emit()
        _emit(f"Source:  {source}")
        _emit(f"Output:  {output}")
        if not explicit_output:
            _emit("EPUBs:   same folder as source PDF (default)")
        if settings_start is None:
            _emit(f"Window:  {window_name} (00:00–{window_end_hour:02d}:00)")
        else:
            _emit(f"Window:  settings ({settings_start:02d}:00–{window_end_hour:02d}:00)")
        _emit()
        # Roadmap 140: soft oversubscription guidance — the product of the
        # two concurrency knobs (jobs × parallel) is the real GPU pressure
        # (concurrent OCR streams); beyond the hardware's tier budget,
        # per-book durations stretch (the roadmap-119 A/B). Surfaced, never
        # clamped — the run proceeds regardless. stderr like the other
        # pre-run warnings (calibre/unknown-keys): never suppressed, and
        # --json consumers parse stdout untouched.
        from .hardware import oversubscription_warning
        _ow = oversubscription_warning(int(settings["jobs"]), parallel,
                                       vram, cores, ram)
        if _ow:
            print(_ow, file=sys.stderr)
        # Roadmap 148: per-machine jobs recommendation — the machine's own
        # measured best variant from its benchmark history (the same history
        # --benchmark writes; the shared resolve order). Guidance, never a
        # clamp (the roadmap-119 stance: measured data informs, it does not
        # switch); silent when the history is thin or the current value is
        # already the best. Best-effort: a history problem is silent, never
        # fatal (load_rows reports empty; the resolve/read wrap below covers
        # anything else). stderr like the other pre-run warnings.
        try:
            from .benchlog import jobs_recommendation, load_rows, resolve_history_path
            # Same resolve as the write side (explicit=args.benchmark or None):
            # an explicit --benchmark PATH wins over the auto-resolved history.
            _jr = jobs_recommendation(
                load_rows(resolve_history_path(explicit=args.benchmark or None,
                                               output_dir=output)),
                socket.gethostname(), int(settings["jobs"]))
            if _jr:
                print(_jr, file=sys.stderr)
        except Exception:
            logger.debug("jobs recommendation failed", exc_info=True)
        # Roadmap 126: run delimiter — the id every benchmark row this run
        # writes carries; filter the history by it to scope to this run.
        _emit(f"[RUN-START] {run_id}")
        _emit()

        # Bounded observation window (roadmap 38, --inbox-wait): watchdog-based
        # arrival collection for up to N seconds, then the one-shot drain below
        # converts everything present (arrivals during the window included).
        if args.inbox is not None and args.inbox_wait:
            from .inbox import observe_arrivals
            seen = observe_arrivals(source, args.inbox_wait,
                                    on_arrival=lambda name: _emit(f"  arrival: {name}"))
            _emit(f"Observation window: {seen} arrival(s) in {args.inbox_wait}s.")

        # Main processing loop
        pdfs = find_pdfs(source)
        if single_pdf is not None:
            # Single-file invocation — restrict to that exact PDF.
            pdfs = [p for p in pdfs if p == single_pdf]
        if args.files_from is not None:
            # Roadmap 54: explicit file-list subset — restrict discovery to the
            # listed paths (fleet splits, page-count-balanced partitions). Resume
            # state is keyed by source + relative path, so it is unaffected.
            pdfs = filter_pdfs_by_file_list(pdfs, args.files_from)
        if args.reconvert:
            if args.reconvert_reason:
                # Roadmap 95: reason-filtered reconvert — the recorded evidence
                # (progress.json statuses/reason + queue quality flags) is the
                # selector; the item-85 queue restriction is replaced, not
                # intersected (--files-from still intersects upstream). Force
                # bypasses exactly as with plain --reconvert.
                from .paths import filter_pdfs_by_reconvert_reason
                before = len(pdfs)
                pdfs = filter_pdfs_by_reconvert_reason(pdfs, args.reconvert_reason,
                                                      output, source)
                if pdfs:
                    _emit(f"Reconvert reasons ({', '.join(args.reconvert_reason)}): "
                          f"{len(pdfs)}/{before} PDF(s) selected — done marks "
                          "bypassed, deliverables overwrite in place.")
                else:
                    _emit(f"WARNING: reconvert reasons "
                          f"({', '.join(args.reconvert_reason)}) matched no "
                          "discovered PDFs — nothing to reconvert.")
            else:
                # Roadmap 85: bridge the reprocessing queue to the convert list — only
                # the queued sources re-run; done marks and existing Markdown are
                # bypassed (RunConfig.force below), deliverables overwrite in place.
                # Applied after --files-from so the two discovery refiners intersect.
                from .paths import filter_pdfs_by_queue
                pdfs = filter_pdfs_by_queue(pdfs, output / ".reprocess.jsonl", output, source)
                if pdfs:
                    _emit(f"Reconvert queue: {len(pdfs)} source(s) matched — done marks "
                          "bypassed, deliverables overwrite in place.")
                else:
                    _emit("WARNING: reprocessing queue matched no discovered PDFs — "
                          "nothing to reconvert.")
        # Roadmap 129: books the discovery caps skip — recorded here (path +
        # page count + the cap that skipped them) and reported at run end.
        # Report only: no auto-relaunch of the follow-up high-cap pass.
        _band_deferred: list[dict[str, Any]] = []
        if min_pages is not None or max_pages is not None:
            # Roadmap 90: page-count band — restrict the run to PDFs within the
            # inclusive band, AND-combined. Counts resolve through the item-70
            # owner (cache-first, probe-and-persist — a resume never re-probes);
            # undecidable counts ride through with a warning (never a hard gate).
            # Applied after the subset restrictions so the band intersects them;
            # resume state is unchanged — the band steers discovery only.
            # Roadmap 96: the bounds come from the flag or the settings keys
            # (resolved above — flag wins).
            from .paths import filter_pdfs_by_page_count
            from .progress import page_counts_for
            bounds = []
            if min_pages is not None:
                bounds.append(f">= {min_pages}")
            if max_pages is not None:
                bounds.append(f"<= {max_pages}")
            before = len(pdfs)
            counts = page_counts_for(output, source, pdfs)
            kept = filter_pdfs_by_page_count(pdfs, counts, min_pages, max_pages)
            # Roadmap 129: record the out-of-band books for the run-end
            # deferred-band report — discovery order preserved, the measured
            # counts (already resolved cache-first above) ride in the record.
            kept_set = set(kept)
            _band_deferred.extend(
                {"path": str(p), "pages": counts.get(p),
                 "cap": f"page band ({' and '.join(bounds)} pages)"}
                for p in pdfs if p not in kept_set)
            pdfs = kept
            _emit(f"Page-count band ({' and '.join(bounds)} pages): "
                  f"{len(pdfs)}/{before} PDF(s) selected.")
        if max_size is not None:
            # Roadmap 91: file-size cap — skip PDFs too large to finish inside one
            # run's wall-time cap (item 89). 'auto' resolves the hardware-calibrated
            # ceiling (hardware.max_size_default_mb — the memory-proportional
            # formula); N is a fixed whole-MB ceiling (parsed to bytes here); 0 =
            # no filter. Applied after the page-count band — the discovery refiners
            # intersect (AND); resume state unchanged (the cap steers discovery only).
            # Roadmap 96: the cap comes from the flag or the settings key
            # (resolved above — flag wins).
            from .hardware import max_size_default_mb
            from .paths import filter_pdfs_by_size
            cap_mb = max_size_default_mb() if max_size == "auto" else max_size
            if cap_mb > 0:
                before = len(pdfs)
                pre_cap = pdfs
                pdfs = filter_pdfs_by_size(pdfs, cap_mb * 1024 * 1024)
                origin = "auto" if max_size == "auto" else "fixed"
                # Roadmap 129: record the over-cap books for the run-end
                # deferred-band report. Page counts resolve through the item-70
                # owner (cache-first — books the band already probed cost
                # nothing); undecidable counts report as None (best-effort).
                from .progress import page_counts_for
                kept_set = set(pdfs)
                size_counts = page_counts_for(output, source, pre_cap)
                _band_deferred.extend(
                    {"path": str(p), "pages": size_counts.get(p),
                     "cap": f"file-size cap (<= {cap_mb} MB)"}
                    for p in pre_cap if p not in kept_set)
                _emit(f"File-size cap (<= {cap_mb} MB, {origin}): "
                      f"{len(pdfs)}/{before} PDF(s) selected.")
        # Roadmap 68: processing order — applied after the subset restrictions so
        # the requested order steers dispatch of the final list. Resume state is
        # keyed by source path, so ordering never affects resume.
        # Roadmap 70: --order pages resolves the counts first — the .progress.json
        # cache serves prior measurements, only the misses are probed (a one-time
        # pre-pass) — then sorts ascending.
        if args.order == "pages":
            from .progress import page_counts_for
            pdfs = order_pdfs(pdfs, args.order,
                              page_counts=page_counts_for(output, source, pdfs))
        else:
            pdfs = order_pdfs(pdfs, args.order)
        # Inbox policies (roadmap 38): quarantine-folder exclusion, the size-
        # stability guard, and the re-drop policy. Notes are reported below; the
        # convert list feeds the unchanged batch loop.
        inbox_notes: list[dict[str, Any]] = []
        if args.inbox is not None:
            from .inbox import apply_inbox_policy
            pdfs, inbox_notes = apply_inbox_policy(pdfs, source)
        total = len(pdfs)
        # Corrupt progress file → empty map; done-marks whose deliverables are
        # gone are dropped in one pass (shared with the GUI resume path via
        # progress.init_resume — the same sequence the worker runs).
        preserve_folders = bool(settings.get("preserve_folders", True))
        resume = init_resume(output, source, preserve_folders, explicit_output)
        progress, stale = resume["progress"], resume["stale"]
        # Validate the requested range against each PDF the run will actually
        # process (B93): a resumed run's --pages must not exit 2 over a book the
        # run skips untouched. The done-skip goes through the shared
        # resolve_resume owner (the same check the conversion loop runs,
        # run_state.py); --reconvert/--fresh (force) bypass the done mark, so
        # those books are validated like any other. Best-effort: skipped silently when
        # pypdfium2 is unavailable — surya_ocr will reject it. Per-document
        # probing is the shared pdfinfo.pdf_page_count owner (cohesion pass step
        # 19 / A11); None (library absent or document unreadable) ends the check,
        # exactly as the old whole-loop except did.
        if args.pages:
            from .pdfinfo import pdf_page_count
            from .progress import map_get, resolve_resume
            for p in pdfs:
                r = resolve_resume(output, source, p, explicit_output,
                                   map_get(resume["progress"], p, source),
                                   map_get(resume["epub_done"], p, source),
                                   preserve_folders)
                if r["done_skip"] and not (args.reconvert or args.fresh):
                    continue        # done-skip — this run leaves the book untouched
                n = pdf_page_count(p)
                if n is None:
                    break
                if max(args.pages) > n:
                    print(f"Error: --pages {args.pages_raw} exceeds {p.name} ({n} page(s))", file=sys.stderr)
                    return 2
        if resume["corrupt"]:
            _emit("WARNING: .progress.json is corrupt — treating all PDFs as untracked.")
        elif stale:
            _emit(f"WARNING: {len(stale)} done-marked PDF(s) have missing deliverables — treating as untracked.")
        if args.fresh:
            # Clean restart (roadmap 122): RunConfig.force bypasses the done marks
            # below — every book reconverts and its deliverables overwrite in place.
            _emit("Fresh run (--fresh): done marks bypassed — every book reconverts "
                  "and deliverables overwrite in place.")
        # Count already-converted PDFs (non-empty Markdown file = treated as converted).
        already = sum(1 for p in pdfs if md_exists_nonempty(md_path_for(output, source, p, preserve_folders)))

        _emit("=== Phase 1: Converting PDFs to Markdown (OCR) ===")
        _emit()
        _emit(f"Found {total} PDF(s) in {source}")
        _emit(f"Already converted: {already} / {total}")
        # Inbox skips (roadmap 38): partial files and unchanged re-drops.
        if inbox_notes:
            _emit()
            for note in inbox_notes:
                _emit(f"  [SKIP] {note['rel']} — {note['note']}")
        _emit()

        # Conversion-loop orchestrator (roadmap 27): the loop body — the
        # _dispatch/_handle closures over the run state — extracted to
        # run_state.py. Behaviour unchanged; cli passes the real callables,
        # tests inject fakes (the extraction's test seam).
        epub_done = resume["epub_done"]  # loaded by init_resume above (same read point)
        # Per-file benchmark rows (roadmap 63): when --benchmark is on, append one
        # history row per completed file as the run proceeds — multi-day runs carry
        # per-file timing from the first book onward, and a crash loses only the
        # in-flight file. The fingerprint is probed once and the history path
        # resolves with the same arguments as the run-end row, so both land in the
        # same file. Warn-only: an append failure never fails the run (the run-end
        # row keeps its own error policy).
        bench_file: Callable[[Path, str, float], None] | None = None
        if args.benchmark is not None and not args.dry_run:
            from .benchlog import fingerprint, record_file_row
            _bench_hw = fingerprint()
            _bench_pages = args.pages_raw if args.pages else "all"

            def _bench_file(pdf: Path, rel: str, secs: float) -> None:
                """Append one per-file benchmark row for a completed file (warn-only)."""
                try:
                    record_file_row(version=_version(), backend=backend_name,
                                    source=str(source), output_dir=output, pdf=pdf,
                                    rel=rel, seconds=secs, pages=_bench_pages,
                                    hw=_bench_hw, explicit=args.benchmark or None,
                                    run_id=run_id)
                except Exception as exc:
                    _emit(f"WARNING: per-file benchmark row failed for {rel}: {exc}")

            bench_file = _bench_file
        from .run_state import RunConfig, RunState, run_conversion
        state = RunState(RunConfig(
            source=source, output=output, parallel=parallel, dpi=dpi, cores=cores,
            explicit_output=explicit_output, backend=backend, backend_name=backend_name,
            lang=lang, preserve_folders=preserve_folders, strict_epub=strict_epub,
            dry_run=args.dry_run, verbose=args.verbose, page_range=args.pages,
            force_ocr=args.force_ocr, force=args.reconvert or args.fresh,
            jobs=int(settings["jobs"]),  # roadmap 118: the settings key carries the --jobs override
            retries=args.retries, max_hours=max_hours,  # roadmap 96: flag or settings key
            window_end_hour=window_end_hour, settings_start=settings_start,
            emit=_emit, consensus=args.consensus, layout=args.layout,
            allow_mount=bool(settings["allow_mount_output"]),  # roadmap 133
            epub_inline=args.epub_inline,  # roadmap 150: opt-in worker-side EPUB handoff
            bench_file=bench_file))
        # Window-sleep tracking for the energy figure (item 43): when the
        # sampler is active, record how long each window pause slept so the
        # row's energy excludes idle pause time (the sampler's add_inactive).
        if _power_sampler is not None:
            def _tracked_wait_for_window(*a: Any, **kw: Any) -> None:
                """Run the window wait, recording sleep time for the energy figure."""
                t0 = time.time()
                _wait_for_window(*a, **kw)
                _power_sampler.add_inactive(time.time() - t0)
            wait_for_window_fn = _tracked_wait_for_window
        else:
            wait_for_window_fn = _wait_for_window
        run_conversion(state, pdfs, progress, epub_done,
                       is_stopped=lambda: _stop_requested,
                       process_pdf=process_pdf,
                       make_epub_bg=_make_epub_bg,
                       wait_for_window=wait_for_window_fn)
        # Loop results live on the orchestrator; the downstream stages below read
        # them through these aliases (failures is appended to by the EPUB retry
        # pass — the same list object).
        count = state.count
        skipped = state.skipped
        window_count = state.window_count
        total_converted = state.total_converted
        epub_tracker = state.epub_tracker
        tracked_epubs = state.tracked_epubs
        rel_to_pdf = state.rel_to_pdf
        per_pdf = state.per_pdf
        failures = state.failures
        generated_markdowns = state.generated_markdowns
        retries_exhausted = state.retries_exhausted  # roadmap 88: cap-exhausted resume skips
        abandoned = state.abandoned  # roadmap 89: books abandoned at the wall-time cap this run
        abandoned_deferred = state.abandoned_deferred  # roadmap 89: resume skips of abandoned books
        deferred = state.deferred  # roadmap 98: books deferred on server health this run

        # Wait for background EPUB jobs
        _emit()
        _emit("━" * 64)
        _emit()
        epub_failures = 0
        epub_status: dict[str, str] = {}
        epub_failure_msgs: dict[str, str] = {}
        if args.dry_run:
            _emit("Dry run — no EPUB generation.")
        else:
            _emit("Waiting for EPUB generation (up to 3 hours)…")
            # B106: stop-aware wait — a stop request aborts it (the remainder
            # is killed+reaped, the kill_all semantics) instead of waiting out
            # the 3 h deadline; the stop path records the outcomes below.
            epub_tracker_results = wait_with_progress(epub_tracker,
                                                     is_stopped=lambda: _stop_requested)
            for rel, rc in epub_tracker_results:
                # wait_with_progress types the tracker key as str | Path
                # conservatively (non-CLI callers key by Path); the CLI tracks
                # rel-path strings (run_state.tracked_epubs / EpubJobTracker).
                rel = cast(str, rel)
                if rc == 0:
                    epub_status[rel] = "built"
                else:
                    epub_failures += 1
                    epub_failure_msgs[rel] = f"epub failed (exit {rc})"
                    epub_status[rel] = "failed"

            # B7: requeue failed EPUB jobs with exponential backoff instead of leaving
            # them unbuilt. Bounded (1 retry, 10s backoff — roadmap 92 cooldown) and
            # best-effort. Item 25: the retry loop itself lives in epub_jobs.retry_failed_epubs —
            # the same owner the GUI worker's drain path now uses.
            # B106: a stopped run skips the retry pass — a stop-killed EPUB job
            # records no retry event (the manager-kill semantics); the book's EPUB
            # rebuilds on resume (done-mark + missing-EPUB branch).
            if epub_failure_msgs and not _stop_requested:
                retryable: list[tuple[str, Path, Path]] = []
                retry_pdfs: dict[str, Path] = {}  # rel → source PDF for the relaunch covers
                for rel in list(epub_failure_msgs):
                    retry_pdf = rel_to_pdf.get(rel)
                    retry_md = md_path_for(output, source, retry_pdf, preserve_folders) if retry_pdf is not None else None
                    epub_file = tracked_epubs.get(rel)
                    if retry_pdf is None or epub_file is None or retry_md is None or not retry_md.exists():
                        # Cannot rebuild (missing input or paths) — keep the failure.
                        continue
                    retryable.append((rel, retry_md, epub_file))
                    retry_pdfs[rel] = retry_pdf
                if retryable:
                    for rel, ok in retry_failed_epubs(
                        retryable,
                        relaunch=lambda label, md, ef: _make_epub_bg(
                            md, ef, strict_epub, cover=cover_for(retry_pdfs[label], md.parent)),
                        on_log=lambda label, msg: _emit(f"  {msg}"),
                    ):
                        if ok:
                            epub_failure_msgs.pop(rel, None)
                            epub_status[rel] = "built"
                epub_failures = len(epub_failure_msgs)
                # Roadmap 88: a surviving EPUB failure is a terminal failure event —
                # record it through the shared retry-cap owner (the same owner the
                # OCR-failure branch uses — one attempt per event, both stages).
                from .retry_policy import record_failure
                for rel, msg in epub_failure_msgs.items():
                    failed_pdf = rel_to_pdf.get(rel)
                    if failed_pdf is not None:
                        record_failure(output, source, failed_pdf, rel, msg, args.retries)
                for rel, msg in epub_failure_msgs.items():
                    failures.append({"pdf": rel, "error": msg})

            # Record the EPUB outcome per file so resume can tell a missing EPUB
            # apart from an EPUB that failed to build. The key is the source-
            # relative path (roadmap 64 — portable across hosts), which is what
            # epub_status is keyed by and what rel_to_pdf resolves from.
            for rel, st in epub_status.items():
                done_pdf = rel_to_pdf.get(rel)
                if done_pdf is not None:
                    set_epub_done(output, rel, st == "built")

            # Item 41: on-complete hook — fire once per successfully built EPUB
            # (initial builds and successful retries alike; failures never fire).
            # Warn-only: a failed/hung script logs a warning and never blocks.
            hook_script = str(settings.get("on_complete") or "").strip()
            if hook_script:
                for rel, st in epub_status.items():
                    if st != "built":
                        continue
                    done_pdf = rel_to_pdf.get(rel)
                    if done_pdf is None:
                        continue
                    md = md_path_for(output, source, done_pdf, preserve_folders)
                    warn = run_completion_hook(hook_script, tracked_epubs.get(rel), md, done_pdf)
                    if warn:
                        _emit(f"  {warn}")
            if epub_failures:
                print(f"WARNING: {epub_failures} EPUB job(s) failed.", file=sys.stderr)

            # C3: push finished EPUBs into the Calibre library
            if calibre and not args.dry_run:
                from .calibre import push_to_library
                # Final outcomes from the post-retry epub_status map.
                final_rc = {rel: (0 if st == "built" else 1) for rel, st in epub_status.items()}
                pushed = 0
                for rel, rc in final_rc.items():
                    if rc != 0:
                        continue
                    epub_path = tracked_epubs.get(rel)
                    if epub_path and push_to_library(epub_path):
                        pushed += 1
                if pushed:
                    _emit(f"   Calibre:           pushed {pushed} EPUB(s) into library")

        # Quality-gated LM post-correction (roadmap 48): after conversion, the
        # reprocessing queue (.reprocess.jsonl — items 46/47 flags) is consumed
        # by a small local LM pass: flagged books' Markdown is repaired (never
        # polished), self-verified, and rebuilt to EPUB when verification passes;
        # rejected books stay flagged for human review. Opt-in, backend
        # machine-conditional (roadmap 67 — a remote OpenAI-compatible endpoint
        # via PDFS_EPUB_LM_BASE_URL or the local mlx-lm adapter; absent means a
        # warning and an untouched queue, never a failure). The pass runs before
        # the Markdown cleanup so the queue's books still have their Markdown.
        if args.lm_correct and not args.dry_run:
            from . import lm_correction
            # Roadmap 67: the backend is selected by env — a remote
            # OpenAI-compatible endpoint when PDFS_EPUB_LM_BASE_URL is set,
            # else the local MLX adapter; None means neither is available.
            generate = lm_correction.make_lm_generate()
            if generate is None:
                _emit("  [WARN] --lm-correct: no LM backend — skipping "
                      "(install mlx-lm in the env, or set PDFS_EPUB_LM_BASE_URL "
                      "for a remote endpoint)")
            else:
                from .calibre import push_to_library
                lm_correction.run_lm_correction(
                    output, generate, source_dir=source,
                    preserve_folders=preserve_folders,
                    explicit_output=explicit_output, strict_epub=strict_epub,
                    emit=_emit,
                    push_calibre=push_to_library if calibre else None)

        # Delete intermediary Markdown for files created this run, unless kept
        if should_cleanup(keep_markdown, args.dry_run, generated_markdowns):
            deleted = delete_intermediate_markdown(generated_markdowns)
            _emit(f"Deleted {deleted} intermediary markdown folder(s).")

        # Inbox quarantine (roadmap 38): failed PDFs move out of the watched
        # folder with a fingerprint record (the re-drop policy consumes it on the
        # next run). Dry-runs move nothing. The report shape is pinned in tests.
        quarantined: list[dict[str, Any]] = []
        if args.inbox is not None and not args.dry_run and failures:
            from .inbox import format_quarantine_report, quarantine_pdf
            for f in failures:
                pdf = source / f["pdf"]  # failures carry source-relative paths
                if pdf.is_file():
                    try:
                        quarantined.append(quarantine_pdf(pdf, source, f.get("error", "OCR failed")))
                    except (ValueError, OSError) as e:
                        _emit(f"  [WARN] quarantine failed for {f['pdf']}: {e}")
            if quarantined:
                _emit()
                _emit(format_quarantine_report(quarantined))

        # Summary
        _emit()
        _emit("━" * 64)
        _emit()
        if args.dry_run:
            _emit("✅ Dry run complete — nothing was converted.")
            _emit(f"   Would convert:     {count}")
            _emit(f"   Already converted: {skipped}")
        else:
            _emit("✅ Conversion complete!")
            _emit(f"   Total converted:   {total_converted}")
            _emit(f"   Skipped (done):    {skipped}")
        if retries_exhausted:
            _emit(f"   Retries exhausted: {retries_exhausted}")
        if abandoned:
            _emit(f"   Abandoned (wall-time): {abandoned}")
        if abandoned_deferred:
            _emit(f"   Abandoned (deferred at resume): {abandoned_deferred}")
        if deferred:
            _emit(f"   Deferred (server unhealthy): {deferred}")
        _emit(f"   This window:       {window_count}")
        # Per-file durations (item 20): only the files this run actually processed
        # (converted/failed) — resume-skips and dry-runs carry no timing.
        timed = [(e["pdf"], e["seconds"]) for e in per_pdf if "seconds" in e]
        if timed:
            _emit()
            _emit("   Per-file durations:")
            for rel, secs in timed:
                _emit(f"     {rel}: {secs:.1f} s")
        _emit()
        if explicit_output:
            _emit(f"   EPUBs saved to:    {output}")
        else:
            _emit("   EPUBs saved to:    same folder as source PDF (default)")
        _emit(f"   Markdowns:         {source} → {output} (organized)")
        _emit("━" * 64)

        if _stop_requested:
            _emit("Interrupted.")
            return 130
        # End the energy measurement window (item 43) — the summary and the
        # benchmark row below both carry the measurements (None when not sampled).
        power_measurements = _power_sampler.stop() if _power_sampler is not None else None

        # Markdown results table (copy/paste-ready for docs/user/benchmarking.md),
        # or the same fields as JSON inside the --json payload.
        from .hardware import gpu_backend_lib, gpu_enabled
        summary = _run_summary(
            source=source, single_pdf=single_pdf, pages_raw=args.pages_raw if args.pages else None,
            total=total, converted=total_converted, skipped=skipped, failures=failures,
            epub_failures=epub_failures, window_count=window_count,
            wall_seconds=time.time() - _run_start, backend_name=backend_name,
            gpu=gpu, vram=vram, cores=cores, gpu_enabled=gpu_enabled(),
            backend_lib=gpu_backend_lib(), python_ver=sys.version.split()[0],
            date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            quarantined=quarantined, power=power_measurements,
        )
        if not args.json:
            _emit()
            _emit(_markdown_summary(summary))
        if args.json:
            emit_json({
                "summary": summary,
                "total": total,
                "converted": total_converted,
                "skipped": skipped,
                "retries_exhausted": retries_exhausted,
                "abandoned": abandoned,
                "abandoned_deferred": abandoned_deferred,
                "deferred": deferred,
                "failed": len(failures),
                "epub_failures": epub_failures,
                "window_count": window_count,
                "per_pdf": _per_pdf_with_epub(per_pdf, epub_status, epub_failure_msgs),
                "failures": [{**f, "code": 1 if f.get("error") else 2} for f in failures],
            })

        # Opportunistic benchmark collection (item 20): append one history row
        # for this run. Skipped for dry-runs (nothing measured) and interrupts
        # (the early return above never reaches here). The chosen location is
        # logged to stderr so a --json stdout stays clean. The collection flow
        # is the shared benchlog.record_history_row (cohesion pass step 13);
        # the CLI keeps its explicit-path and page-range semantics, and a
        # failure here propagates as before. _bench_hist tracks whether a row
        # was written — the RUN-END delimiter below names the file when it was.
        _bench_hist: str | None = None
        if args.benchmark is not None and not args.dry_run:
            from .benchlog import record_history_row
            hist = record_history_row(
                version=_version(), backend=backend_name, source=str(source),
                output_dir=output, pages=args.pages_raw if args.pages else "all",
                page_range=args.pages, pdfs=pdfs,
                durations={e["pdf"]: e["seconds"] for e in per_pdf if "seconds" in e},
                wall_seconds=time.time() - _run_start,
                total=total, converted=total_converted, skipped=skipped,
                failed=len(failures), failures=failures, power=power_measurements,
                explicit=args.benchmark or None, run_id=run_id,
                jobs=int(settings["jobs"]),  # roadmap 137: the resolved jobs value
            )
            _bench_hist = str(hist)
            print(f"Benchmark: appended history row to {hist}", file=sys.stderr)

        # Roadmap 129: run-end deferred-band report — books the discovery caps
        # (--max-pages / --max-size) left for a follow-up high-cap pass, listed
        # with path + page count + the cap that skipped them. Report only: no
        # auto-relaunch. Log lines + a report file beside the output root
        # (overwritten per run; _emit keeps a --json stdout clean). Interrupted
        # runs return earlier and write no report — matching the bench policy.
        if _band_deferred:
            _emit(f"Deferred band: {len(_band_deferred)} book(s) skipped by the "
                  f"discovery caps — left for a follow-up high-cap pass.")
            for _d in _band_deferred:
                _pages = _d["pages"]
                _emit(f"[BAND-DEFERRED] {_d['path']} — "
                      f"{_pages if _pages is not None else '?'} pages — {_d['cap']}")
            try:
                report = output / "deferred-band.txt"
                report.write_text(
                    "\n".join(
                        [f"deferred-band report — run {run_id}",
                         f"generated {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')} (UTC)",
                         "report-only: these books were skipped by the discovery caps — "
                         "relaunch a high-cap pass over them manually.",
                         *[f"{d['path']}\t{d['pages'] if d['pages'] is not None else ''}\t{d['cap']}"
                           for d in _band_deferred],
                        ]
                    ) + "\n", encoding="utf-8")
                _emit(f"Deferred-band report: {report}")
            except OSError as exc:
                _emit(f"WARNING: deferred-band report write failed: {exc}")

        # Roadmap 126: run summary delimiter — the id names this invocation's
        # rows; filter the history by run_id to scope reporting to this run
        # ("this run" vs "ever"). Interrupts return earlier (above) and get no
        # delimiter — matching the bench-row policy for interrupted runs.
        _end_line = (f"[RUN-END] {run_id} converted {total_converted}/{total} "
                     f"failed {len(failures)}")
        if _bench_hist:
            _end_line += f" · rows in {_bench_hist}"
        _emit(_end_line)

        # Exit 1 when any OCR/EPUB step failed — callers (CI, piped consumers)
        # must not read a failure-laden run as success.
        return 1 if (failures or epub_failures) else 0
    finally:
        # B106: restore the handlers installed for the run (the run lock is
        # released either way below).
        _restore_run_handlers(_old_handlers)
        # Roadmap 131: every return from main() releases the
        # lock — the held-guard makes this idempotent, and the
        # unlink takes the run identity with it.
        if _run_lock is not None:
            _run_lock.release()


def _pdf_code(status: str, epub: str) -> int:
    """Numeric per-PDF status code: 0 ok · 1 failed · 2 EPUB failed ·
    3 skipped · 4 retries exhausted (roadmap 88) · 5 abandoned (roadmap 89) ·
    6 deferred on server health (roadmap 98)."""
    if status == "deferred":
        return 6
    if status == "abandoned":
        return 5
    if status == "retries-exhausted":
        return 4
    if status == "skipped":
        return 3
    if status == "failed":
        return 1
    if epub == "failed":
        return 2
    return 0


def _per_pdf_with_epub(per_pdf: list[dict[str, Any]], epub_status: dict[str, Any],
                       epub_failures: dict[str, Any]) -> list[dict[str, Any]]:
    """Attach a per-file EPUB outcome + numeric status code to each per_pdf entry."""
    out = []
    for entry in per_pdf:
        # Every per_pdf entry is built with a "pdf" key (run_state owns the
        # construction) — the cast keeps the str-key contract for the dict
        # lookups below (entry.get would yield Any | None).
        rel = cast(str, entry.get("pdf"))
        status = str(entry.get("status") or "")
        if status == "dry-run" or status == "pending":
            epub = "pending"
        elif status == "skipped":
            epub = "skipped"
        elif status == "failed":
            epub = "skipped"  # OCR never completed; no EPUB outcome
        elif status == "retries-exhausted":
            epub = "skipped"  # cap exhausted (roadmap 88); no EPUB outcome this run
        elif status == "abandoned":
            epub = "skipped"  # wall-time cap bound (roadmap 89); no EPUB outcome this run
        elif status == "epub-rebuilt":
            # EPUB-REBUILD files get the same outcome mapping as converted files.
            epub = epub_status.get(rel, "failed" if rel in epub_failures else "built")
        else:
            epub = epub_status.get(rel, "failed" if rel in epub_failures else "built")
        out.append({**entry, "epub": epub, "code": _pdf_code(status, epub)})
    return out


if __name__ == "__main__":
    sys.exit(main())
