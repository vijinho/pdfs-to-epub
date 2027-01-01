"""Path helpers: discovery, containment, and output-layout resolution.

One owner for the path computations shared by the CLI, the GUI and the
pipeline stage chain: finding PDFs, locating the Markdown/EPUB output for a
PDF, and the containment guard applied to both.
"""

import json
import logging
import os
import re  # container.xml OPF location (epub_intact, roadmap 123)
import zipfile  # EPUB zip open for the integrity check (roadmap 123)
from pathlib import Path

# Log under the pipeline logger namespace so existing handlers/tests see the lines.
logger = logging.getLogger("pdfs_to_epub.pipeline")


def _check_inside(path: Path, root: Path, label: str) -> Path:
    """Refuse a computed path that escapes root. Returns path (absolute)."""
    path = Path(path)
    root = Path(root).resolve()
    # Resolve both sides before comparing, so symlink/.. segments can't sneak a path out.
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"{label} {path} escapes output directory {root}")
    return path


def find_pdfs(source_dir: Path) -> list[Path]:
    """Return all PDFs under source_dir (recursive, case-insensitive, sorted).

    Symlinked directories are skipped (logged) — recursive discovery must not
    follow links into trees outside the source.
    """
    source_dir = Path(source_dir)
    pdfs: list[Path] = []
    for root, dirs, files in os.walk(source_dir):
        root_path = Path(root)
        # Remove symlinked directories from the walk list so recursion never
        # follows links out of the source tree.
        for d in list(dirs):
            p = root_path / d
            if p.is_symlink():
                logger.info("skipping symlinked directory: %s", p)
                dirs.remove(d)
        for filename in files:
            p = root_path / filename
            if p.is_file() and p.suffix.lower() == ".pdf":
                pdfs.append(p)
    return sorted(pdfs)


def order_pdfs(pdfs: list[Path], mode: str = "alpha",
               page_counts: dict[Path, int | None] | None = None) -> list[Path]:
    """Reorder discovered PDFs for processing (roadmap 68/70).

    ``alpha`` (default): sort by path — the order ``find_pdfs`` returns.
    ``size``: file size ascending (smallest first), ties broken by path,
    unreadable sizes last — huge books land at the end of the run, so a
    restart interrupts a small book instead of a 900-page one (Markdown
    files write at completion only; there is no mid-book resume).
    ``pages``: page count ascending (roadmap 70) — the caller supplies the
    counts (``progress.page_counts_for`` resolves them cache-first, probing
    only the misses); ``None``/missing counts sort last, ties by path. Pure
    function of its inputs — resume state is keyed by source path, so
    ordering only steers dispatch, never resume.
    """
    if mode == "size":
        def _key(p: Path) -> tuple[float, str]:
            try:
                return (float(p.stat().st_size), str(p))
            except OSError:
                return (float("inf"), str(p))
        return sorted(pdfs, key=_key)
    if mode == "pages":
        counts = page_counts or {}

        def _key(p: Path) -> tuple[float, str]:
            n = counts.get(p)
            return (float(n) if n is not None else float("inf"), str(p))
        return sorted(pdfs, key=_key)
    return sorted(pdfs)


def _filter_resolved(pdfs: list[Path], wanted: set[Path]) -> list[Path]:
    """Keep only the PDFs whose resolved path is in ``wanted`` — discovery order preserved.

    Shared matching core of the discovery refiners (roadmap 54 --files-from
    and roadmap 85 --reconvert): resolved-path comparison so symlinks and
    ``..`` segments compare consistently; one owner so the two bridges can
    never drift apart.
    """
    return [p for p in pdfs if p.resolve() in wanted]


def filter_pdfs_by_file_list(pdfs: list[Path], files_from: Path) -> list[Path]:
    """Restrict discovered PDFs to those listed in a file (roadmap 54).

    ``files_from`` is a newline-separated list of source paths — absolute, or
    relative to the current working directory — and blank lines are ignored.
    Each listed path is resolved and matched against ``pdfs`` by resolved
    path, so symlinks and ``..`` segments compare consistently; matched PDFs
    keep discovery order. Listed paths that are not in ``pdfs`` (or do not
    exist) simply do not match. Best-effort: an unreadable list file is
    logged and ``pdfs`` is returned unchanged — the filter refines discovery
    for fleet splits, it is never a hard gate.

    >>> filter_pdfs_by_file_list([Path("/src/a.pdf")], Path("/src/list.txt"))
    [PosixPath('/src/a.pdf')]  # list.txt contains "/src/a.pdf"
    """
    try:
        raw = Path(files_from).read_text(encoding="utf-8")
    except OSError:
        # Unreadable/missing list — warn and convert everything discovered.
        logger.warning("--files-from list unreadable: %s — converting all "
                       "discovered PDFs", files_from)
        return pdfs
    wanted: set[Path] = set()
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue  # blank lines carry no path
        p = Path(line)
        if not p.is_absolute():
            p = Path.cwd() / p  # relative paths resolve against the working dir
        wanted.add(p.resolve())
    return _filter_resolved(pdfs, wanted)


