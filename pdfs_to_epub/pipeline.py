"""Shared pipeline logic for pdfs-to-epub.

Purpose: single entry point used by both the CLI and the GUI so that OCR,
metadata injection and EPUB generation behave identically in both front ends.

Inputs : a directory of PDFs (source_dir) plus an output directory.
Outputs: per-PDF Markdown under the output tree (preserving the source layout),
plus EPUB files (next to the source PDF by default, or in the output folder
when the output folder was given explicitly).

Pipeline position (stage chain):
  1. OCR with surya_ocr (Surya 2.5, llama.cpp + ROCm)  -> Markdown
  2. Metadata injection (PDF metadata -> YAML front matter)
  3. EPUB generation (Markdown -> EPUB3 via Pandoc)

The CLI entry point is `cli_main` (orchestrated detect/settings/list/single-PDF
JSON modes — `python3 -m pdfs_to_epub.pipeline` runs it; the dead full-conversion
`main` entry was removed in the cohesion pass, step 24 — full conversion runs
through the `pdfs-to-epub` console script). Stage chain: OcrStage, MetadataStage,
EpubStage; OCR_ONLY_CHAIN composes only the OCR stage.

Usage:
    python3 -m pdfs_to_epub.pipeline --detect
    python3 -m pdfs_to_epub.pipeline --list --source /path/to/pdfs
    python3 -m pdfs_to_epub.pipeline --pdf /path/to/book.pdf --source DIR --output DIR
"""

import logging
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from .constants import COVER_DPI
from .cover import cover_image
from .epub import make_epub

# Local imports
from .hardware import (
    auto_parallel,
    default_dpi,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
    parallel_default,
)
from .json_utils import emit_json
from .metadata import inject_metadata_for
from .ocr import OCRBackend, ProgressCb, get_backend, resolve_backend_name
from .paths import (
    # Redundant-alias re-exports (import X as X) make the re-export explicit
    # under no_implicit_reexport (roadmap 117 strictness) — tests/bench import
    # these through pipeline, and the GUI likewise.
    _check_inside as _check_inside,  # tests bind pipeline._check_inside
)
from .paths import common_ancestor as common_ancestor  # GUI imports pipeline.common_ancestor
from .paths import epub_path_for as epub_path_for
from .paths import find_pdfs as find_pdfs
from .paths import (
    md_exists_nonempty as md_exists_nonempty,  # cli imports pipeline.md_exists_nonempty
)
from .paths import md_intact  # roadmap 123: the pre-scan skip must not accept a truncated md
from .paths import md_path_for as md_path_for
from .paths import order_pdfs as order_pdfs  # cli imports pipeline.order_pdfs
from .server_health import ServerUnhealthy  # inference-server health guard (roadmap 98)
from .validation import add_ocr_args, check_cpu_cores, check_dpi, check_parallel
from .walltime_policy import DEFAULT_MAX_HOURS, WallTimeAbandoned, make_deadline  # roadmap 89

# Module-level logger; all pipeline messages go through it.
logger = logging.getLogger(__name__)



def _backend(backend: object | None = None) -> OCRBackend:
    """Resolve a backend name/instance to an OCRBackend instance."""
    # No backend given: resolve the configured default name and instantiate it.
    if backend is None:
        return get_backend(resolve_backend_name())
    # String: treat as a backend name and instantiate.
    if isinstance(backend, str):
        return get_backend(backend)
    # Already an instance: pass through unchanged. The cast narrows the
    # caller-supplied object to the protocol — OCRBackend is structural, so
    # every registered backend satisfies it (the callers pass get_backend()
    # results or names; nothing else reaches this branch in practice).
    return cast(OCRBackend, backend)


