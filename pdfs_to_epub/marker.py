"""Marker/Surya OCR backend.

Handles the marker_single command, environment variables, output parsing, and
the <output_dir>/<stem>/<stem>.md layout. This is the reference implementation
of the OCRBackend interface (see ocr.py); MarkerBackend is registered there as
"marker". Module-level functions are kept as thin aliases for backwards
compatibility (pipeline.py, __init__.py, tests import them directly).
"""

import logging
import math
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

from .conda import ensure_marker_env, find_env_bin
from .hardware import (
    auto_batch_size,
    auto_parallel,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
)

logger = logging.getLogger(__name__)


def marker_single_path() -> str | None:
    """Return the absolute path to marker_single executable.

    Tries:
      1. `which marker_single`
      2. Conda environment paths (miniconda, mambaforge, etc.)
      3. Fallback to marker-pdf wrapper.

    Returns:
        Absolute path to marker_single, or None if not found.
    """
    # Try PATH first
    marker_path = shutil.which("marker_single")
    if marker_path:
        return marker_path

    # Try the shared conda env lookup (miniconda/anaconda3/mambaforge/.conda + conda info --base)
    env_bin = find_env_bin()
    if env_bin is not None:
        candidate = env_bin / "marker_single"
        if candidate.exists():
            logger.info("Found marker_single at: %s", candidate)
            return str(candidate)

    logger.info("marker_single not found in PATH or conda env")
    return None


def ensure_marker_single() -> bool:
    """Ensure marker_single is available in PATH.

    Returns:
        True if marker_single is found and available.
    """
    return ensure_marker_env()


def _parse_page_progress(line: str):
    """Parse a marker_single log line into a 0..1 progress fraction, or None.

    marker_single (Surya) logs page tokens like "3/12". Any line matching
    "<n>/<m>" with n<=m counts; the value is clamped to [0, 1].
    """
    import re
    m = re.search(r"(\d+)\s*/\s*(\d+)", line)
    if not m:
        return None
    try:
        n, total = int(m.group(1)), int(m.group(2))
    except ValueError:
        return None
    if total <= 0:
        return None
    return min(1.0, n / total)


def run_marker_single(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int | None = None,
    keep_alive: bool = True,
    progress_cb=None,
) -> Path | None:
    """Run marker_single on a single PDF file.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory where OCR outputs will be written.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: DPI for OCR, layout detection, and image detection.
        detector_batch_size: Number of pages per detection batch.
        cpu_cores: Number of CPU cores for CPU fallback.
        keep_alive: Whether to keep the inference engine alive after OCR.
        progress_cb: Optional callable(fraction) — called with a 0..1 progress
            estimate each time a "i/n" page token is parsed (monotonic).

    Returns:
        Path to the generated Markdown file, or None if OCR failed.
    """
    # Prepare environment variables for Surya/marker_single
    env = os.environ.copy()
    if parallel > 0:
        env["SURYA_INFERENCE_PARALLEL"] = str(parallel)
    env["DETECTOR_BATCH_SIZE"] = str(detector_batch_size)
    env["SURYA_OCR_DPI"] = str(dpi)
    env["SURYA_DETECTOR_DPI"] = str(dpi)
    env["SURYA_LAYOUT_DPI"] = str(dpi)

    if cpu_cores is not None:
        env["OMP_NUM_THREADS"] = str(cpu_cores)
        env["MKL_NUM_THREADS"] = str(cpu_cores)
        env["OPENBLAS_NUM_THREADS"] = str(cpu_cores)

    env["SURYA_INFERENCE_KEEP_ALIVE"] = "true" if keep_alive else "false"

    # Run marker_single (PATH first, then conda env fallback)
    marker_path = marker_single_path()
    if marker_path is None:
        logger.error("marker_single not found. Please install via conda.")
        return None

    # Prepare output directory structure
    mdc_dir = output_dir / pdf_path.stem
    mdc_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        marker_path,
        str(pdf_path),
        "--strip_existing_ocr",
        "--output_dir",
        str(output_dir),
    ]

    logger.info("Running marker_single: %s", " ".join(cmd))

    proc = None
    try:
        import threading

        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )

        output_lines = []
        last_fraction = [0.0]

        def _reader_thread():
            """Drain stdout line-by-line, emit monotonic page-progress fractions."""
            try:
                for line in proc.stdout:
                    output_lines.append(line)
                    if progress_cb is not None:
                        frac = _parse_page_progress(line)
                        if frac is not None and frac > last_fraction[0]:
                            last_fraction[0] = frac
                            try:
                                progress_cb(frac)
                            except Exception:
                                logger.debug('ignored exception', exc_info=True)
                                pass
            finally:
                pass

        t = threading.Thread(target=_reader_thread, daemon=True)
        t.start()
        try:
            proc.wait(timeout=3600)
        except subprocess.TimeoutExpired:
            # Kill the whole process group (Surya engine children survive a
            # bare proc.kill()), drain stdout, then wait for real.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                if proc.stdout:
                    while True:
                        line = proc.stdout.readline()
                        if not line:
                            break
                        output_lines.append(line)
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
            t.join(timeout=5)
            logger.warning("marker_single timed out after 1 hour for %s", pdf_path.name)
            return None
        t.join(timeout=5)

        output = "".join(output_lines)
        if proc.returncode != 0:
            logger.warning("marker_single exit code %d: %s", proc.returncode, output.strip())
            return None

        logger.info("marker_single succeeded for %s", pdf_path.name)
    except FileNotFoundError:
        logger.error("Error: marker_single executable not found")
        return None
    except Exception as e:
        logger.error("marker_single error: %s", e)
        return None

    # Look for the generated Markdown file
    # marker_single outputs: <output_dir>/<base>/<base>.md
    md_file = mdc_dir / f"{pdf_path.stem}.md"
    if md_file.exists():
        logger.info("OCR output: %s", md_file.relative_to(output_dir))
        return md_file
    else:
        logger.error("Marker output not found: %s", md_file)
        return None