def queue_source_pdf(src: Path, output_dir: Path, source_dir: Path) -> Path | None:
    """Derive the source PDF behind a reprocessing-queue record (roadmap 85).

    Standard records (items 46/47) are keyed by the source PDF — returned
    as-is. Repair-triage records (roadmap 80) are keyed by the repaired file
    the repair pass saw: a same-stem ``.pdf`` sibling resolves the default
    layout (the EPUB/Markdown sits beside the source PDF); otherwise the
    layout inversion applies — ``<output>/<rel_parent>/<stem>/<stem>.md``
    (or ``.epub`` in the explicit-output layout) inverts to
    ``<source>/<rel_parent>/<stem>.pdf`` (the roadmap 80 convention).
    Undecidable → ``None`` (the caller records it, never raises). Best-effort.

    >>> queue_source_pdf(Path("/src/book.pdf"), Path("/out"), Path("/src"))
    PosixPath('/src/book.pdf')  # standard record — the key IS the PDF
    """
    src = Path(src)
    if src.suffix == ".pdf":
        return src
    sibling = src.parent / f"{src.stem}.pdf"
    if sibling.is_file():
        return sibling
    # Layout inversion (the roadmap 80 convention): the key's parent.parent is
    # the source-relative directory under the output root; the source PDF is
    # the same-stem file in the source's own directory.
    try:
        rel = src.parent.parent.relative_to(Path(output_dir))
    except ValueError:
        return None              # key outside the output layout
    candidate = Path(source_dir) / rel / f"{src.stem}.pdf"
    return candidate if candidate.is_file() else None


# Roadmap 95 — the canonical reconvert reasons, the vocabulary
# --reconvert-reason accepts. Every class maps to evidence the failure
# stages already record (no new state): the .progress.json statuses
# (failed / retries-exhausted / abandoned — roadmap 88/89) carry the
# stage classes, and the EPUB stage records its failures through the
# same retry-cap owner with the fixed "epub failed (exit N)" reason —
# that reason (or a legacy explicit epub_done=False) is what separates
# it from an OCR failure; the queue's quality reasons
# (book-quality / agreement-fail — items 46/47) carry the
# quality-flagged class. repair-triage queue records (item 80) are
# repair verdicts, not quality flags — plain --reconvert (every reason
# triggers) is their consumer.
RECONVERT_REASONS = ("ocr-failed", "epub-failed", "retries-exhausted",
                     "abandoned", "quality-flagged")
# The queue reasons that count as a quality flag (items 46/47) — the
# quality-flagged class. repair-triage (item 80) is deliberately absent.
_QUEUE_QUALITY_REASONS = ("book-quality", "agreement-fail")


def _read_queue_reasons(queue_file: Path, output_dir: Path,
                        source_dir: Path) -> tuple[dict[Path, set[str]], bool]:
    """Parse the reprocessing queue into {resolved source PDF: {reason, ...}}.

    Shared owner for both queue consumers — the item-85 filter
    (``filter_pdfs_by_queue``) and the roadmap-95 reason filter
    (``filter_pdfs_by_reconvert_reason``) — so the record shape
    (``{source, stem, reason}``) and the source resolution
    (``queue_source_pdf``) exist once. Malformed lines and undecidable
    records are logged and skipped; a missing or unreadable queue yields
    an empty map with ``ok=False`` so each caller applies its own warning
    (the never-a-hard-gate convention).

    >>> _read_queue_reasons(Path("/no.jsonl"), Path("/out"), Path("/src"))
    ({}, False)
    """
    try:
        raw = Path(queue_file).read_text(encoding="utf-8")
    except OSError:
        return {}, False
    reasons: dict[Path, set[str]] = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue  # blank lines carry no record
        try:
            record = json.loads(line)
        except ValueError:
            logger.warning("--reconvert queue: malformed line skipped: %.80s", line)
            continue
        if not isinstance(record, dict):
            continue
        src = record.get("source")
        if not src:
            continue
        pdf = queue_source_pdf(Path(src), output_dir, source_dir)
        if pdf is None:
            logger.warning("--reconvert queue: undecidable source skipped: %s", src)
            continue
        reasons.setdefault(pdf.resolve(), set()).add(str(record.get("reason") or ""))
    return reasons, True


