"""Shared pipeline logic for pdfs-to-epub.

Purpose: single entry point used by both the CLI and the GUI so that OCR,
metadata injection and EPUB generation behave identically in both front ends.

Inputs : a directory of PDFs (source_dir) plus an output directory.
Outputs: per-PDF Markdown under the output tree (preserving the source layout),
plus EPUB files (next to the source PDF by default, or in the output folder
when the output folder was given explicitly).

Pipeline position (stage chain):
  1. OCR with surya_ocr (Surya 2.5, llama.cpp + ROCm)  -> Markdown
  2. Metadata injection (PDF metadata -> YAML front matter)
  3. EPUB generation (Markdown -> EPUB3 via Pandoc)

The CLI entry points are `main` (full conversion) and `cli_main` (orchestrated
detect/list/single-PDF JSON modes). Stage chain: OcrStage, MetadataStage,
EpubStage; OCR_ONLY_CHAIN composes only the OCR stage.

Usage:
    python3 -m pdfs_to_epub.pipeline --source /path/to/pdfs --output /path/to/output
    python3 -m pdfs_to_epub.pipeline --pipeline ocr-only
"""

import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .constants import COVER_DPI
from .cover import cover_image
from .epub import make_epub

# Local imports
from .hardware import (
    auto_parallel,
    default_dpi,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
    parallel_default,
)
from .json_utils import emit_json
from .metadata import inject_metadata_for
from .ocr import get_backend, resolve_backend_name
from .paths import (
    _check_inside,  # noqa: F401  # re-exported: tests bind pipeline._check_inside
    common_ancestor,  # noqa: F401  # re-exported: GUI imports pipeline.common_ancestor
    epub_path_for,
    find_pdfs,
    md_exists_nonempty,  # re-exported: cli imports pipeline.md_exists_nonempty
    md_path_for,
)
from .validation import add_ocr_args, check_cpu_cores, check_dpi, check_parallel

# Module-level logger; all pipeline messages go through it.
logger = logging.getLogger(__name__)



def _backend(backend: object | None = None):
    """Resolve a backend name/instance to an OCRBackend instance."""
    # No backend given: resolve the configured default name and instantiate it.
    if backend is None:
        return get_backend(resolve_backend_name())
    # String: treat as a backend name and instantiate.
    if isinstance(backend, str):
        return get_backend(backend)
    # Already an instance: pass through unchanged.
    return backend


