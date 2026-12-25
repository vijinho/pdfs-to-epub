"""Shared library for pdfs-to-epub pipeline."""

from .hardware import (
    auto_batch_size,
    auto_parallel,
    detect_cpu_cores,
    detect_hardware,
    detect_ram_mb,
    detect_vram_mb,
)
from .marker import (
    ensure_marker_single,
    marker_single_path,
    run_marker_single,
)
from .ocr import (
    available_backends,
    get_backend,
    resolve_backend_name,
)
from .settings import (
    SETTINGS_FILE,
    cli_settings_json,
    default_settings,
    load_settings,
    parse_settings,
    resolve_context,
    save_settings,
    validate_settings,
)

__all__ = [
    "SETTINGS_FILE",
    "auto_batch_size",
    "auto_parallel",
    "available_backends",
    "cli_settings_json",
    "default_settings",
    "detect_cpu_cores",
    "detect_hardware",
    "detect_ram_mb",
    "detect_vram_mb",
    "ensure_marker_single",
    "extract_pdf_meta",
    "get_backend",
    "inject_metadata",
    "load_settings",
    "make_epub",
    "marker_single_path",
    "parse_settings",
    "resolve_backend_name",
    "resolve_context",
    "run_marker_single",
    "run_pipeline",
    "save_settings",
    "validate_settings",
]

def __getattr__(name):
    # Lazy imports so `python3 -m pdfs_to_epub.pipeline` / `python3 -m pdfs_to_epub.epub` do not
    # re-execute the module (which would trigger a RuntimeWarning)
    """Lazily re-export pipeline/epub/metadata without importing them eagerly (import-time avoidance)."""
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

