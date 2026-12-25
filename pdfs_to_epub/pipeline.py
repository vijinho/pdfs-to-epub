"""Shared pipeline logic for pdfs-to-epub.

Both the CLI and GUI call functions from here.
Pipeline:
  1. OCR with marker_single (GPU-accelerated via Surya)
  2. Metadata injection (PDF metadata → YAML front matter)
  3. EPUB generation (Markdown → EPUB3 via Pandoc)

Usage:
    python3 -m pdfs_to_epub.pipeline --source /path/to/pdfs --output /path/to/output
    python3 -m pdfs_to_epub.pipeline --pipeline ocr-only
"""

import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .epub import make_epub

# Local imports
from .hardware import (
    auto_batch_size,
    auto_parallel,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
)
from .json_utils import emit_json
from .metadata import extract_pdf_meta, inject_metadata
from .ocr import get_backend, resolve_backend_name

logger = logging.getLogger(__name__)



def _backend(backend=None):
    """Resolve a backend name/instance to an OCRBackend instance."""
    if backend is None:
        return get_backend(resolve_backend_name())
    if isinstance(backend, str):
        return get_backend(backend)
    return backend


def run_pipeline(
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int | None = None,
    pipeline: str = "full",
) -> dict:
    """
    Run the PDF to EPUB conversion pipeline.

    Args:
        source_dir: Directory containing the source PDFs.
        output_dir: Directory for intermediate Markdown files.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        detector_batch_size: Number of pages per detection batch.
        pipeline: "full" (OCR + metadata + EPUB) or "ocr-only" (OCR only).

    Returns:
        Dictionary with conversion statistics:
            {
                "total": <int>,
                "converted": <int>,
                "skipped": <int>,
                "failed": <int>,
            }
    """
    # Auto-detect parallelism from VRAM if not provided
    if not parallel:
        vram_mb = detect_vram_mb()
        parallel = auto_parallel(vram_mb, detect_cpu_cores(), detect_ram_mb())

    # Auto-detect detector batch size from VRAM if not provided
    if not detector_batch_size:
        vram_mb = detect_vram_mb()
        detector_batch_size = auto_batch_size(vram_mb, detect_cpu_cores(), detect_ram_mb())

    # Auto-detect CPU cores if not provided
    if cpu_cores is None:
        cpu_cores = detect_cpu_cores()

    # Get the number of PDF files (case-insensitive)
    pdf_files = list(source_dir.glob("*.pdf")) + list(source_dir.glob("*.PDF"))
    pdf_files.sort()

    if not pdf_files:
        logger.warning("No PDFs found in %s", source_dir)
        return {"total": 0, "converted": 0, "skipped": 0, "failed": 0}

    logger.info("Found %d PDFs in %s", len(pdf_files), source_dir)

    # Pre-scan: count already-converted PDFs (those with a matching .md file)
    skipped = 0
    for pdf in pdf_files:
        if md_path_for(output_dir, source_dir, pdf).exists():
            skipped += 1

    if skipped == len(pdf_files):
        logger.info("All PDFs already converted. Skipping.")
        return {"total": len(pdf_files), "converted": 0, "skipped": len(pdf_files), "failed": 0}

    unconverted = [p for p in pdf_files if not md_path_for(output_dir, source_dir, p).exists()]
    logger.info("Processing %d/%d PDFs", len(unconverted), len(pdf_files))

    # Process remaining PDFs
    converted = 0
    failed = 0

    # Process PDFs sequentially (OCR is GPU-bound; parallelism is handled inside marker_single)
    for pdf in unconverted:
        if pipeline == "ocr-only":
            result = run_single_pdf(pdf, output_dir, parallel, dpi, detector_batch_size, cpu_cores)
        else:
            result = run_full_pipeline(pdf, output_dir, parallel, dpi, detector_batch_size, cpu_cores, pipeline)

        if result is None:
            failed += 1
        elif result["success"]:
            converted += 1
        else:
            failed += 1

    return {
        "total": len(pdf_files),
        "converted": converted,
        "skipped": skipped,
        "failed": failed,
    }