def run_pipeline(
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int | None = None,
    pipeline: str = "full",
    explicit_output: bool = False,
    preserve_folders: bool = True,
    force_ocr: bool = False,
    max_hours: float = DEFAULT_MAX_HOURS,
) -> dict[str, Any]:
    """
    Run the PDF to EPUB conversion pipeline.

    Args:
        source_dir: Directory containing the source PDFs.
        output_dir: Directory for intermediate Markdown files.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        pipeline: "full" (OCR + metadata + EPUB) or "ocr-only" (OCR only).
        force_ocr: Skip the born-digital text-layer fast path (item 18).
        max_hours: Per-book wall-time cap in hours (roadmap 89); 0 disables.
            Each book is measured from its own start — an abandoned book is
            counted in "abandoned", never in "failed" (no retry event).

    Returns:
        Dictionary with conversion statistics:
            {
                "total": <int>,
                "converted": <int>,
                "skipped": <int>,
                "failed": <int>,
                "abandoned": <int>,  # wall-time cap abandonments (roadmap 89)
                "deferred": <int>,   # server-health deferrals (roadmap 98) —
                                    #   never a failure, no retry event
                "durations": {<rel_path>: <seconds>},  # per-PDF wall time (item 20)
                "failures": [{"pdf": <rel_path>, "error": <str>}],
            }
    """
    # Auto-detect parallelism from VRAM if not provided (parallel == 0/unset).
    if not parallel:
        parallel = parallel_default()

    # Auto-detect CPU cores if not provided.
    if cpu_cores is None:
        cpu_cores = detect_cpu_cores()

    # Get the PDF files (recursive, case-insensitive, symlinks skipped)
    pdf_files = find_pdfs(source_dir)

    if not pdf_files:
        logger.warning("No PDFs found in %s", source_dir)
        return {"total": 0, "converted": 0, "skipped": 0, "failed": 0,
                "abandoned": 0, "deferred": 0, "durations": {}, "failures": []}

    logger.info("Found %d PDFs in %s", len(pdf_files), source_dir)

    # Pre-scan: count already-converted PDFs. B31: non-empty Markdown is the
    # rule everywhere (md_exists_nonempty — same owner as resolve_resume and
    # the CLI count), so a zero-byte md (crash mid-write) is re-OCRed here too.
    skipped = 0
    for pdf in pdf_files:
        if md_exists_nonempty(md_path_for(output_dir, source_dir, pdf, preserve_folders)):
            skipped += 1

    # Short-circuit: everything is already converted, nothing to do.
    if skipped == len(pdf_files):
        logger.info("All PDFs already converted. Skipping.")
        return {"total": len(pdf_files), "converted": 0, "skipped": len(pdf_files),
                "failed": 0, "abandoned": 0, "deferred": 0, "durations": {}, "failures": []}

    # B31: non-empty rule (md_exists_nonempty) — matches the pre-scan above.
    unconverted = [p for p in pdf_files if not md_exists_nonempty(md_path_for(output_dir, source_dir, p, preserve_folders))]
    logger.info("Processing %d/%d PDFs", len(unconverted), len(pdf_files))

    # Process remaining PDFs sequentially (OCR is GPU-bound; parallelism is
    # handled inside surya_ocr).
    converted = 0
    failed = 0
    abandoned = 0  # wall-time cap abandonments (roadmap 89) — never a failure
    deferred = 0   # server-health deferrals (roadmap 98) — never a failure
    # Per-PDF wall time and failure details (item 20) — keyed by relative path
    # so benchmark rows can report which file was slow without re-probing.
    durations: dict[str, float] = {}
    failures: list[dict[str, str]] = []

    for pdf in unconverted:
        rel_path = str(pdf.relative_to(source_dir))
        t0 = time.time()
        try:
            if pipeline == "ocr-only":
                result = run_single_pdf(pdf, output_dir, parallel, dpi, cpu_cores, explicit_output=explicit_output,
                                        preserve_folders=preserve_folders, force_ocr=force_ocr,
                                        max_hours=max_hours)
            else:
                result = run_full_pipeline(pdf, output_dir, parallel, dpi, cpu_cores, pipeline, explicit_output=explicit_output,
                                           preserve_folders=preserve_folders, force_ocr=force_ocr,
                                           max_hours=max_hours)
        except WallTimeAbandoned:
            # The wall-time cap bound (roadmap 89) — run_single_pdf propagates
            # the exception (run_full_pipeline converts it to an abandoned
            # dict). Count the abandonment and move on: no retry event, never
            # a failure (the manager-kill semantics, roadmap 88).
            durations[rel_path] = round(time.time() - t0, 2)
            abandoned += 1
            continue
        except ServerUnhealthy:
            # The inference server is unhealthy (roadmap 98) — run_single_pdf
            # propagates the exception (run_full_pipeline converts it to a
            # deferred dict). Count the deferral and move on: no retry event,
            # never a failure (the book resumes for free).
            durations[rel_path] = round(time.time() - t0, 2)
            deferred += 1
            continue
        durations[rel_path] = round(time.time() - t0, 2)

        # A None result means OCR failed outright; a dict with success=False is a handled failure.
        # An abandoned result (roadmap 89) or a deferred result (roadmap 98) is
        # neither — the cap bound / the server verdict, no retry event.
        if result is None:
            failed += 1
            failures.append({"pdf": rel_path, "error": "OCR failed"})
        elif result["success"]:
            converted += 1
        elif result.get("abandoned"):
            abandoned += 1
        elif result.get("deferred"):
            deferred += 1
        else:
            failed += 1
            failures.append({"pdf": rel_path, "error": str(result.get("error") or "failed")})

    return {
        "total": len(pdf_files),
        "converted": converted,
        "skipped": skipped,
        "failed": failed,
        "abandoned": abandoned,
        "deferred": deferred,
        "durations": durations,
        "failures": failures,
    }


