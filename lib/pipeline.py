"""Shared pipeline logic for pdfs-to-epub.

Both the CLI and GUI call functions from here.
Pipeline:
  1. OCR with marker_single (GPU-accelerated via Surya)
  2. Metadata injection (PDF metadata → YAML front matter)
  3. EPUB generation (Markdown → EPUB3 via Pandoc)

Usage:
    python3 -m lib.pipeline --source /path/to/pdfs --output /path/to/output
    python3 -m lib.pipeline --pipeline ocr-only
"""

import os
import sys
import json
import logging
import shutil
from pathlib import Path
from typing import Optional, List, Tuple

# Local imports
from .hardware import detect_vram_mb, detect_cpu_cores
from .marker import run_marker_single
from .epub import make_epub
from .metadata import extract_pdf_meta, inject_metadata


logger = logging.getLogger(__name__)


def run_pipeline(
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: Optional[int] = None,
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
        parallel = max(1, min(detect_cpu_cores(), vram_mb // 2))

    # Auto-detect detector batch size from VRAM if not provided
    if not detector_batch_size:
        vram_mb = detect_vram_mb()
        detector_batch_size = max(1, vram_mb // 32)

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
        md_file = output_dir / pdf.stem / pdf.stem / f"{pdf.stem}.md"
        if md_file.exists():
            skipped += 1

    if skipped == len(pdf_files):
        logger.info("All PDFs already converted. Skipping.")
        return {"total": len(pdf_files), "converted": 0, "skipped": len(pdf_files), "failed": 0}

    logger.info("Processing %d/%d PDFs", len(pdf_files), len(pdf_files) - skipped)

    # Process remaining PDFs
    unconverted = [p for p in pdf_files if not (output_dir / p.stem / p.stem / f"{p.stem}.md").exists()]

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


def run_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
) -> Optional[dict]:
    """Run OCR on a single PDF file.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for OCR output.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        detector_batch_size: Number of pages per detection batch.
        cpu_cores: Number of CPU cores for CPU fallback.

    Returns:
        Dictionary with result or None if failed.
    """
    base = pdf_path.stem
    mdc_dir = output_dir / base
    mdc_dir.mkdir(parents=True, exist_ok=True)

    logger.info("OCR: %s (DPI=%d, workers=%d, CPU cores=%d)", pdf_path.name, dpi, parallel, cpu_cores)

    result = run_marker_single(
        pdf_path,
        mdc_dir,
        parallel,
        dpi,
        detector_batch_size,
        cpu_cores,
        keep_alive=True,
    )

    if result is None:
        logger.error("OCR failed for %s", pdf_path.name)
        return None

    logger.info("OCR complete: %s", base + ".md")
    return {"success": True, "path": result}


def run_full_pipeline(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
    pipeline: str = "full",
) -> dict:
    """Run the full pipeline for a single PDF.

    Steps:
      1. OCR → Markdown
      2. Metadata injection (YAML front matter)
      3. EPUB generation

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
    base = pdf_path.stem
    md_file = output_dir / base / base / f"{base}.md"
    epub_file = pdf_path.parent / base / f"{base}.epub"
    epub_file.parent.mkdir(parents=True, exist_ok=True)

    # Step 1: OCR
    logger.info("Step 1: OCR with marker_single (DPI=%d, batch=%d)", dpi, detector_batch_size)

    result = run_marker_single(
        pdf_path,
        output_dir / base,
        parallel,
        dpi,
        detector_batch_size,
        cpu_cores,
        keep_alive=True,
    )

    if result is None:
        logger.error("OCR failed for %s", pdf_path.name)
        return {"success": False, "error": "OCR failed"}

    logger.info("OCR complete: %s", base + ".md")

    # Step 2: Metadata injection
    logger.info("Step 2: Extracting metadata...")
    metadata = extract_pdf_meta(pdf_path)
    inject_metadata(md_file, metadata)
    logger.info("Metadata injected: title=%s", metadata.get("title", "N/A"))

    # Step 3: EPUB generation
    if pipeline == "full":
        logger.info("Step 3: Generating EPUB...")
        try:
            make_epub(md_file, epub_file, use_resource_path=True)
            logger.info("EPUB generated: %s", epub_file.name)
        except Exception as e:
            logger.warning("EPUB generation failed for %s: %s", base, e)
            # Continue anyway

    return {
        "success": True,
        "md_file": str(md_file.relative_to(output_dir)),
        "epub_file": str(epub_file.name),
    }


def run_pipeline_parallel(
    pdf_files: list[Path],
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int,
) -> Tuple[list, int]:
    """Run the pipeline in parallel across multiple file lists.

    Args:
        pdf_files: List of PDF file paths.
        output_dir: Directory for intermediate Markdown output.
        parallel: Number of parallel threads.
        dpi: OCR/resolution DPI.
        detector_batch_size: Pages per detection batch.
        cpu_cores: Number of CPU cores for CPU fallback.

    Returns:
        Tuple of (list of results, total_skipped).
    """
    skipped = 0
    results = []

    for pdf in pdf_files:
        base = pdf.stem
        md_file = output_dir / base / base / f"{base}.md"

        if md_file.exists():
            skipped += 1
            continue

        result = run_single_pdf(pdf, output_dir, parallel, dpi, detector_batch_size, cpu_cores)
        results.append(result)

    return results, skipped


def main(argv: List[str] = None) -> int:
    """Entry point for the command-line tool.

    Usage:
        python3 -m lib.pipeline --source /path/to/pdfs --output /path/to/output
        python3 -m lib.pipeline --pipeline ocr-only --source /path/to/pdfs --output /path/to/output

    Args:
        argv: Command-line arguments (defaults to sys.argv).

    Returns:
        Exit code (0 for success, non-zero for failure).
    """
    global pipeline

    source_dir = Path(".")
    output_dir = Path(".")
    parallel = 4
    dpi = 96
    detector_batch_size = 64
    pipeline = "full"

    # Parse arguments
    args = sys.argv[1:] if argv is None else argv
    i = 0
    while i < len(args):
        if args[i] == "--source" and i + 1 < len(args):
            source_dir = Path(args[i + 1])
            i += 2
        elif args[i] == "--output" and i + 1 < len(args):
            output_dir = Path(args[i + 1])
            i += 2
        elif args[i] == "--parallel":
            parallel = int(args[i + 1])
            i += 2
        elif args[i] == "--dpi":
            dpi = int(args[i + 1])
            i += 2
        elif args[i] == "--detector-batch-size":
            detector_batch_size = int(args[i + 1])
            i += 2
        elif args[i] == "--pipeline":
            pipeline = args[i + 1]
            i += 2
        elif args[i] == "--help" or args[i] == "-h":
            print(__doc__)
            return 0
        elif args[i].startswith("--"):
            print(f"Unknown option: {args[i]}")
            return 1
        else:
            print(f"Unknown positional argument: {args[i]}")
            return 1

    # Ensure output directory exists
    output_dir.mkdir(parents=True, exist_ok=True)

    # Validate source directory
    if not source_dir.exists():
        print(f"Error: Source directory '{source_dir}' does not exist.")
        return 1

    # Run the pipeline
    results = run_pipeline(
        source_dir,
        output_dir,
        parallel,
        dpi,
        detector_batch_size,
        pipeline=pipeline,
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


def find_pdfs(source_dir: Path) -> list[Path]:
    """Return all PDFs under source_dir (recursive, case-insensitive, sorted)."""
    source_dir = Path(source_dir)
    return sorted(p for p in source_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


def md_path_for(output_dir: Path, source_dir: Path, pdf: Path) -> Path:
    """Return the Markdown path for a PDF: <output>/<rel_parent>/<stem>/<stem>.md."""
    rel = pdf.relative_to(source_dir)
    return Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.md"


def epub_path_for(pdf: Path, source_dir: Path, output_dir: Path, explicit_output: bool) -> Path:
    """Return the EPUB path for a PDF.

    Explicit output folder → EPUB next to the Markdown (in the output folder).
    Default → EPUB next to the source PDF.
    """
    if explicit_output:
        rel = pdf.relative_to(source_dir)
        return Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.epub"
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
) -> dict:
    """Run the per-PDF orchestration: skip check, OCR, metadata injection.

    Returns a dict with:
        status: "dry-run" | "skipped" | "converted" | "failed"
        rel_path, stem, md_file, epub_file, already_converted
    """
    pdf = Path(pdf)
    source_dir = Path(source_dir)
    output_dir = Path(output_dir)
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

    # OCR via marker_single
    ocr_result = run_marker_single(
        pdf, out_dir, parallel, dpi, detector_batch_size, cpu_cores, keep_alive=True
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
    from .hardware import detect_hardware, auto_parallel, auto_batch_size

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


def settings_json(settings_file: Path = None) -> dict:
    """Return the shared settings.yaml defaults as a dict.

    Reads the given settings file (default: <repo>/settings.yaml, gitignored)
    and returns the keys the CLI uses: parallel, dpi, detector_batch_size,
    output_dir. Missing or invalid values are omitted.
    """
    import yaml

    if settings_file is None:
        settings_file = Path(__file__).resolve().parent.parent / "settings.yaml"
    settings_file = Path(settings_file)
    raw = {}
    try:
        if settings_file.exists():
            raw = yaml.safe_load(settings_file.read_text(encoding="utf-8")) or {}
    except Exception:
        raw = {}

    def _int(v):
        try:
            return int(v)
        except Exception:
            return None

    return {
        "parallel": _int(raw.get("parallel")),
        "dpi": _int(raw.get("dpi")),
        "detector_batch_size": _int(raw.get("detector_batch_size")),
        "output_dir": str(raw.get("output_dir") or "").strip(),
    }


def cli_main(argv: List[str] = None) -> int:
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
        print(json.dumps(hardware_json()))
        return 0

    if args.settings:
        print(json.dumps(settings_json(args.settings_file)))
        return 0

    if args.list:
        if not args.source:
            print("Error: --source required for --list", file=sys.stderr)
            return 2
        source = args.source.resolve()
        output = args.output.resolve() if args.output else (source / "output")
        pdfs = find_pdfs(source)
        already = sum(1 for p in pdfs if md_path_for(output, source, p).exists())
        print(json.dumps({
            "pdfs": [str(p) for p in pdfs],
            "total": len(pdfs),
            "already_converted": already,
        }))
        return 0

    if args.pdf:
        if not args.source or not args.output:
            print("Error: --pdf requires --source and --output", file=sys.stderr)
            return 2
        source = args.source.resolve()
        output = args.output.resolve()
        pdf = args.pdf.resolve()
        cpu_cores = args.cpu_cores or detect_cpu_cores()
        parallel = args.parallel or auto_parallel(detect_vram_mb(), cpu_cores)
        detector_batch_size = args.detector_batch_size or auto_batch_size(detect_vram_mb(), cpu_cores)
        result = process_pdf(
            pdf, source, output,
            parallel, args.dpi, detector_batch_size, cpu_cores,
            args.explicit_output, args.dry_run, args.verbose,
        )
        print(json.dumps(result))
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(cli_main())
