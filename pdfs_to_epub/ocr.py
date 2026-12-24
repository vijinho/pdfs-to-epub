"""OCR backend abstraction — pipeline talks to an OCRBackend, never to a vendor engine.

Adding a new engine means:
  1. Write a ``MarkerBackend``-style class in a ``<name>_backend.py`` module (or in
     ``ocr.py``) with the same interface.
  2. Register it in ``_BACKENDS`` (or via ``register_backend``).
  3. Add it to ``settings.py`` validation.

The pipeline, CLI, and GUI all resolve the backend name once (CLI flag > settings
file > default ``"marker"``) and pass the backend through — no marker-specific
imports remain outside the marker backend module.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

ProgressCb = Callable[[float], None]


class OCRBackend(Protocol):
    """Interface every OCR engine implementation must satisfy."""

    name: str

    def is_available(self) -> bool:
        """True when the engine can run (executable / env present)."""
        ...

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
        progress_cb: ProgressCb | None = None,
    ) -> Path | None:
        """Convert one PDF to Markdown. Returns the Markdown path, or None on failure."""
        ...


_BACKENDS: dict[str, OCRBackend] = {}


def register_backend(backend: OCRBackend) -> OCRBackend:
    """Register a backend instance. Idempotent; overwrites by name."""
    _BACKENDS[backend.name] = backend
    return backend


def available_backends() -> list[str]:
    """Names of all registered backends."""
    _ensure_default_backends()
    return sorted(_BACKENDS)


def get_backend(name: str | None = None) -> OCRBackend:
    """Return the registered backend, defaulting to "marker".

    Raises:
        ValueError: if the name is not registered — list available via
            ``available_backends()``.
    """
    _ensure_default_backends()
    key = name or "marker"
    try:
        return _BACKENDS[key]
    except KeyError:
        raise ValueError(
            f"unknown OCR backend: {key!r} (available: {', '.join(available_backends())})"
        ) from None


def resolve_backend_name(settings: dict | None = None, cli_flag: str | None = None) -> str:
    """Resolve the backend name: CLI flag > settings.yaml > "marker"."""
    if cli_flag:
        return cli_flag
    if settings:
        name = settings.get("ocr_backend")
        if name:
            return str(name)
    return "marker"


def _ensure_default_backends() -> None:
    """Register built-in backends on first use (lazy import keeps marker.py off the import path)."""
    if _BACKENDS:
        return
    from .marker import MarkerBackend

    register_backend(MarkerBackend())