# ── Pipeline stage chain (D8) ──────────────────────────────────────────
# A pipeline is a composable list of stages; "ocr-only" composes [OcrStage]
# (the GUI's path) and "full" composes [OcrStage, MetadataStage, EpubStage].
# The pipeline flag selects the chain instead of branching inline.

@dataclass
class StageContext:
    """Mutable carry object threaded through the stage chain.

    md_file/epub_file are required: _make_ctx always sets them, and the stages
    use them unconditionally.
    """

    pdf_path: Path          # input PDF
    output_dir: Path        # intermediate Markdown/EPUB output root
    parallel: int           # number of inference workers (GPU cores)
    dpi: int                # OCR resolution
    cpu_cores: int          # CPU cores for CPU fallback
    md_file: Path           # Markdown output path (set by _make_ctx)
    epub_file: Path         # EPUB output path (set by _make_ctx)
    backend: object = None  # OCR backend name/instance; None = resolve configured default
    progress_cb: ProgressCb | None = None  # optional page-progress callback
    page_range: list[int] | None = None  # optional 1-indexed page restriction
    force_ocr: bool = False # skip the born-digital text-layer fast path (item 18)
    consensus: bool = False # opt-in cross-engine consensus gate (roadmap 37)
    layout: bool = False    # opt-in layout-aware structure pass (roadmap 35)
    deadline: float | None = None  # absolute wall-time cap for the OCR attempt (roadmap 89)
    ocr_result: Path | None = None   # set by OcrStage (the .md path)
    metadata: dict[str, Any] | None = None  # set by MetadataStage
    metadata_error: str | None = None  # set if front-matter injection failed
    epub_error: str | None = None    # set if EPUB generation failed
    lang: str = "en"        # front-matter language tag


class _OcrFailed(Exception):
    """Internal control flow: the OCR backend returned None.

    Raised by OcrStage instead of returning a falsy value so the chain can
    abort cleanly; caught in run_single_pdf / run_full_pipeline.
    """


class OcrStage:
    """OCR → Markdown (backend dispatch, unchanged)."""

    def __call__(self, ctx: StageContext) -> None:
        """OcrStage: run OCR via the backend; raise _OcrFailed when the backend returns None."""
        base = ctx.pdf_path.stem
        logger.info(
            "OCR: %s (DPI=%d, workers=%d, CPU cores=%d)",
            ctx.pdf_path.name, ctx.dpi, ctx.parallel, ctx.cpu_cores,
        )
        # OCR runs into the parent of the per-PDF .md dir; keep_alive leaves the
        # produced Markdown in place so later stages can read it.
        result = _backend(ctx.backend).run(
            ctx.pdf_path,
            ctx.md_file.parent.parent,
            parallel=ctx.parallel,
            dpi=ctx.dpi,
            cpu_cores=ctx.cpu_cores,
            keep_alive=True,
            progress_cb=ctx.progress_cb,
            page_range=ctx.page_range,
            force_ocr=ctx.force_ocr,
            consensus=ctx.consensus,
            layout=ctx.layout,
            deadline=ctx.deadline,
        )
        # Backend returning None means OCR failed; abort the chain via _OcrFailed.
        if result is None:
            logger.error("OCR failed for %s", ctx.pdf_path.name)
            raise _OcrFailed(ctx.pdf_path.name)

        logger.info("OCR complete: %s", base + ".md")
        ctx.ocr_result = result


class MetadataStage:
    """Step 2 — YAML front-matter injection from PDF metadata."""

    def __call__(self, ctx: StageContext) -> None:
        """MetadataStage: extract PDF metadata and inject it into the markdown front matter.

        Routes through inject_metadata_for — the shared pipeline path (the GUI
        already uses it) that merges a Calibre library's curated metadata.opf
        over the PDF's embedded dict. Calling inject_metadata directly (the
        former B42 wiring) only sees the Markdown — whose parent is the output
        folder on explicit-output runs — so the OPF beside the source PDF was
        never read and front matter fell back to the PDF's own dict.

        Best-effort: a failed extract/inject is recorded (ctx.metadata_error)
        and the conversion continues with empty metadata.
        """
        logger.info("Step 2: Extracting metadata...")
        try:
            metadata = inject_metadata_for(ctx.pdf_path, ctx.md_file, lang=ctx.lang)
        except Exception as e:
            # Best-effort: record the failure but keep going (conversion continues).
            logger.warning("metadata injection failed for %s: %s", ctx.pdf_path.stem, e)
            ctx.metadata_error = str(e)
            metadata = {}
        logger.info("Metadata injected: title=%s", metadata.get("title", "N/A"))
        ctx.metadata = metadata