def filter_pdfs_by_queue(pdfs: list[Path], queue_file: Path, output_dir: Path,
                         source_dir: Path) -> list[Path]:
    """Restrict discovered PDFs to the sources named in the reprocessing queue (roadmap 85).

    ``queue_file`` is the ``.reprocess.jsonl`` beside the output root — one
    JSON record per line (``{source, stem, reason}``; items 46/47
    book-quality/agreement-fail keyed by the source PDF, item-80
    repair-triage keyed by the repaired file). Every record's ``source`` is
    resolved to a source PDF via ``queue_source_pdf`` — every reason
    triggers, there is no ``reason`` filtering here (the roadmap-95
    ``--reconvert-reason`` filter is a separate selector —
    ``filter_pdfs_by_reconvert_reason``). Malformed lines and undecidable
    records are logged and skipped; a missing/unreadable queue warns and
    returns ``pdfs`` unchanged — the never-a-hard-gate convention of
    ``filter_pdfs_by_file_list``. Matched PDFs keep discovery order.

    >>> filter_pdfs_by_queue([], Path("/out/.reprocess.jsonl"), Path("/out"), Path("/src"))
    []
    """
    reasons, ok = _read_queue_reasons(queue_file, output_dir, source_dir)
    if not ok:
        # Unreadable/missing queue — warn and convert everything discovered.
        logger.warning("--reconvert queue unreadable: %s — converting all "
                       "discovered PDFs", queue_file)
        return pdfs
    return _filter_resolved(pdfs, set(reasons))


def classify_reconvert_reasons(pdf: Path, source: Path, progress: dict[str, str],
                               epub_done: dict[str, bool], failures: dict[str, str],
                               queue_reasons: set[str]) -> set[str]:
    """Map one PDF's recorded evidence to the canonical reasons it matches (roadmap 95).

    A pure function over the evidence the failure stages already record —
    no new state. The status classes are exclusive (the status decides
    which one). An EPUB-build failure is separated from an OCR failure by
    the recorded reason: both stages record through the same retry-cap
    owner (retry_policy.record_failure), but the EPUB stage writes the
    fixed "epub failed (exit N)" string (cli.py's EPUB-outcome writer) —
    a legacy explicit epub_done=False also marks it (the current writer
    pops the marker on failure, so absence alone proves nothing). The
    quality flag is orthogonal (a queued book also matches its status
    class). Legacy absolute keys resolve through ``progress.map_get``. A
    book with no recorded failure (done / pending / untracked) matches
    only ``quality-flagged`` when queued; the empty set means no reconvert
    reason selects it.

    >>> classify_reconvert_reasons(Path("/s/b.pdf"), Path("/s"), {"b.pdf": "failed"}, {}, {"b.pdf": "OCR failed"}, set())
    {'ocr-failed'}
    >>> classify_reconvert_reasons(Path("/s/b.pdf"), Path("/s"), {"b.pdf": "failed"}, {}, {"b.pdf": "epub failed (exit 1)"}, set())
    {'epub-failed'}
    """
    from .progress import map_get  # lazy: keeps the module import light
    reasons: set[str] = set()
    status = map_get(progress, pdf, source)
    if status == "abandoned":
        reasons.add("abandoned")          # item 89 wall-time cap
    elif status == "retries-exhausted":
        reasons.add("retries-exhausted")  # item 88 cap spent
    elif status == "failed":
        # Both stages record failures through the same retry-cap owner
        # (retry_policy.record_failure). The EPUB stage's reason is the
        # fixed "epub failed (exit N)" format (cli.py's EPUB-outcome
        # writer); a legacy explicit epub_done=False also marks an EPUB
        # failure — the current writer pops the marker on failure, so
        # absence alone proves nothing.
        reason = str(map_get(failures, pdf, source) or "")
        if reason.startswith("epub failed") or map_get(epub_done, pdf, source) is False:
            reasons.add("epub-failed")
        else:
            reasons.add("ocr-failed")
    if queue_reasons & set(_QUEUE_QUALITY_REASONS):
        reasons.add("quality-flagged")
    return reasons