def run_pipeline(
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int | None = None,
    pipeline: str = "full",
    explicit_output: bool = False,
    preserve_folders: bool = True,
    force_ocr: bool = False,
) -> dict:
    """
    Run the PDF to EPUB conversion pipeline.

    Args:
        source_dir: Directory containing the source PDFs.
        output_dir: Directory for intermediate Markdown files.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        pipeline: "full" (OCR + metadata + EPUB) or "ocr-only" (OCR only).
        force_ocr: Skip the born-digital text-layer fast path (item 18).

    Returns:
        Dictionary with conversion statistics:
            {
                "total": <int>,
                "converted": <int>,
                "skipped": <int>,
                "failed": <int>,
                "durations": {<rel_path>: <seconds>},  # per-PDF wall time (item 20)
                "failures": [{"pdf": <rel_path>, "error": <str>}],
            }
    """
    # Auto-detect parallelism from VRAM if not provided (parallel == 0/unset).
    if not parallel:
        parallel = parallel_default()

    # Auto-detect CPU cores if not provided.
    if cpu_cores is None:
        cpu_cores = detect_cpu_cores()

    # Get the PDF files (recursive, case-insensitive, symlinks skipped)
    pdf_files = find_pdfs(source_dir)

    if not pdf_files:
        logger.warning("No PDFs found in %s", source_dir)
        return {"total": 0, "converted": 0, "skipped": 0, "failed": 0,
                "durations": {}, "failures": []}

    logger.info("Found %d PDFs in %s", len(pdf_files), source_dir)

    # Pre-scan: count already-converted PDFs. B31: non-empty Markdown is the
    # rule everywhere (md_exists_nonempty — same owner as resolve_resume and
    # the CLI count), so a zero-byte md (crash mid-write) is re-OCRed here too.
    skipped = 0
    for pdf in pdf_files:
        if md_exists_nonempty(md_path_for(output_dir, source_dir, pdf, preserve_folders)):
            skipped += 1

    # Short-circuit: everything is already converted, nothing to do.
    if skipped == len(pdf_files):
        logger.info("All PDFs already converted. Skipping.")
        return {"total": len(pdf_files), "converted": 0, "skipped": len(pdf_files),
                "failed": 0, "durations": {}, "failures": []}

    # B31: non-empty rule (md_exists_nonempty) — matches the pre-scan above.
    unconverted = [p for p in pdf_files if not md_exists_nonempty(md_path_for(output_dir, source_dir, p, preserve_folders))]
    logger.info("Processing %d/%d PDFs", len(unconverted), len(pdf_files))

    # Process remaining PDFs
    converted = 0
    failed = 0
    # Per-PDF wall time and failure details (item 20) — keyed by relative path
    # so benchmark rows can report which file was slow without re-probing.
    durations: dict[str, float] = {}
    failures: list[dict] = []

    # Process PDFs sequentially (OCR is GPU-bound; parallelism is handled inside surya_ocr)
    for pdf in unconverted:
        rel_path = str(pdf.relative_to(source_dir))
        t0 = time.time()
        if pipeline == "ocr-only":
            result = run_single_pdf(pdf, output_dir, parallel, dpi, cpu_cores, explicit_output=explicit_output,
                                    preserve_folders=preserve_folders, force_ocr=force_ocr)
        else:
            result = run_full_pipeline(pdf, output_dir, parallel, dpi, cpu_cores, pipeline, explicit_output=explicit_output,
                                       preserve_folders=preserve_folders, force_ocr=force_ocr)
        durations[rel_path] = round(time.time() - t0, 2)

        # A None result means OCR failed outright; a dict with success=False is a handled failure.
        if result is None:
            failed += 1
            failures.append({"pdf": rel_path, "error": "OCR failed"})
        elif result["success"]:
            converted += 1
        else:
            failed += 1
            failures.append({"pdf": rel_path, "error": str(result.get("error") or "failed")})

    return {
        "total": len(pdf_files),
        "converted": converted,
        "skipped": skipped,
        "failed": failed,
        "durations": durations,
        "failures": failures,
    }


# ── Pipeline stage chain (D8) ──────────────────────────────────────────
# A pipeline is a composable list of stages; "ocr-only" composes [OcrStage]
# (the GUI's path) and "full" composes [OcrStage, MetadataStage, EpubStage].
# The pipeline flag selects the chain instead of branching inline.

@dataclass
class StageContext:
    """Mutable carry object threaded through the stage chain.

    md_file/epub_file are required: _make_ctx always sets them, and the stages
    use them unconditionally.
    """

    pdf_path: Path          # input PDF
    output_dir: Path        # intermediate Markdown/EPUB output root
    parallel: int           # number of inference workers (GPU cores)
    dpi: int                # OCR resolution
    cpu_cores: int          # CPU cores for CPU fallback
    md_file: Path           # Markdown output path (set by _make_ctx)
    epub_file: Path         # EPUB output path (set by _make_ctx)
    backend: object = None  # OCR backend name/instance; None = resolve configured default
    progress_cb: object = None  # optional page-progress callback
    page_range: list[int] | None = None  # optional 1-indexed page restriction
    force_ocr: bool = False # skip the born-digital text-layer fast path (item 18)
    consensus: bool = False # opt-in cross-engine consensus gate (roadmap 37)
    layout: bool = False    # opt-in layout-aware structure pass (roadmap 35)
    ocr_result: Path | None = None   # set by OcrStage (the .md path)
    metadata: dict | None = None     # set by MetadataStage
    metadata_error: str | None = None  # set if front-matter injection failed
    epub_error: str | None = None    # set if EPUB generation failed
    lang: str = "en"        # front-matter language tag