class MarkerBackend:
    """OCRBackend implementation wrapping marker_single (Surya OCR)."""

    name = "marker"

    def is_available(self) -> bool:
        """True when marker_single is resolvable in the conda env."""
        return ensure_marker_single()

    def run(
        self,
        pdf_path: Path,
        output_dir: Path,
        *,
        parallel: int,
        dpi: int,
        detector_batch_size: int,
        cpu_cores: int | None = None,
        keep_alive: bool = True,
        progress_cb=None,
    ) -> Path | None:
        """Run marker_single via the backend wrapper."""
        return run_marker_single(
            pdf_path,
            output_dir,
            parallel,
            dpi,
            detector_batch_size,
            cpu_cores,
            keep_alive,
            progress_cb,
        )


def process_batch(
    pdf_files: list[Path],
    output_dir: Path,
    parallel: int,
    dpi: int,
    detector_batch_size: int,
    cpu_cores: int | None = None,
) -> list[tuple[Path, Path | None]]:
    """Process a batch of PDFs with marker_single.

    Processes PDFs sequentially (OCR is GPU-bound; parallelism is handled
    inside marker_single).

    Args:
        pdf_files: List of PDF file paths to process.
        output_dir: Base output directory.
        parallel: Number of parallel workers.
        dpi: DPI for OCR.
        detector_batch_size: Pages per detection batch.
        cpu_cores: Override for CPU core count.

    Returns:
        List of (pdf_path, md_output_path) tuples.
    """
    results = []
    core_count = cpu_cores or detect_cpu_cores()

    # Determine number of workers
    workers = min(parallel, core_count)
    if workers < 1:
        workers = 1

    # Split files across workers (ceil: never drop the tail)
    per_worker = max(1, math.ceil(len(pdf_files) / workers))
    chunks = [
        pdf_files[i * per_worker : (i + 1) * per_worker]
        for i in range(workers)
    ]
    chunks = [c for c in chunks if c]

    # Process each chunk in a separate process
    for chunk in chunks:
        for pdf in chunk:
            base = pdf.stem
            mdc_dir = output_dir / base
            mdc_dir.mkdir(parents=True, exist_ok=True)

            result = run_marker_single(pdf, mdc_dir, parallel, dpi, detector_batch_size, cpu_cores)
            if result is not None:
                results.append((pdf, result))
            else:
                logger.error("Failed to process: %s", pdf.name)

    return results


if __name__ == "__main__":
    import argparse

    # CLI entry point: run OCR on a single PDF
    parser = argparse.ArgumentParser(description="Run OCR with marker_single")
    parser.add_argument("pdf_path", type=Path, help="Path to the input PDF")
    parser.add_argument(
        "--output_dir", type=Path, required=True, help="Output directory"
    )
    parser.add_argument("--parallel", type=int, default=0, help="Inference workers (0 = auto)")
    parser.add_argument("--dpi", type=int, default=96, help="OCR DPI")
    parser.add_argument(
        "--detector-batch-size", type=int, default=0, help="Detector batch size (0 = auto)"
    )
    parser.add_argument("--cpu-cores", type=int, default=None, help="CPU cores (auto if omitted)")
    parser.add_argument("--keep-alive", action="store_true", default=True)

    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cpu_cores = args.cpu_cores or detect_cpu_cores()
    parallel = args.parallel or auto_parallel(detect_vram_mb(), cpu_cores, detect_ram_mb())
    detector_batch_size = args.detector_batch_size or auto_batch_size(detect_vram_mb(), cpu_cores, detect_ram_mb())

    md_file = run_marker_single(
        args.pdf_path.resolve(),
        output_dir,
        parallel,
        args.dpi,
        detector_batch_size,
        cpu_cores,
    )

    if md_file:
        print(f"Success: {md_file.relative_to(output_dir)}")
    else:
        print(f"Failed: {args.pdf_path.name}")
        sys.exit(1)