# ── Pipeline stage chain (D8) ──────────────────────────────────────────
# A pipeline is a composable list of stages; "ocr-only" composes [OcrStage]
# (the GUI's path) and "full" composes [OcrStage, MetadataStage, EpubStage].
# The pipeline flag selects the chain instead of branching inline.

@dataclass
class StageContext:
    """Mutable carry object threaded through the stage chain."""

    pdf_path: Path
    output_dir: Path
    parallel: int
    dpi: int
    detector_batch_size: int
    cpu_cores: int
    backend: object = None
    progress_cb: object = None
    md_file: Path | None = None
    epub_file: Path | None = None
    ocr_result: Path | None = None
    metadata: dict | None = None


class _OcrFailed(Exception):
    """Internal control flow: the OCR backend returned None."""


class OcrStage:
    """OCR → Markdown (backend dispatch, unchanged)."""

    def __call__(self, ctx: StageContext) -> None:
        """OcrStage: run OCR via the backend; raise _OcrFailed when the backend returns None."""
        base = ctx.pdf_path.stem
        mdc_dir = ctx.output_dir / base
        mdc_dir.mkdir(parents=True, exist_ok=True)

        logger.info(
            "OCR: %s (DPI=%d, workers=%d, CPU cores=%d)",
            ctx.pdf_path.name, ctx.dpi, ctx.parallel, ctx.cpu_cores,
        )
        result = _backend(ctx.backend).run(
            ctx.pdf_path,
            mdc_dir,
            parallel=ctx.parallel,
            dpi=ctx.dpi,
            detector_batch_size=ctx.detector_batch_size,
            cpu_cores=ctx.cpu_cores,
            keep_alive=True,
            progress_cb=ctx.progress_cb,
        )
        if result is None:
            logger.error("OCR failed for %s", ctx.pdf_path.name)
            raise _OcrFailed(ctx.pdf_path.name)

        logger.info("OCR complete: %s", base + ".md")
        ctx.ocr_result = result


class MetadataStage:
    """Step 2 — YAML front-matter injection from PDF metadata."""

    def __call__(self, ctx: StageContext) -> None:
        """MetadataStage: extract PDF metadata and inject it into the markdown front matter."""
        logger.info("Step 2: Extracting metadata...")
        metadata = extract_pdf_meta(ctx.pdf_path)
        inject_metadata(ctx.md_file, metadata)
        logger.info("Metadata injected: title=%s", metadata.get("title", "N/A"))
        ctx.metadata = metadata


class EpubStage:
    """Step 3 — EPUB generation (failures logged, conversion continues)."""

    def __call__(self, ctx: StageContext) -> None:
        """EpubStage: generate the EPUB; failures are logged and swallowed (conversion continues)."""
        logger.info("Step 3: Generating EPUB...")
        try:
            make_epub(ctx.md_file, ctx.epub_file, use_resource_path=True)
            logger.info("EPUB generated: %s", ctx.epub_file.name)
        except Exception as e:
            logger.warning("EPUB generation failed for %s: %s", ctx.pdf_path.stem, e)
            # Continue anyway


#: Stage lists by pipeline mode (mirrors the backend Strategy pattern).
OCR_ONLY_CHAIN = (OcrStage,)
FULL_CHAIN = (OcrStage, MetadataStage, EpubStage)


def _make_ctx(pdf_path, output_dir, parallel, dpi, detector_batch_size, cpu_cores,
              backend=None, progress_cb=None, source_dir=None, explicit_output=None) -> StageContext:
    """Build a StageContext from the caller's args (shared by run_single_pdf / run_full_pipeline)."""
    source_dir = Path(source_dir) if source_dir is not None else Path(pdf_path).parent
    if explicit_output is None:
        explicit_output = bool(output_dir)
    return StageContext(
        pdf_path=pdf_path,
        output_dir=output_dir,
        parallel=parallel,
        dpi=dpi,
        detector_batch_size=detector_batch_size,
        cpu_cores=cpu_cores,
        backend=backend,
        progress_cb=progress_cb,
        md_file=md_path_for(output_dir, source_dir, pdf_path),
        epub_file=epub_path_for(pdf_path, source_dir, output_dir, explicit_output),
    )