class _OcrFailed(Exception):
    """Internal control flow: the OCR backend returned None.

    Raised by OcrStage instead of returning a falsy value so the chain can
    abort cleanly; caught in run_single_pdf / run_full_pipeline.
    """


class OcrStage:
    """OCR → Markdown (backend dispatch, unchanged)."""

    def __call__(self, ctx: StageContext) -> None:
        """OcrStage: run OCR via the backend; raise _OcrFailed when the backend returns None."""
        base = ctx.pdf_path.stem
        logger.info(
            "OCR: %s (DPI=%d, workers=%d, CPU cores=%d)",
            ctx.pdf_path.name, ctx.dpi, ctx.parallel, ctx.cpu_cores,
        )
        # OCR runs into the parent of the per-PDF .md dir; keep_alive leaves the
        # produced Markdown in place so later stages can read it.
        result = _backend(ctx.backend).run(
            ctx.pdf_path,
            ctx.md_file.parent.parent,
            parallel=ctx.parallel,
            dpi=ctx.dpi,
            cpu_cores=ctx.cpu_cores,
            keep_alive=True,
            progress_cb=ctx.progress_cb,
            page_range=ctx.page_range,
            force_ocr=ctx.force_ocr,
            consensus=ctx.consensus,
            layout=ctx.layout,
        )
        # Backend returning None means OCR failed; abort the chain via _OcrFailed.
        if result is None:
            logger.error("OCR failed for %s", ctx.pdf_path.name)
            raise _OcrFailed(ctx.pdf_path.name)

        logger.info("OCR complete: %s", base + ".md")
        ctx.ocr_result = result


class MetadataStage:
    """Step 2 — YAML front-matter injection from PDF metadata."""

    def __call__(self, ctx: StageContext) -> None:
        """MetadataStage: extract PDF metadata and inject it into the markdown front matter.

        Routes through inject_metadata_for — the shared pipeline path (the GUI
        already uses it) that merges a Calibre library's curated metadata.opf
        over the PDF's embedded dict. Calling inject_metadata directly (the
        former B42 wiring) only sees the Markdown — whose parent is the output
        folder on explicit-output runs — so the OPF beside the source PDF was
        never read and front matter fell back to the PDF's own dict.

        Best-effort: a failed extract/inject is recorded (ctx.metadata_error)
        and the conversion continues with empty metadata.
        """
        logger.info("Step 2: Extracting metadata...")
        try:
            metadata = inject_metadata_for(ctx.pdf_path, ctx.md_file, lang=ctx.lang)
        except Exception as e:
            # Best-effort: record the failure but keep going (conversion continues).
            logger.warning("metadata injection failed for %s: %s", ctx.pdf_path.stem, e)
            ctx.metadata_error = str(e)
            metadata = {}
        logger.info("Metadata injected: title=%s", metadata.get("title", "N/A"))
        ctx.metadata = metadata


class EpubStage:
    """Step 3 — EPUB generation (failures logged, conversion continues)."""

    def __call__(self, ctx: StageContext) -> None:
        """EpubStage: generate the EPUB; failures are logged and swallowed (conversion continues)."""
        logger.info("Step 3: Generating EPUB...")
        try:
            # B3: render first page as the EPUB cover (no CLI flag; first page only)
            cover = cover_image(ctx.pdf_path, ctx.md_file.parent, dpi=COVER_DPI)
            make_epub(ctx.md_file, ctx.epub_file, use_resource_path=True, cover=cover)
            logger.info("EPUB generated: %s", ctx.epub_file.name)
        except Exception as e:
            # Failures are logged and swallowed (conversion continues) but recorded.
            ctx.epub_error = str(e)
            logger.warning("EPUB generation failed for %s: %s", ctx.pdf_path.stem, e)


