"""Shared library for pdfs-to-epub pipeline."""

from .pipeline import run_pipeline, run_pipeline_parallel
from .hardware import (
    detect_hardware,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
    auto_parallel,
    auto_batch_size,
)
from .marker import (
    marker_single_path,
    ensure_marker_single,
    run_marker_single,
)
from .epub import make_epub
from .metadata import extract_pdf_meta, inject_metadata

__all__ = [
    "run_pipeline",
    "run_pipeline_parallel",
    "detect_hardware",
    "detect_vram_mb",
    "detect_cpu_cores",
    "detect_ram_mb",
    "auto_parallel",
    "auto_batch_size",
    "marker_single_path",
    "ensure_marker_single",
    "run_marker_single",
    "make_epub",
    "extract_pdf_meta",
    "inject_metadata",
]