class EpubStage:
    """Step 3 — EPUB generation (failures logged, conversion continues)."""

    def __call__(self, ctx: StageContext) -> None:
        """EpubStage: generate the EPUB; failures are logged and swallowed (conversion continues)."""
        logger.info("Step 3: Generating EPUB...")
        try:
            # B3: render first page as the EPUB cover (no CLI flag; first page only)
            cover = cover_image(ctx.pdf_path, ctx.md_file.parent, dpi=COVER_DPI)
            make_epub(ctx.md_file, ctx.epub_file, use_resource_path=True, cover=cover)
            logger.info("EPUB generated: %s", ctx.epub_file.name)
        except Exception as e:
            # Failures are logged and swallowed (conversion continues) but recorded.
            ctx.epub_error = str(e)
            logger.warning("EPUB generation failed for %s: %s", ctx.pdf_path.stem, e)


#: Stage lists by pipeline mode (mirrors the backend Strategy pattern).
OCR_ONLY_CHAIN = (OcrStage,)
FULL_CHAIN = (OcrStage, MetadataStage, EpubStage)


def _make_ctx(pdf_path: Path, output_dir: Path, parallel: int, dpi: int, cpu_cores: int,
              backend: object | None = None, progress_cb: ProgressCb | None = None,
              source_dir: Path | None = None,
              explicit_output: bool | None = None, lang: str = "en",
              page_range: list[int] | None = None,
              preserve_folders: bool = True,
              force_ocr: bool = False,
              consensus: bool = False,
              layout: bool = False,
              deadline: float | None = None) -> StageContext:
    """Build a StageContext from the caller's args (shared by run_single_pdf / run_full_pipeline)."""
    # Default source dir to the PDF's own directory (single-file invocations).
    source_dir = Path(source_dir) if source_dir is not None else Path(pdf_path).parent
    if explicit_output is None:
        explicit_output = False  # default to non-explicit layout
    return StageContext(
        pdf_path=pdf_path,
        output_dir=output_dir,
        parallel=parallel,
        dpi=dpi,
        cpu_cores=cpu_cores,
        backend=backend,
        progress_cb=progress_cb,
        md_file=md_path_for(output_dir, source_dir, pdf_path, preserve_folders),
        epub_file=epub_path_for(pdf_path, source_dir, output_dir, explicit_output, preserve_folders),
        lang=lang,
        page_range=page_range,
        force_ocr=force_ocr,
        consensus=consensus,
        layout=layout,
        deadline=deadline,
    )


def _run_stages(ctx: StageContext, chain: tuple[type, ...]) -> StageContext:
    """Run a chain of stages in declared order."""
    for stage_cls in chain:
        # Instantiate-then-call each stage in declared order.
        stage_cls()(ctx)
    return ctx


def run_single_pdf(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    progress_cb: ProgressCb | None = None,
    backend: object | None = None,
    lang: str = "en",
    explicit_output: bool = False,
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
    max_hours: float = DEFAULT_MAX_HOURS,
) -> dict[str, Any] | None:
    """Run OCR on a single PDF via the OCR-only chain.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for OCR output.
        parallel: Number of parallel inference workers (GPU cores).
        dpi: OCR/resolution DPI.
        cpu_cores: Number of CPU cores for CPU fallback.
        progress_cb: Optional callable(fraction) — page-progress estimate.
        force_ocr: Skip the born-digital text-layer fast path (item 18).
        max_hours: Per-book wall-time cap in hours (roadmap 89); 0 disables.
            The default (``DEFAULT_MAX_HOURS``) applies the always-on cap — the
            GUI worker relies on this default.

    Returns:
        Dictionary with result or None if failed. Raises ``WallTimeAbandoned``
        when the per-book wall-time cap binds (roadmap 89 — an abandonment, not
        a failure; the caller records it and moves to the next book) and
        ``ServerUnhealthy`` when the inference server is unhealthy at dispatch
        (roadmap 98 — the caller defers the book, never fails it).
    """
    deadline = make_deadline(max_hours)
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, cpu_cores,
                    backend=backend, progress_cb=progress_cb, lang=lang, explicit_output=explicit_output,
                    page_range=page_range, preserve_folders=preserve_folders, force_ocr=force_ocr,
                    deadline=deadline)
    try:
        _run_stages(ctx, OCR_ONLY_CHAIN)
    except _OcrFailed:
        # Backend returned None during OCR; report failure to caller.
        return None
    except WallTimeAbandoned:
        # Wall-time cap bound (roadmap 89) — propagate so the caller records an
        # abandonment (no retry event) instead of treating it as a plain failure.
        raise
    except ServerUnhealthy:
        # Roadmap 98: the inference server is dead/hung/wedged — propagate so
        # the caller defers the book (no retry event) instead of failing it.
        raise
    except Exception as e:
        logger.error("OCR stage failed for %s: %s", ctx.pdf_path.name, e)
        return None
    return {"success": True, "path": ctx.ocr_result}