"""Run a chain of stages in declared order."""
def _run_stages(ctx: StageContext, chain) -> StageContext:
    for stage_cls in chain:
        stage_cls()(ctx)
    return ctx


def run_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
    progress_cb=None,
    backend=None,
) -> dict | None:
    """Run OCR on a single PDF via the OCR-only chain.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for OCR output.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        detector_batch_size: Number of pages per detection batch.
        cpu_cores: Number of CPU cores for CPU fallback.
        progress_cb: Optional callable(fraction) — page-progress estimate.

    Returns:
        Dictionary with result or None if failed.
    """
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, detector_batch_size,
                    cpu_cores, backend=backend, progress_cb=progress_cb)
    try:
        _run_stages(ctx, OCR_ONLY_CHAIN)
    except _OcrFailed:
        return None
    return {"success": True, "path": ctx.ocr_result}


def run_full_pipeline(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
    pipeline: str = "full",
    backend=None,
) -> dict:
    """Run the full pipeline for a single PDF: OCR → metadata → EPUB.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for intermediate output.
        parallel: Number of parallel inference workers.
        dpi: OCR/resolution DPI.
        detector_batch_size: Number of pages per detection batch.
        cpu_cores: Number of CPU cores for CPU fallback.

    Returns:
        Dictionary with conversion details.
    """
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, detector_batch_size,
                    cpu_cores, backend=backend)
    ctx.epub_file.parent.mkdir(parents=True, exist_ok=True)

    chain = FULL_CHAIN if pipeline == "full" else (OcrStage, MetadataStage)
    try:
        _run_stages(ctx, chain)
    except _OcrFailed:
        return {"success": False, "error": "OCR failed"}

    return {
        "success": True,
        "md_file": str(ctx.md_file.relative_to(output_dir)),
        "epub_file": ctx.epub_file.name,
    }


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
    parser.add_argument("--output", type=Path, default=Path("."),
                        help="Output directory for Markdown files")
    parser.add_argument("--parallel", type=int, default=0,
                        help="Inference workers (0 = auto)")
    parser.add_argument("--dpi", type=int, default=96, help="OCR DPI")
    parser.add_argument("--detector-batch-size", type=int, default=0,
                        help="Detector batch size (0 = auto)")
    parser.add_argument("--pipeline", choices=("full", "ocr-only"), default="full",
                        help="full = OCR + metadata + EPUB; ocr-only = OCR only")
    args = parser.parse_args(argv)

    # Validate source directory
    if not args.source.exists():
        print(f"Error: Source directory '{args.source}' does not exist.", file=sys.stderr)
        return 1

    # Resolve and validate output directory
    try:
        args.output = resolve_output_dir(str(args.output), args.source, explicit=True)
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
        args.detector_batch_size,
        pipeline=args.pipeline,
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


def _resolve_real(path: Path) -> Path:
    """Resolve path following symlinks on the deepest existing ancestor.

    Unlike Path.resolve() this does not require the full path to exist.
    """
    path = Path(os.path.normpath(path.expanduser()))
    parts: list[str] = []
    ancestor = path
    while not ancestor.exists() and ancestor != ancestor.parent:
        parts.append(ancestor.name)
        ancestor = ancestor.parent
    real = ancestor.resolve()
    for part in reversed(parts):
        real = real / part
    return real


def resolve_output_dir(raw, source_dir: Path, *, explicit: bool = False) -> Path:
    """Resolve the output directory, refusing system/root-owned paths.

    raw is the configured/given output path (None/empty → default
    <resolved source>/output). The returned path is always absolute and
    resolved. Raises ValueError on refusal (log the message, exit).
    """
    source_dir = Path(source_dir)
    if raw is None or str(raw).strip() == "":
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


"""True when the path equals or nests inside a system directory."""

