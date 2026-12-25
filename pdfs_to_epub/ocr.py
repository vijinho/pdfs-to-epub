"""OCR backend abstraction — pipeline talks to an OCRBackend, never to a vendor engine.

Adding a new engine means:
  1. Write a ``SuryaBackend``-style class in a ``<name>_backend.py`` module (or in
     ``ocr.py``) with the same interface.
  2. Register it in ``_BACKENDS`` (or via ``register_backend``).
  3. Add it to ``settings.py`` validation.

The pipeline, CLI, and GUI all resolve the backend name once (settings file > default ``"surya"``) and pass the backend through — no surya-specific
imports remain outside the surya backend module.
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
        cpu_cores: int | None = None,
        keep_alive: bool = True,
        progress_cb: ProgressCb | None = None,
    ) -> Path | None:
        """Convert one PDF to Markdown. Returns the Markdown path, or None on failure."""
        ...


_BACKENDS: dict[str, OCRBackend] = {}

# Legacy backend names kept as aliases after the Marker → Surya rename.
_ALIASES: dict[str, str] = {"marker": "surya"}


def register_backend(backend: OCRBackend) -> OCRBackend:
    """Register a backend instance. Idempotent; overwrites by name."""
    _BACKENDS[backend.name] = backend
    return backend


def available_backends() -> list[str]:
    """Names of all registered backends."""
    _ensure_default_backends()
    return sorted(_BACKENDS)


def get_backend(name: str | None = None) -> OCRBackend:
    """Return the registered backend, defaulting to "surya".

    Raises:
        ValueError: if the name is not registered — list available via
            ``available_backends()``.
    """
    _ensure_default_backends()
    key = name or "surya"
    # Legacy alias: pre-rename backend name "marker" -> "surya"
    key = _ALIASES.get(key, key)
    try:
        return _BACKENDS[key]
    except KeyError:
        raise ValueError(
            f"unknown OCR backend: {key!r} (available: {', '.join(available_backends())})"
        ) from None


def resolve_backend_name(settings: dict | None = None) -> str:
    """Resolve the backend name: settings.yaml > "surya"."""
    if settings:
        name = settings.get("ocr_backend")
        if name:
            return _ALIASES.get(str(name), str(name))
    return "surya"


def _ensure_default_backends() -> None:
    """Register built-in backends on first use (lazy import keeps surya_worker.py off the import path)."""
    if _BACKENDS:
        return
    from .surya_worker import SuryaBackend

    register_backend(SuryaBackend())