def run_full_pipeline(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    pipeline: str = "full",
    backend: object | None = None,
    lang: str = "en",
    explicit_output: bool = False,
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
    max_hours: float = DEFAULT_MAX_HOURS,
) -> dict[str, Any]:
    """Run the full pipeline for a single PDF: OCR → metadata → EPUB.

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory for intermediate output.
        parallel: Number of parallel inference workers.
        dpi: OCR/resolution DPI.
        cpu_cores: Number of CPU cores for CPU fallback.
        force_ocr: Skip the born-digital text-layer fast path (item 18).
        max_hours: Per-book wall-time cap in hours (roadmap 89); 0 disables.

    Returns:
        Dictionary with conversion details. When the wall-time cap binds
        (roadmap 89) the dict carries ``"abandoned": True`` instead of a plain
        OCR failure — an abandonment records no retry event. When the
        inference server is unhealthy (roadmap 98) the dict carries
        ``"deferred": True`` — a deferral records no retry event either.
    """
    ctx = _make_ctx(pdf_path, output_dir, parallel, dpi, cpu_cores, backend=backend, lang=lang,
                    explicit_output=explicit_output, page_range=page_range, preserve_folders=preserve_folders,
                    force_ocr=force_ocr, deadline=make_deadline(max_hours))
    try:
        # Ensure the EPUB output directory exists before the EpubStage writes.
        ctx.epub_file.parent.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        logger.error("Cannot create EPUB parent dir for %s: %s", ctx.pdf_path.name, e)
        return {"success": False, "error": f"cannot create output dir: {e}"}

    # "full" = OCR + metadata + EPUB; other modes stop after metadata.
    chain = FULL_CHAIN if pipeline == "full" else (OcrStage, MetadataStage)
    try:
        _run_stages(ctx, chain)
    except _OcrFailed:
        return {"success": False, "error": "OCR failed"}
    except WallTimeAbandoned as e:
        # Wall-time cap bound (roadmap 89) — an abandonment, not a failure.
        return {"success": False, "abandoned": True, "error": str(e)}
    except ServerUnhealthy as e:
        # Roadmap 98: the inference server is unhealthy — a deferred book,
        # never a failure (no retry event; it resumes for free).
        return {"success": False, "deferred": True, "error": str(e)}
    except Exception as e:
        logger.error("Pipeline failed for %s: %s", ctx.pdf_path.name, e)
        return {"success": False, "error": str(e)}

    result = {
        "success": ctx.epub_error is None,
        "md_file": str(ctx.md_file.relative_to(output_dir) if ctx.md_file.is_relative_to(output_dir) else ctx.md_file),
        "epub_file": ctx.epub_file.name,
    }
    # Surface metadata injection failure (if any) without failing the conversion.
    if ctx.metadata_error:
        result["metadata_error"] = ctx.metadata_error
    # Surface EPUB failure: success flips to False so callers can tell OCR success
    # from EPUB failure.
    if ctx.epub_error:
        result["epub_error"] = ctx.epub_error
    return result




# ─── CLI orchestration helpers ─────────────────────────────────────────────────
# These functions are shared by the CLI (bash) and the GUI. The CLI keeps only
# window-pausing and background EPUB jobs in bash; everything else lives here.


# Output-path validation (E4)
#
# Absolute system directories under which an output directory is refused.
# The root "/" is handled specially (every absolute path is relative to it).
SYSTEM_DIRS: tuple[Path, ...] = (
    Path("/etc"), Path("/usr"), Path("/opt"), Path("/var"), Path("/boot"),
    Path("/sys"), Path("/proc"), Path("/bin"), Path("/sbin"),
    Path("/lib"), Path("/lib64"),
)

def _system_dirs() -> tuple[Path, ...]:
    """SYSTEM_DIRS resolved so macOS symlinked roots (/etc → /private/etc, ...) match."""
    return tuple(d.resolve() for d in SYSTEM_DIRS)


def _resolve_real(path: Path) -> Path:
    """Resolve path following symlinks on the deepest existing ancestor.

    Unlike Path.resolve() this does not require the full path to exist.
    """
    path = Path(os.path.normpath(path.expanduser()))
    parts: list[str] = []
    ancestor = path
    # Walk up to the deepest ancestor that exists (path itself may not exist).
    while not ancestor.exists() and ancestor != ancestor.parent:
        parts.append(ancestor.name)
        ancestor = ancestor.parent
    real = ancestor.resolve()
    # Re-append the not-yet-existing tail components.
    for part in reversed(parts):
        real = real / part
    return real


