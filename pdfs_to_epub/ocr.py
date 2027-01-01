"""OCR backend abstraction — pipeline talks to an OCRBackend, never to a vendor engine.

Purpose:
    Single seam between the pdfs-to-epub pipeline, CLI, and GUI on one side, and
    concrete OCR engines (Surya by default) on the
    other. Callers resolve a backend name once and pass it through; no surya-specific
    imports live outside the backend modules.

Inputs:
    ``register_backend`` instances (SuryaBackend), a backend name
    (settings file > default "surya"), and a ``run`` call with
    a PDF path plus output dir / parallel / dpi / cpu_cores / keep_alive /
    progress_cb / page_range.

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
  3. Nothing else — ``settings.py`` validates backend names against
     ``available_backends()``, so a registered backend is accepted automatically.

The pipeline, CLI, and GUI all resolve the backend name once (settings file > default ``"surya"``) and pass the backend through — no surya-specific
imports remain outside the surya backend module.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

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
        lang: str | None = None,
        page_range: list[int] | None = None,
        force_ocr: bool = False,
        consensus: bool = False,
        layout: bool = False,
        deadline: float | None = None,
    ) -> Path | None:
        """Convert one PDF to Markdown. Returns the Markdown path, or None on failure.

        force_ocr skips the born-digital text-layer fast path and OCRs every
        page (backends without a fast path simply ignore it).

        consensus opts into the cross-engine consensus gate (roadmap 37): the
        backend re-transcribes its least-trusted pages with a second engine
        and flags disagreements for review (backends without the gate ignore it).

        layout opts into the layout-aware structure pass (roadmap 35): OCR'd
        pages are rendered from the backend's own block structure instead of
        flat text (backends without the pass ignore it).

        deadline is an absolute wall-time timestamp (roadmap 89): the backend
        bounds its in-flight attempt by it — raising ``WallTimeAbandoned`` when
        the cap binds instead of a plain failure (backends without the cap
        simply ignore it).
        """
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


def resolve_backend_name(settings: dict[str, Any] | None = None) -> str:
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


def backend_unavailable_warning(backend_name: str, is_available: bool | None = None,
                                backend: Any = None) -> str | None:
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

    Surya derives from VRAM/CPU. Uses lazy hardware imports to keep this
    module lightweight.
    """
    from .hardware import parallel_default
    return parallel_default()
