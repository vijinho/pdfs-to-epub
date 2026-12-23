"""Shared library for pdfs-to-epub pipeline."""

def __getattr__(name):
    # Lazy imports so `python3 -m lib.pipeline` / `python3 -m lib.epub` do not
    # re-execute the module (which would trigger a RuntimeWarning)
    if name in ("run_pipeline", "run_pipeline_parallel"):
        from . import pipeline
        return getattr(pipeline, name)
    if name == "make_epub":
        from . import epub
        return epub.make_epub
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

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
from .metadata import extract_pdf_meta, inject_metadata
from .settings import SETTINGS_FILE, default_settings, validate_settings, load_settings, save_settings, cli_settings_json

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
    "SETTINGS_FILE",
    "default_settings",
    "validate_settings",
    "load_settings",
    "save_settings",
    "cli_settings_json",
]