def resolve_output_dir(raw: str | Path | None, source_dir: Path, *,
                       explicit: bool = False, allow_mount: bool = False) -> Path:
    """Resolve the output directory, refusing system/root-owned paths.

    raw is the configured/given output path (None/empty → default
    <resolved source>/output). The returned path is always absolute and
    resolved. Raises ValueError on refusal (log the message, exit).

    allow_mount (roadmap 133) opts an explicitly named output out of the
    /mnt refusal: a resolved output under /mnt is accepted only when
    allow_mount is set (the default refusal is unchanged), and only when
    the resolved path still sits inside /mnt — a symlink inside /mnt that
    escapes to a system directory is still refused. The opt-in covers the
    explicit branch only; the default <source>/output branch keeps its
    unconditional refusal.
    """
    source_dir = Path(source_dir)
    if raw is None or str(raw).strip() == "":
        # Default: <resolved source>/output. Verify it stays inside source.
        resolved_source = source_dir.resolve()
        out = resolved_source / "output"
        if not out.is_relative_to(resolved_source):
            raise ValueError(
                f"default output path {out} escapes source directory {resolved_source}"
            )
        if _is_system(out) or _is_system(resolved_source):
            raise ValueError(f"refusing output directory inside system path: {out}")
        logger.info("default output: %s", out)
        return out

    out = _resolve_real(Path(raw))
    if _is_system(out):
        # Roadmap 133: the explicit opt-in accepts a named mount/NAS output.
        # _resolve_real already resolved symlinks, so an escape out of /mnt
        # (e.g. /mnt/link -> /usr/share) fails the stays-inside check and is
        # still refused; only the /mnt tree is accepted, never other system
        # directories.
        if allow_mount and _is_mount_path(out):
            logger.info("mount output accepted (allow_mount_output): %s", out)
            return out
        raise ValueError(f"refusing output directory inside system path: {out}")
    logger.info("output directory: %s", out)
    return out


def _is_mount_path(path: Path) -> bool:
    """True when the path is /mnt itself or nests inside it (roadmap 133).

    The named-mount boundary for the allow_mount_output opt-in — /mnt is
    where external drives/NAS shares mount on the fleet hosts, so it is
    the only system tree the opt-in accepts. Callers pass the already-
    resolved path, so no symlink resolution happens here.
    """
    return path == Path("/mnt") or path.is_relative_to(Path("/mnt"))


def _is_system(path: Path) -> bool:
    """True when the path equals or nests inside a system directory.

    A path with an ancestor named "src" is treated as a workspace tree
    (e.g. /usr/local/src/pdfs-to-epub, ~/src/pdfs-to-epub), not a system
    path — the "src" folder marks the project root the user intends to
    write into.
    """
    path = path.resolve()
    # The root "/" is refused outright (every absolute path is relative to it).
    if path == Path("/"):
        return True
    # External storage (drives mounted under /mnt) is never a safe output location.
    if path == Path("/mnt") or path.is_relative_to(Path("/mnt")):
        return True
    # Workspace exception: an ancestor "src" marks a workspace tree only when the
    # src ancestor is itself a known workspace root (~/src or /usr/local/src) —
    # not any arbitrary "src" folder under a system directory.
    home = Path.home()
    for a in path.parents:
        if a.name == "src" and (a == Path("/usr/local/src").resolve() or a.is_relative_to(home)):
            return False
    return any(path == d or path.is_relative_to(d) for d in _system_dirs())


