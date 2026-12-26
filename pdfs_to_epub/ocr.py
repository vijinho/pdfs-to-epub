"""OCR backend abstraction — pipeline talks to an OCRBackend, never to a vendor engine.

Purpose:
    Single seam between the pdfs-to-epub pipeline, CLI, and GUI on one side, and
    concrete OCR engines (Surya by default, EasyOCR as an optional fallback) on the
    other. Callers resolve a backend name once and pass it through; no surya-specific
    imports live outside the backend modules.

Inputs:
    ``register_backend`` instances (SuryaBackend / EasyOcrBackend), a backend name
    (settings file > default "surya", with legacy aliases), and a ``run`` call with
    a PDF path plus output dir / parallel / dpi / cpu_cores / keep_alive / progress_cb.

Outputs:
    ``run()`` returns the Markdown path on success, or ``None`` on failure.
    ``available_backends`` / ``get_backend`` / ``resolve_backend_name`` return
    names and backend objects; ``register_backend`` returns the same instance.

Pipeline position:
    OCR is the stage that turns the source PDF into Markdown for the downstream
    structure/review pipeline. This module selects and exposes the backend; nothing
    here parses, cleans, or converts content.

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
        page_range: list[int] | None = None,
    ) -> Path | None:
        """Convert one PDF to Markdown. Returns the Markdown path, or None on failure."""
        ...


_BACKENDS: dict[str, OCRBackend] = {}

def register_backend(backend: OCRBackend) -> OCRBackend:
    """Register a backend instance. Idempotent; overwrites by name."""
    _BACKENDS[backend.name] = backend  # keyed by backend.name so lookups match by canonical name
    return backend


def available_backends() -> list[str]:
    """Names of all registered backends."""
    _ensure_default_backends()  # populate registry before listing, even on first call
    return sorted(_BACKENDS)


def get_backend(name: str | None = None) -> OCRBackend:
    """Return the registered backend, defaulting to "surya".

    Raises:
        ValueError: if the name is not registered — list available via
            ``available_backends()``.
    """
    _ensure_default_backends()  # lazy-register defaults so get_backend works before any explicit registration
    key = name or "surya"  # fall back to the default backend when no name is given
    try:
        return _BACKENDS[key]
    except KeyError:
        # Surface a helpful error listing valid names rather than a bare KeyError
        raise ValueError(
            f"unknown OCR backend: {key!r} (available: {', '.join(available_backends())})"
        ) from None


def resolve_backend_name(settings: dict | None = None) -> str:
    """Resolve the backend name: settings.yml > "surya"."""
    if settings:
        name = settings.get("ocr_backend")
        if name:
            return str(name)
    return "surya"


def _ensure_default_backends() -> None:
    """Register built-in backends on first use (lazy import keeps surya_worker.py off the import path)."""
    if _BACKENDS:
        return  # already initialized — no re-import or re-registration
    from .surya_worker import SuryaBackend

    register_backend(SuryaBackend())
    try:
        from .easyocr_worker import EasyOcrBackend

        register_backend(EasyOcrBackend())
    except Exception:
        # EasyOCR is optional: a missing/unimportable worker must not break the Surya-only path
        pass
    try:
        from .unlimited_ocr_worker import UnlimitedOcrBackend

        register_backend(UnlimitedOcrBackend())
    except Exception:
        # Unlimited OCR is optional: missing/unimportable worker must not break the Surya path
        pass


def backend_unavailable_warning(backend_name: str, is_available: bool | None = None, backend=None) -> str | None:
    """Warning text for a non-surya backend that is unavailable (None = no warning).

    The surya backend is handled by the caller (conda env bootstrap); every
    other backend gets a one-line warning here so the CLI and GUI never drift.
    """
    if backend_name == "surya":
        return None
    ok = is_available if is_available is not None else (backend.is_available() if backend is not None else False)
    if ok:
        return None
    return f"WARNING: OCR backend '{backend_name}' is not available — OCR will likely fail."


def auto_parallel_for(backend_name: str) -> int:
    """Auto-detect inference workers for a backend (0-ish input = auto).

    EasyOCR is effectively serial (returns 1); surya derives from VRAM/CPU.
    Uses lazy hardware imports to keep this module lightweight.
    """
    if backend_name in ("easyocr", "unlimited_ocr"):
        return 1
    from .hardware import auto_parallel, detect_cpu_cores, detect_ram_mb, detect_vram_mb
    return auto_parallel(detect_vram_mb(), detect_cpu_cores(), detect_ram_mb())