def filter_pdfs_by_reconvert_reason(pdfs: list[Path], reasons: list[str],
                                    output_dir: Path, source_dir: Path) -> list[Path]:
    """Discovery filter: keep only PDFs whose recorded evidence matches a reason.

    Roadmap 95 — the ``--reconvert-reason`` selector. Reads the
    .progress.json statuses + failure reasons (+ epub_done markers) and the
    reprocessing queue (quality reasons); a PDF matches when any requested
    reason appears in ``classify_reconvert_reasons`` (OR across the
    requested reasons).
    Replaces the item-85 queue restriction when reasons are given (the
    reason is the selector; ``--files-from`` still intersects upstream).
    Discovery order preserved; missing progress evidence simply matches
    nothing — the filter selects, it never repairs (never-a-hard-gate).

    >>> filter_pdfs_by_reconvert_reason([], ["ocr-failed"], Path("/out"), Path("/src"))
    []
    """
    from .progress import (
        load_epub_done,
        load_failures,
        load_progress,  # lazy: test seams stay swappable
    )
    progress = load_progress(output_dir)
    epub_done = load_epub_done(output_dir)
    failures = load_failures(output_dir)
    queue_file = Path(output_dir) / ".reprocess.jsonl"
    queue_reasons, queue_ok = _read_queue_reasons(queue_file, output_dir, source_dir)
    if not queue_ok:
        logger.warning("--reconvert queue unreadable: %s — quality-flagged "
                       "matches nothing", queue_file)
    wanted = set(reasons)
    keep: list[Path] = []
    for pdf in pdfs:
        matched = classify_reconvert_reasons(pdf, source_dir, progress, epub_done,
                                             failures, queue_reasons.get(pdf.resolve(), set()))
        if matched & wanted:
            keep.append(pdf)
    return keep


def filter_pdfs_by_page_count(pdfs: list[Path], counts: dict[Path, int | None],
                              min_pages: int | None = None,
                              max_pages: int | None = None) -> list[Path]:
    """Keep only the PDFs whose page count falls within the band (roadmap 90).

    ``counts`` maps each PDF to its page count (``None`` or a missing entry =
    undecidable — resolved cache-first by ``progress.page_counts_for``).
    Inclusive bounds, AND-combined: ``min_pages`` keeps count >= N,
    ``max_pages`` keeps count <= N; a ``None`` bound disables that side.
    Undecidable counts ride through with one warning — the never-a-hard-gate
    convention (item 54 precedent; a failed probe may be transient). Discovery
    order preserved; a pure function of the inputs (no probing, no writes).

    >>> from pathlib import Path
    >>> filter_pdfs_by_page_count([Path("/src/a.pdf")], {Path("/src/a.pdf"): 10}, 5, 20)
    [PosixPath('/src/a.pdf')]
    """
    kept: list[Path] = []
    undecidable = 0
    for p in pdfs:
        n = counts.get(p)
        if n is None:
            kept.append(p)              # undecidable — rides through
            undecidable += 1
            continue
        if min_pages is not None and n < min_pages:
            continue
        if max_pages is not None and n > max_pages:
            continue
        kept.append(p)
    if undecidable:
        logger.warning("page-count band: %d PDF(s) undecidable — riding "
                       "through (a failed probe may be transient)", undecidable)
    return kept


def filter_pdfs_by_size(pdfs: list[Path], max_bytes: int) -> list[Path]:
    """Keep only the PDFs whose file size is at most ``max_bytes`` (roadmap 91).

    Inclusive upper bound (``st_size <= max_bytes``) — the ``--max-size``
    discovery filter skips books too large to finish inside one run's
    wall-time cap (item 89); the exclude counterpart of ``--order size``
    (item 68). Unreadable sizes ride through with one warning — the
    never-a-hard-gate convention (item 54/90 precedent; a failed stat may
    be transient). Discovery order preserved; a pure function (no writes).

    >>> from pathlib import Path
    >>> filter_pdfs_by_size([Path("/s/a.pdf")], 1024)
    [PosixPath('/s/a.pdf')]  # /s/a.pdf unreadable in the doctest — rides through
    """
    kept: list[Path] = []
    unreadable = 0
    for p in pdfs:
        try:
            size = p.stat().st_size
        except OSError:
            kept.append(p)              # unreadable — rides through
            unreadable += 1
            continue
        if size <= max_bytes:
            kept.append(p)
    if unreadable:
        logger.warning("file-size cap: %d PDF(s) unreadable — riding "
                       "through (a failed stat may be transient)", unreadable)
    return kept


def common_ancestor(paths: list[Path]) -> Path:
    """Common ancestor directory of `paths` — the source root for the preserved layout."""
    dirs = [Path(p).resolve().parent for p in paths]
    if not dirs:
        return Path.cwd()
    root = dirs[0]
    # Shrink the root until every directory is contained in it.
    for d in dirs[1:]:
        while not d.is_relative_to(root):
            root = root.parent
    return root