def process_pdf(
    pdf: Path,
    source_dir: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int,
    explicit_output: bool,
    dry_run: bool = False,
    verbose: bool = False,
    backend: object | None = None,
    lang: str = "en",
    page_range: list[int] | None = None,
    preserve_folders: bool = True,
    force_ocr: bool = False,
    consensus: bool = False,
    layout: bool = False,
    force: bool = False,
    max_hours: float = DEFAULT_MAX_HOURS,
    allow_mount: bool = False,
) -> dict[str, Any]:
    """Run the per-PDF orchestration: skip check, OCR, metadata injection.

    ``force`` (roadmap 85 --reconvert) re-runs over an existing Markdown —
    the skip check is bypassed and the deliverables overwrite in place.

    ``max_hours`` (roadmap 89) is the per-book wall-time cap in hours (0
    disables); the deadline is measured from this call — the worker start — so
    a queued book is never penalised for waiting. When the cap binds the result
    carries status "abandoned" (an abandonment, not a failure — the caller
    records it through the owner with no retry event).

    ``allow_mount`` (roadmap 133) forwards the /mnt output opt-in to the
    output-dir resolution below, so the per-PDF re-resolution accepts the
    same named mount the caller already accepted (the default refusal is
    unchanged when it is off).

    Composes the shared stage chain (OcrStage + MetadataStage) instead of
    re-implementing the OCR/metadata sequence inline — the same stages the
    run_single_pdf / run_full_pipeline paths run. No EpubStage: the CLI and
    the GUI launch EPUB jobs themselves in the background.

    Returns a dict with:
        status: "dry-run" | "skipped" | "converted" | "failed" | "abandoned"
        rel_path, stem, md_file, epub_file, already_converted
    """
    pdf = Path(pdf)
    source_dir = Path(source_dir)
    output_dir = resolve_output_dir(str(output_dir), source_dir, explicit=explicit_output,
                                    allow_mount=allow_mount)
    rel_path = pdf.relative_to(source_dir)
    stem = pdf.stem

    # Shared context builder — resolves md_file/epub_file with the same
    # layout rules as the stage-chain paths (md_path_for/epub_path_for), so
    # the per-file paths can never drift between the two orchestrations.
    ctx = _make_ctx(pdf, output_dir, parallel, dpi, cpu_cores,
                    backend=backend, source_dir=source_dir,
                    explicit_output=explicit_output, lang=lang,
                    page_range=page_range, preserve_folders=preserve_folders,
                    force_ocr=force_ocr, consensus=consensus, layout=layout,
                    deadline=make_deadline(max_hours))

    # Skip check (B31): non-empty Markdown means this PDF was converted — the
    # same rule as resolve_resume and the CLI's already-converted count; a
    # zero-byte md (crash mid-write) re-runs OCR instead of skipping.
    # Roadmap 123: the pre-scan skip must not accept a non-empty-but-truncated
    # Markdown — the integrity demotion here keeps this layer consistent with
    # the resume decision (progress.resume_existence), so a truncated md
    # re-OCRs instead of being silently re-skipped.
    already_converted = md_exists_nonempty(ctx.md_file) and md_intact(ctx.md_file)

    result = {
        "status": None,
        "rel_path": str(rel_path),
        "stem": stem,
        "md_file": str(ctx.md_file),
        "epub_file": str(ctx.epub_file),
        "already_converted": already_converted,
    }

    if dry_run:
        result["status"] = "dry-run"
        return result

    # force (roadmap 85 --reconvert): the skip is bypassed — queued sources
    # re-run from scratch and overwrite their deliverables in place.
    if already_converted and not force:
        result["status"] = "skipped"
        return result

    try:
        # OCR then metadata injection via the shared stages. Only _OcrFailed,
        # WallTimeAbandoned, and ServerUnhealthy are handled here — any other
        # exception propagates to the caller, matching the pre-refactor
        # contract.
        _run_stages(ctx, (OcrStage, MetadataStage))
    except _OcrFailed:
        # Backend returned None during OCR; report failure to caller.
        result["status"] = "failed"
        result["error"] = "OCR failed"
        return result
    except WallTimeAbandoned as e:
        # Wall-time cap bound (roadmap 89) — an abandonment, NOT a failure:
        # the caller records it through the owner (no retry event) and moves
        # to the next book. The deadline was measured from this call (worker
        # start), so a queued book is never penalised for waiting.
        result["status"] = "abandoned"
        result["error"] = str(e)
        return result
    except ServerUnhealthy as e:
        # Roadmap 98: the inference server was unhealthy at dispatch — a
        # deferral with a clear report, NOT a failure: no retry event, and
        # the book resumes for free on the next run.
        result["status"] = "deferred"
        result["error"] = str(e)
        return result

    # Surface metadata injection failure (best-effort — conversion continues).
    if ctx.metadata_error:
        result["metadata_error"] = ctx.metadata_error

    result["status"] = "converted"
    return result


def hardware_json() -> dict[str, Any]:
    """Return hardware detection + auto-detected defaults as a dict."""
    # Imported lazily to keep module import light.
    from .hardware import auto_parallel, detect_hardware

    hw = detect_hardware()
    return {
        "cores": hw["cores"],
        "model": hw["model"],
        "ram_mb": hw["ram_mb"],
        "vram_mb": hw["vram_mb"],
        "gpu_name": hw["gpu_name"],
        "gpu_vendor": hw["gpu_vendor"],
        "parallel": auto_parallel(hw["vram_mb"], hw["cores"], hw["ram_mb"]),
    }


def settings_json(settings_file: Path | None = None) -> dict[str, Any]:
    """Return the shared settings.yml defaults as a dict.

    Reads the given settings file (default: <repo>/settings.yml, gitignored)
    and returns the keys the CLI uses: parallel, dpi, output_dir. Missing or
    invalid values are omitted.
    """
    from .settings import cli_settings_json

    return cli_settings_json(settings_file)


