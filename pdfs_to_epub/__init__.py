"""Shared library for pdfs-to-epub pipeline."""

def __getattr__(name):
    # Lazy imports so `python3 -m pdfs_to_epub.pipeline` / `python3 -m pdfs_to_epub.epub` do not
    # re-execute the module (which would trigger a RuntimeWarning)
    if name == "run_pipeline":
        from . import pipeline
        return getattr(pipeline, name)
    if name == "make_epub":
        from . import epub
        return epub.make_epub
    if name in ("extract_pdf_meta", "inject_metadata"):
        from . import metadata
        return getattr(metadata, name)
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
from .settings import SETTINGS_FILE, default_settings, validate_settings, load_settings, save_settings, cli_settings_json

__all__ = [
    "run_pipeline",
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