def _exists_nonempty(path: Path) -> bool:
    """True when the file exists and is non-empty; an OSError read is False.

    Private owner of the exists-and-non-empty check — the md/epub public names
    below are thin wrappers (the two bodies used to be byte-identical copies;
    cohesion pass step 4).
    """
    path = Path(path)
    try:
        return path.exists() and path.stat().st_size > 0
    except OSError:
        return False


def md_exists_nonempty(path: Path) -> bool:
    """True when the Markdown file exists and is non-empty."""
    return _exists_nonempty(path)


def epub_exists_nonempty(path: Path) -> bool:
    """True when the EPUB file exists and is non-empty."""
    return _exists_nonempty(path)


def md_intact(path: Path) -> bool:
    """True when the Markdown file decodes as UTF-8 (roadmap 123).

    A power-loss truncation that cuts mid-multibyte-character fails to
    decode; a cut on a character boundary still decodes — the check is
    lightweight by design (the resume-time cost gate measured ~0.4 ms per
    book on real deliverables). An OSError read is False, like the
    existence predicates above.
    """
    path = Path(path)
    try:
        path.read_text(encoding="utf-8")
        return True
    except (OSError, UnicodeDecodeError):
        return False


def epub_intact(path: Path) -> bool:
    """True when the EPUB zip opens and its OPF entry reads (roadmap 123).

    A truncated EPUB loses the zip's central directory (at the file's end) —
    ``ZipFile`` raises BadZipFile; a readable archive with a broken OPF
    fails on the OPF read. The OPF is located via META-INF/container.xml's
    full-path (the standard shape), falling back to any *.opf entry; an
    archive with no OPF at all is not a usable EPUB (False).
    """
    path = Path(path)
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            opf_name = None
            if "META-INF/container.xml" in names:
                m = re.search(rb'full-path="([^"]+)"',
                              zf.read("META-INF/container.xml"))
                if m:
                    opf_name = m.group(1).decode("utf-8")
            if opf_name is None:
                opfs = [n for n in names if n.endswith(".opf")]
                opf_name = opfs[0] if opfs else None
            if opf_name is None:
                return False
            zf.read(opf_name)
        return True
    except (OSError, zipfile.BadZipFile, KeyError):
        return False


def md_path_for(output_dir: Path, source_dir: Path, pdf: Path,
                preserve_folders: bool = True) -> Path:
    """Return the Markdown path for a PDF.

    preserve_folders=True (default): <output>/<rel_parent>/<stem>/<stem>.md —
    the source's relative layout is preserved so same-stem PDFs in different
    subfolders never collide. preserve_folders=False: flat <output>/<stem>/<stem>.md.
    """
    pdf = Path(pdf)
    if preserve_folders:
        rel = pdf.relative_to(source_dir)
        path = Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.md"
    else:
        path = Path(output_dir) / pdf.stem / f"{pdf.stem}.md"
    return _check_inside(path, output_dir, "markdown path")


def epub_path_for(pdf: Path, source_dir: Path, output_dir: Path, explicit_output: bool,
                  preserve_folders: bool = True) -> Path:
    """Return the EPUB path for a PDF.

    Explicit output folder → EPUB next to the Markdown (in the output folder).
    Default → EPUB next to the source PDF.
    preserve_folders=True (default): source-relative subfolder layout, matching
    md_path_for. preserve_folders=False: flat <output>/<stem>/<stem>.epub.
    """
    pdf = Path(pdf)
    if explicit_output:
        if preserve_folders:
            rel = pdf.relative_to(source_dir)
            path = Path(output_dir) / rel.parent / pdf.stem / f"{pdf.stem}.epub"
        else:
            path = Path(output_dir) / pdf.stem / f"{pdf.stem}.epub"
        return _check_inside(path, output_dir, "epub path")
    # Default: EPUB next to the source PDF.
    return sibling_epub(pdf)


def sibling_epub(source: Path) -> Path:
    """Return the EPUB path beside *source*: same folder, same stem, .epub.

    The shared "EPUB beside the source" rule (cohesion pass step 18 / A12):
    the default branch of epub_path_for and the epub CLI's --output fallback
    both place the EPUB beside their input file.
    """
    source = Path(source)
    return source.parent / f"{source.stem}.epub"


def flat_md_path(output_dir: Path, stem: str) -> Path:
    """Return the flat <output>/<stem>/<stem>.md path (no source layout)."""
    return Path(output_dir) / stem / f"{stem}.md"