def cli_main(argv: list[str] | None = None) -> int:
    """CLI entry point for the CLI orchestration.

    Modes:
        --detect                          Print hardware JSON and exit
        --list --source DIR [--output DIR] [--allow-mount-output]
            Print PDF list JSON and exit
        --pdf PDF --source DIR --output DIR [--parallel N] [--dpi N]
            [--cpu-cores N] [--explicit-output] [--allow-mount-output]
            [--dry-run] [--verbose] [--force-ocr]
            Print per-PDF JSON and exit
    """
    import argparse

    parser = argparse.ArgumentParser(description="pdfs-to-epub CLI orchestration")
    parser.add_argument("--detect", action="store_true", help="Print hardware detection JSON and exit")
    parser.add_argument("--settings", action="store_true", help="Print settings.yml defaults JSON and exit")
    parser.add_argument("--settings-file", type=Path, default=None, help="Path to settings.yml (default: <repo>/settings.yml)")
    parser.add_argument("--list", action="store_true", help="Print PDF list JSON and exit")
    parser.add_argument("--pdf", type=Path, help="Single PDF to process")
    parser.add_argument("--source", type=Path, help="Source directory")
    parser.add_argument("--output", type=Path, help="Output directory")
    add_ocr_args(parser, dpi_default=None)
    parser.add_argument("--cpu-cores", type=int, default=0, help="CPU cores (0 = auto)")
    parser.add_argument("--explicit-output", action="store_true", help="Output folder was explicitly given")
    parser.add_argument("--allow-mount-output", action="store_true",
                        help="Accept an explicitly named /mnt output directory")
    parser.add_argument("--dry-run", action="store_true", help="Print planned actions without doing them")
    parser.add_argument("--verbose", action="store_true", help="Print extra debug output")
    args = parser.parse_args(argv)

    # Validate numeric args; 0 means "auto" and is skipped.
    try:
        if args.parallel:
            args.parallel = check_parallel(args.parallel)
        args.dpi = check_dpi(args.dpi) if args.dpi is not None else default_dpi()
        if args.cpu_cores:
            args.cpu_cores = check_cpu_cores(args.cpu_cores)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2

    if args.detect:
        emit_json(hardware_json())
        return 0

    if args.settings:
        emit_json(settings_json(args.settings_file))
        return 0

    if args.list:
        if not args.source:
            print("Error: --source required for --list", file=sys.stderr)
            return 2
        source = args.source.resolve()
        if not source.exists():
            print(f"Error: source directory '{args.source}' does not exist.", file=sys.stderr)
            return 2
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.output),
                                        allow_mount=bool(args.allow_mount_output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdfs = find_pdfs(source)
        # B31: non-empty rule (md_exists_nonempty) — matches the CLI --list
        # count in cli.py; a zero-byte md is not "already converted".
        already = sum(1 for p in pdfs if md_exists_nonempty(md_path_for(output, source, p)))
        emit_json({
            "pdfs": [str(p) for p in pdfs],
            "total": len(pdfs),
            "already_converted": already,
        })
        return 0

    if args.pdf:
        # Single-PDF mode: needs both source and output.
        if not args.source or not args.output:
            print("Error: --pdf requires --source and --output", file=sys.stderr)
            return 2
        source = args.source.resolve()
        if not source.exists():
            print(f"Error: source directory '{args.source}' does not exist.", file=sys.stderr)
            return 2
        try:
            output = resolve_output_dir(args.output, source, explicit=bool(args.explicit_output),
                                        allow_mount=bool(args.allow_mount_output))
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        pdf = args.pdf.resolve()
        if not pdf.is_file():
            print(f"Error: --pdf not a file: {pdf}", file=sys.stderr)
            return 2
        # Auto-detect cores/parallelism when not given (0 means auto).
        cpu_cores = args.cpu_cores or detect_cpu_cores()
        parallel = args.parallel or auto_parallel(detect_vram_mb(), cpu_cores, detect_ram_mb())
        try:
            result = process_pdf(
                pdf, source, output,
                parallel, args.dpi, cpu_cores,
                args.explicit_output, args.dry_run, args.verbose,
                force_ocr=args.force_ocr,
            )
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 2
        emit_json(result)
        return 1 if result.get("status") == "failed" else 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(cli_main())


# ── Per-run cover-image cache (item 8) ─────────────────────────────────────────
# cover_image() re-renders the first page every call; resolving it once per
# (pdf, out_dir) keeps repeated calls cheap across the CLI and the GUI.
_COVER_CACHE: dict[tuple[str, str], Path | None] = {}


def cover_for(pdf: Path, out_dir: Path) -> Path | None:
    """Cached cover_image(): per-(pdf, out_dir) resolution, shared across calls."""
    from .cover import cover_image
    try:
        key = (str(Path(pdf).resolve()), str(Path(out_dir).resolve()))
    except Exception:
        key = (str(pdf), str(out_dir))
    if key not in _COVER_CACHE:
        _COVER_CACHE[key] = cover_image(pdf, out_dir)
    return _COVER_CACHE[key]