#: Stage lists by pipeline mode (mirrors the backend Strategy pattern).
OCR_ONLY_CHAIN = (OcrStage,)
FULL_CHAIN = (OcrStage, MetadataStage, EpubStage)


def _make_ctx(pdf_path: Path, output_dir: Path, parallel: int, dpi: int, cpu_cores: int,
              backend=None, progress_cb=None, source_dir: Path | None = None,
              explicit_output: bool | None = None, lang: str = "en",
              page_range: list[int] | None = None,
              preserve_folders: bool = True,
              force_ocr: bool = False,
              consensus: bool = False,
              layout: bool = False) -> StageContext:
    """Build a StageContext from the caller's args (shared by run_single_pdf / run_full_pipeline)."""
    # Default source dir to the PDF's own directory (single-file invocations).
    source_dir = Path(source_dir) if source_dir is not None else Path(pdf_path).parent
    if explicit_output is None:
        explicit_output = False  # default to non-explicit layout
    return StageContext(
        pdf_path=pdf_path,
        output_dir=output_dir,
        parallel=parallel,
        dpi=dpi,
        cpu_cores=cpu_cores,
        backend=backend,
        progress_cb=progress_cb,
        md_file=md_path_for(output_dir, source_dir, pdf_path, preserve_folders),
        epub_file=epub_path_for(pdf_path, source_dir, output_dir, explicit_output, preserve_folders),
        lang=lang,
        page_range=page_range,
        force_ocr=force_ocr,
        consensus=consensus,
        layout=layout,
    )


def _run_stages(ctx: StageContext, chain: tuple) -> StageContext:
    """Run a chain of stages in declared order."""
    for stage_cls in chain:
        # Instantiate-then-call each stage in declared order.
        stage_cls()(ctx)
    return ctx


def run_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    progress_cb=None,
    backend=None,
    lang: str = "en",
    explicit_output: bool = False,
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
) -> dict | None:
    """Run OCR on a single PDF via the OCR-only chain.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for OCR output.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        cpu_cores: Number of CPU cores for CPU fallback.
        progress_cb: Optional callable(fraction) — page-progress estimate.
        force_ocr: Skip the born-digital text-layer fast path (item 18).

    Returns:
        Dictionary with result or None if failed.
    """
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, cpu_cores,
                    backend=backend, progress_cb=progress_cb, lang=lang, explicit_output=explicit_output,
                    page_range=page_range, preserve_folders=preserve_folders, force_ocr=force_ocr)
    try:
        _run_stages(ctx, OCR_ONLY_CHAIN)
    except _OcrFailed:
        # Backend returned None during OCR; report failure to caller.
        return None
    except Exception as e:
        logger.error("OCR stage failed for %s: %s", ctx.pdf_path.name, e)
        return None
    return {"success": True, "path": ctx.ocr_result}


