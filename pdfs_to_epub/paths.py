"""Path helpers: discovery, containment, and output-layout resolution.

One owner for the path computations shared by the CLI, the GUI and the
pipeline stage chain: finding PDFs, locating the Markdown/EPUB output for a
PDF, and the containment guard applied to both.
"""

import logging
import os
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
    return [p for p in pdfs if p.resolve() in wanted]


def common_ancestor(paths: list) -> Path:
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