def _is_system(path: Path) -> bool:
    if path == Path("/"):
        return True
    return any(path == d or path.is_relative_to(d) for d in SYSTEM_DIRS)


def _check_inside(path: Path, root: Path, label: str) -> Path:
    """Refuse a computed path that escapes root. Returns path (absolute)."""
    path = Path(path)
    root = Path(root).resolve()
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"{label} {path} escapes output directory {root}")
    return path


def find_pdfs(source_dir: Path) -> list[Path]:
    """Return all PDFs under source_dir (recursive, case-insensitive, sorted).

    Symlinked directories are skipped (logged) — recursive discovery must not
    follow links into trees outside the source.
    """
    source_dir = Path(source_dir)
    pdfs: list[Path] = []
    for root, dirs, files in os.walk(source_dir):
        root_path = Path(root)
        for d in list(dirs):
            p = root_path / d
            if p.is_symlink():
                logger.info("skipping symlinked directory: %s", p)
                dirs.remove(d)
        for filename in files:
            p = root_path / filename
            if p.is_file() and p.suffix.lower() == ".pdf":
                pdfs.append(p)
    return sorted(pdfs)


def common_ancestor(paths):
    """Common ancestor directory of `paths` — the source root for the preserved layout."""
    dirs = [Path(p).resolve().parent for p in paths]
    if not dirs:
        return Path.cwd()
    root = dirs[0]
    for d in dirs[1:]:
        while not d.is_relative_to(root):
            root = root.parent
    return root


def md_path_for(output_dir: Path, source_dir: Path, pdf: Path) -> Path:
    """Return the Markdown path for a PDF: <output>/<rel_parent>/<stem>/<stem>.md."""
    rel = pdf.relative_to(source_dir)
    path = Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.md"
    return _check_inside(path, output_dir, "markdown path")


def epub_path_for(pdf: Path, source_dir: Path, output_dir: Path, explicit_output: bool) -> Path:
    """Return the EPUB path for a PDF.

    Explicit output folder → EPUB next to the Markdown (in the output folder).
    Default → EPUB next to the source PDF.
    """
    if explicit_output:
        rel = pdf.relative_to(source_dir)
        path = Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.epub"
        return _check_inside(path, output_dir, "epub path")
    return pdf.parent / f"{pdf.stem}.epub"


def process_pdf(
    pdf: Path,
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
    explicit_output: bool,
    dry_run: bool = False,
    verbose: bool = False,
    backend=None,
) -> dict:
    """Run the per-PDF orchestration: skip check, OCR, metadata injection.

    Returns a dict with:
        status: "dry-run" | "skipped" | "converted" | "failed"
        rel_path, stem, md_file, epub_file, already_converted
    """
    pdf = Path(pdf)
    source_dir = Path(source_dir)
    output_dir = resolve_output_dir(str(output_dir), source_dir, explicit=explicit_output)
    rel_path = pdf.relative_to(source_dir)
    stem = pdf.stem
    out_dir = output_dir / rel_path.parent
    md_file = out_dir / stem / f"{stem}.md"
    epub_file = epub_path_for(pdf, source_dir, output_dir, explicit_output)
    already_converted = md_file.exists()

    result = {
        "status": None,
        "rel_path": str(rel_path),
        "stem": stem,
        "md_file": str(md_file),
        "epub_file": str(epub_file),
        "already_converted": already_converted,
    }

    if dry_run:
        result["status"] = "dry-run"
        return result

    if already_converted:
        result["status"] = "skipped"
        return result

    # OCR via the selected backend
    ocr_result = _backend(backend).run(
        pdf,
        out_dir,
        parallel=parallel,
        dpi=dpi,
        detector_batch_size=detector_batch_size,
        cpu_cores=cpu_cores,
        keep_alive=True,
    )
    if ocr_result is None:
        result["status"] = "failed"
        result["error"] = "OCR failed"
        return result

    # Metadata injection (best-effort)
    try:
        metadata = extract_pdf_meta(pdf)
        inject_metadata(md_file, metadata)
    except Exception as e:
        logger.warning("metadata injection failed for %s: %s", stem, e)
        result["metadata_error"] = str(e)

    result["status"] = "converted"
    return result