def run_full_pipeline(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    pipeline: str = "full",
    backend=None,
    lang: str = "en",
    explicit_output: bool = False,
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
) -> dict:
    """Run the full pipeline for a single PDF: OCR → metadata → EPUB.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for intermediate output.
        parallel: Number of parallel inference workers.
        dpi: OCR/resolution DPI.
        cpu_cores: Number of CPU cores for CPU fallback.
        force_ocr: Skip the born-digital text-layer fast path (item 18).

    Returns:
        Dictionary with conversion details.
    """
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, cpu_cores, backend=backend, lang=lang,
                    explicit_output=explicit_output, page_range=page_range, preserve_folders=preserve_folders,
                    force_ocr=force_ocr)
    try:
        # Ensure the EPUB output directory exists before the EpubStage writes.
        ctx.epub_file.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        logger.error("Cannot create EPUB parent dir for %s: %s", ctx.pdf_path.name, e)
        return {"success": False, "error": f"cannot create output dir: {e}"}

    # "full" = OCR + metadata + EPUB; other modes stop after metadata.
    chain = FULL_CHAIN if pipeline == "full" else (OcrStage, MetadataStage)
    try:
        _run_stages(ctx, chain)
    except _OcrFailed:
        return {"success": False, "error": "OCR failed"}
    except Exception as e:
        logger.error("Pipeline failed for %s: %s", ctx.pdf_path.name, e)
        return {"success": False, "error": str(e)}

    result = {
        "success": ctx.epub_error is None,
        "md_file": str(ctx.md_file.relative_to(output_dir) if ctx.md_file.is_relative_to(output_dir) else ctx.md_file),
        "epub_file": ctx.epub_file.name,
    }
    # Surface metadata injection failure (if any) without failing the conversion.
    if ctx.metadata_error:
        result["metadata_error"] = ctx.metadata_error
    # Surface EPUB failure: success flips to False so callers can tell OCR success
    # from EPUB failure.
    if ctx.epub_error:
        result["epub_error"] = ctx.epub_error
    return result


