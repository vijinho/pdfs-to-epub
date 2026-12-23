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


if __name__ == "__main__":
    sys.exit(main())