def hardware_json() -> dict:
    """Return hardware detection + auto-detected defaults as a dict."""
    from .hardware import auto_batch_size, auto_parallel, detect_hardware

    hw = detect_hardware()
    return {
        "cores": hw["cores"],
        "model": hw["model"],
        "ram_mb": hw["ram_mb"],
        "vram_mb": hw["vram_mb"],
        "gpu_name": hw["gpu_name"],
        "gpu_vendor": hw["gpu_vendor"],
        "parallel": auto_parallel(hw["vram_mb"], hw["cores"], hw["ram_mb"]),
        "detector_batch_size": auto_batch_size(hw["vram_mb"], hw["cores"], hw["ram_mb"]),
    }


def settings_json(settings_file: Path | None = None) -> dict:
    """Return the shared settings.yaml defaults as a dict.

    Reads the given settings file (default: <repo>/settings.yaml, gitignored)
    and returns the keys the CLI uses: parallel, dpi, detector_batch_size,
    output_dir. Missing or invalid values are omitted.
    """
    from .settings import cli_settings_json

    return cli_settings_json(settings_file)


def cli_main(argv: list[str] | None = None) -> int:
    """CLI entry point for the CLI orchestration.

    Modes:
        --detect                          Print hardware JSON and exit
        --list --source DIR [--output DIR] Print PDF list JSON and exit
        --pdf PDF --source DIR --output DIR [--parallel N] [--dpi N]
            [--detector-batch-size N] [--cpu-cores N] [--explicit-output]
            [--dry-run] [--verbose]       Print per-PDF JSON and exit
    """
    import argparse

    parser = argparse.ArgumentParser(description="pdfs-to-epub CLI orchestration")
    parser.add_argument("--detect", action="store_true", help="Print hardware detection JSON and exit")
    parser.add_argument("--settings", action="store_true", help="Print settings.yaml defaults JSON and exit")
    parser.add_argument("--settings-file", type=Path, default=None, help="Path to settings.yaml (default: <repo>/settings.yaml)")
    parser.add_argument("--list", action="store_true", help="Print PDF list JSON and exit")
    parser.add_argument("--pdf", type=Path, help="Single PDF to process")
    parser.add_argument("--source", type=Path, help="Source directory")
    parser.add_argument("--output", type=Path, help="Output directory")
    parser.add_argument("--parallel", type=int, default=0, help="Inference workers (0 = auto)")
    parser.add_argument("--dpi", type=int, default=96, help="OCR DPI")
    parser.add_argument("--detector-batch-size", type=int, default=0, help="Detector batch size (0 = auto)")
    parser.add_argument("--cpu-cores", type=int, default=0, help="CPU cores (0 = auto)")
    parser.add_argument("--explicit-output", action="store_true", help="Output folder was explicitly given")
    parser.add_argument("--dry-run", action="store_true", help="Print planned actions without doing them")
    parser.add_argument("--verbose", action="store_true", help="Print extra debug output")
    args = parser.parse_args(argv)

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
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdfs = find_pdfs(source)
        already = sum(1 for p in pdfs if md_path_for(output, source, p).exists())
        emit_json({
            "pdfs": [str(p) for p in pdfs],
            "total": len(pdfs),
            "already_converted": already,
        })
        return 0

    if args.pdf:
        if not args.source or not args.output:
            print("Error: --pdf requires --source and --output", file=sys.stderr)
            return 2
        source = args.source.resolve()
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.explicit_output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdf = args.pdf.resolve()
        cpu_cores = args.cpu_cores or detect_cpu_cores()
        parallel = args.parallel or auto_parallel(detect_vram_mb(), cpu_cores)
        detector_batch_size = args.detector_batch_size or auto_batch_size(detect_vram_mb(), cpu_cores)
        try:
            result = process_pdf(
                pdf, source, output,
                parallel, args.dpi, detector_batch_size, cpu_cores,
                args.explicit_output, args.dry_run, args.verbose,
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