def main(argv: list[str] | None = None) -> int:
    """Entry point for the command-line tool.

    Usage:
        python3 -m pdfs_to_epub.pipeline --source DIR --output DIR
        python3 -m pdfs_to_epub.pipeline --pipeline ocr-only --source DIR --output DIR

    Args:
        argv: Command-line arguments (defaults to sys.argv).

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    import argparse

    parser = argparse.ArgumentParser(
        description="Convert PDFs to Markdown + EPUB books.",
        epilog="Example: pdfs-to-epub.pipeline --source ./samples --output ./output",
    )
    parser.add_argument("--source", type=Path, default=Path("."),
                        help="Source directory containing the PDFs")
    parser.add_argument("--output", type=Path, default=None,
                        help="Output directory (default: <source>/output)")
    add_ocr_args(parser, dpi_default=None)
    parser.add_argument("--pipeline", choices=("full", "ocr-only"), default="full",
                        help="full = OCR + metadata + EPUB; ocr-only = OCR only")
    args = parser.parse_args(argv)

    # Validate numeric args (parallel only checked when non-zero; dpi always checked).
    try:
        if args.parallel:
            args.parallel = check_parallel(args.parallel)
        args.dpi = check_dpi(args.dpi) if args.dpi is not None else default_dpi()
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    # Validate source directory
    if not args.source.exists():
        print(f"Error: Source directory '{args.source}' does not exist.", file=sys.stderr)
        return 1

    # Resolve and validate output directory
    try:
        explicit_output = args.output is not None
        args.output = resolve_output_dir(str(args.output) if args.output else None, args.source, explicit=explicit_output)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    # Ensure output directory exists
    args.output.mkdir(parents=True, exist_ok=True)

    # Run the pipeline
    results = run_pipeline(
        args.source,
        args.output,
        args.parallel,
        args.dpi,
        pipeline=args.pipeline,
        explicit_output=explicit_output,
        force_ocr=args.force_ocr,
    )

    # Print summary
    print("\n=== Conversion Summary ===")
    print(f"  Total: {results['total']} PDFs")
    print(f"  Converted: {results['converted']}")
    print(f"  Skipped: {results['skipped']}")
    print(f"  Failed: {results['failed']}")
    print("========================")

    return 0 if results["failed"] == 0 else 1


# ─── CLI orchestration helpers ─────────────────────────────────────────────────
# These functions are shared by the CLI (bash) and the GUI. The CLI keeps only
# window-pausing and background EPUB jobs in bash; everything else lives here.


# Output-path validation (E4)
#
# Absolute system directories under which an output directory is refused.
# The root "/" is handled specially (every absolute path is relative to it).
SYSTEM_DIRS: tuple[Path, ...] = (
    Path("/etc"), Path("/usr"), Path("/opt"), Path("/var"), Path("/boot"),
    Path("/sys"), Path("/proc"), Path("/bin"), Path("/sbin"),
    Path("/lib"), Path("/lib64"),
)

def _system_dirs() -> tuple[Path, ...]:
    """SYSTEM_DIRS resolved so macOS symlinked roots (/etc → /private/etc, ...) match."""
    return tuple(d.resolve() for d in SYSTEM_DIRS)


def _resolve_real(path: Path) -> Path:
    """Resolve path following symlinks on the deepest existing ancestor.

    Unlike Path.resolve() this does not require the full path to exist.
    """
    path = Path(os.path.normpath(path.expanduser()))
    parts: list[str] = []
    ancestor = path
    # Walk up to the deepest ancestor that exists (path itself may not exist).
    while not ancestor.exists() and ancestor != ancestor.parent:
        parts.append(ancestor.name)
        ancestor = ancestor.parent
    real = ancestor.resolve()
    # Re-append the not-yet-existing tail components.
    for part in reversed(parts):
        real = real / part
    return real


def resolve_output_dir(raw: str | Path | None, source_dir: Path, *, explicit: bool = False) -> Path:
    """Resolve the output directory, refusing system/root-owned paths.

    raw is the configured/given output path (None/empty → default
    <resolved source>/output). The returned path is always absolute and
    resolved. Raises ValueError on refusal (log the message, exit).
    """
    source_dir = Path(source_dir)
    if raw is None or str(raw).strip() == "":
        # Default: <resolved source>/output. Verify it stays inside source.
        resolved_source = source_dir.resolve()
        out = resolved_source / "output"
        if not out.is_relative_to(resolved_source):
            raise ValueError(
                f"default output path {out} escapes source directory {resolved_source}"
            )
        if _is_system(out) or _is_system(resolved_source):
            raise ValueError(f"refusing output directory inside system path: {out}")
        logger.info("default output: %s", out)
        return out

    out = _resolve_real(Path(raw))
    if _is_system(out):
        raise ValueError(f"refusing output directory inside system path: {out}")
    logger.info("output directory: %s", out)
    return out


def _is_system(path: Path) -> bool:
    """True when the path equals or nests inside a system directory.

    A path with an ancestor named "src" is treated as a workspace tree
    (e.g. /usr/local/src/pdfs-to-epub, ~/src/pdfs-to-epub), not a system
    path — the "src" folder marks the project root the user intends to
    write into.
    """
    path = path.resolve()
    # The root "/" is refused outright (every absolute path is relative to it).
    if path == Path("/"):
        return True
    # External storage (drives mounted under /mnt) is never a safe output location.
    if path == Path("/mnt") or path.is_relative_to(Path("/mnt")):
        return True
    # Workspace exception: an ancestor "src" marks a workspace tree only when the
    # src ancestor is itself a known workspace root (~/src or /usr/local/src) —
    # not any arbitrary "src" folder under a system directory.
    home = Path.home()
    for a in path.parents:
        if a.name == "src" and (a == Path("/usr/local/src").resolve() or a.is_relative_to(home)):
            return False
    return any(path == d or path.is_relative_to(d) for d in _system_dirs())


def process_pdf(
    pdf: Path,
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    explicit_output: bool,
    dry_run: bool = False,
    verbose: bool = False,
    backend=None,
    lang: str = "en",
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
    consensus: bool = False,
    layout: bool = False,
) -> dict:
    """Run the per-PDF orchestration: skip check, OCR, metadata injection.

    Composes the shared stage chain (OcrStage + MetadataStage) instead of
    re-implementing the OCR/metadata sequence inline — the same stages the
    run_single_pdf / run_full_pipeline paths run. No EpubStage: the CLI and
    the GUI launch EPUB jobs themselves in the background.

    Returns a dict with:
        status: "dry-run" | "skipped" | "converted" | "failed"
        rel_path, stem, md_file, epub_file, already_converted
    """
    pdf = Path(pdf)
    source_dir = Path(source_dir)
    output_dir = resolve_output_dir(str(output_dir), source_dir, explicit=explicit_output)
    rel_path = pdf.relative_to(source_dir)
    stem = pdf.stem

    # Shared context builder — resolves md_file/epub_file with the same
    # layout rules as the stage-chain paths (md_path_for/epub_path_for), so
    # the per-file paths can never drift between the two orchestrations.
    ctx = _make_ctx(pdf, output_dir, parallel, dpi, cpu_cores,
                    backend=backend, source_dir=source_dir,
                    explicit_output=explicit_output, lang=lang,
                    page_range=page_range, preserve_folders=preserve_folders,
                    force_ocr=force_ocr, consensus=consensus, layout=layout)

    # Skip check (B31): non-empty Markdown means this PDF was converted — the
    # same rule as resolve_resume and the CLI's already-converted count; a
    # zero-byte md (crash mid-write) re-runs OCR instead of skipping.
    already_converted = md_exists_nonempty(ctx.md_file)

    result = {
        "status": None,
        "rel_path": str(rel_path),
        "stem": stem,
        "md_file": str(ctx.md_file),
        "epub_file": str(ctx.epub_file),
        "already_converted": already_converted,
    }

    if dry_run:
        result["status"] = "dry-run"
        return result

    if already_converted:
        result["status"] = "skipped"
        return result

    try:
        # OCR then metadata injection via the shared stages. Only _OcrFailed
        # is handled here — any other exception propagates to the caller,
        # matching the pre-refactor contract.
        _run_stages(ctx, (OcrStage, MetadataStage))
    except _OcrFailed:
        # Backend returned None during OCR; report failure to caller.
        result["status"] = "failed"
        result["error"] = "OCR failed"
        return result

    # Surface metadata injection failure (best-effort — conversion continues).
    if ctx.metadata_error:
        result["metadata_error"] = ctx.metadata_error

    result["status"] = "converted"
    return result


def hardware_json() -> dict:
    """Return hardware detection + auto-detected defaults as a dict."""
    # Imported lazily to keep module import light.
    from .hardware import auto_parallel, detect_hardware

    hw = detect_hardware()
    return {
        "cores": hw["cores"],
        "model": hw["model"],
        "ram_mb": hw["ram_mb"],
        "vram_mb": hw["vram_mb"],
        "gpu_name": hw["gpu_name"],
        "gpu_vendor": hw["gpu_vendor"],
        "parallel": auto_parallel(hw["vram_mb"], hw["cores"], hw["ram_mb"]),
    }


def settings_json(settings_file: Path | None = None) -> dict:
    """Return the shared settings.yml defaults as a dict.

    Reads the given settings file (default: <repo>/settings.yml, gitignored)
    and returns the keys the CLI uses: parallel, dpi, output_dir. Missing or
    invalid values are omitted.
    """
    from .settings import cli_settings_json

    return cli_settings_json(settings_file)


def cli_main(argv: list[str] | None = None) -> int:
    """CLI entry point for the CLI orchestration.

    Modes:
        --detect                          Print hardware JSON and exit
        --list --source DIR [--output DIR] Print PDF list JSON and exit
        --pdf PDF --source DIR --output DIR [--parallel N] [--dpi N]
            [--cpu-cores N] [--explicit-output] [--dry-run] [--verbose]
            [--force-ocr]
            Print per-PDF JSON and exit
    """
    import argparse

    parser = argparse.ArgumentParser(description="pdfs-to-epub CLI orchestration")
    parser.add_argument("--detect", action="store_true", help="Print hardware detection JSON and exit")
    parser.add_argument("--settings", action="store_true", help="Print settings.yml defaults JSON and exit")
    parser.add_argument("--settings-file", type=Path, default=None, help="Path to settings.yml (default: <repo>/settings.yml)")
    parser.add_argument("--list", action="store_true", help="Print PDF list JSON and exit")
    parser.add_argument("--pdf", type=Path, help="Single PDF to process")
    parser.add_argument("--source", type=Path, help="Source directory")
    parser.add_argument("--output", type=Path, help="Output directory")
    add_ocr_args(parser, dpi_default=None)
    parser.add_argument("--cpu-cores", type=int, default=0, help="CPU cores (0 = auto)")
    parser.add_argument("--explicit-output", action="store_true", help="Output folder was explicitly given")
    parser.add_argument("--dry-run", action="store_true", help="Print planned actions without doing them")
    parser.add_argument("--verbose", action="store_true", help="Print extra debug output")
    args = parser.parse_args(argv)

    # Validate numeric args; 0 means "auto" and is skipped.
    try:
        if args.parallel:
            args.parallel = check_parallel(args.parallel)
        args.dpi = check_dpi(args.dpi) if args.dpi is not None else default_dpi()
        if args.cpu_cores:
            args.cpu_cores = check_cpu_cores(args.cpu_cores)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    if args.detect:
        emit_json(hardware_json())
        return 0

    if args.settings:
        emit_json(settings_json(args.settings_file))
        return 0

    if args.list:
        if not args.source:
            print("Error: --source required for --list", file=sys.stderr)
            return 2
        source = args.source.resolve()
        if not source.exists():
            print(f"Error: source directory '{args.source}' does not exist.", file=sys.stderr)
            return 2
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdfs = find_pdfs(source)
        # B31: non-empty rule (md_exists_nonempty) — matches the CLI --list
        # count in cli.py; a zero-byte md is not "already converted".
        already = sum(1 for p in pdfs if md_exists_nonempty(md_path_for(output, source, p)))
        emit_json({
            "pdfs": [str(p) for p in pdfs],
            "total": len(pdfs),
            "already_converted": already,
        })
        return 0

    if args.pdf:
        # Single-PDF mode: needs both source and output.
        if not args.source or not args.output:
            print("Error: --pdf requires --source and --output", file=sys.stderr)
            return 2
        source = args.source.resolve()
        if not source.exists():
            print(f"Error: source directory '{args.source}' does not exist.", file=sys.stderr)
            return 2
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.explicit_output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdf = args.pdf.resolve()
        if not pdf.is_file():
            print(f"Error: --pdf not a file: {pdf}", file=sys.stderr)
            return 2
        # Auto-detect cores/parallelism when not given (0 means auto).
        cpu_cores = args.cpu_cores or detect_cpu_cores()
        parallel = args.parallel or auto_parallel(detect_vram_mb(), cpu_cores, detect_ram_mb())
        try:
            result = process_pdf(
                pdf, source, output,
                parallel, args.dpi, cpu_cores,
                args.explicit_output, args.dry_run, args.verbose,
                force_ocr=args.force_ocr,
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        emit_json(result)
        return 1 if result.get("status") == "failed" else 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(cli_main())


# ── Per-run cover-image cache (item 8) ─────────────────────────────────────────
# cover_image() re-renders the first page every call; resolving it once per
# (pdf, out_dir) keeps repeated calls cheap across the CLI and the GUI.
_COVER_CACHE: dict[tuple[str, str], Path | None] = {}


def cover_for(pdf: Path, out_dir: Path) -> Path | None:
    """Cached cover_image(): per-(pdf, out_dir) resolution, shared across calls."""
    from .cover import cover_image
    try:
        key = (str(Path(pdf).resolve()), str(Path(out_dir).resolve()))
    except Exception:
        key = (str(pdf), str(out_dir))
    if key not in _COVER_CACHE:
        _COVER_CACHE[key] = cover_image(pdf, out_dir)
    return _COVER_CACHE[key]
