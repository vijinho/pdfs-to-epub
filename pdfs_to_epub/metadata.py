"""PDF metadata extraction and YAML front-matter injection (pypdfium2).

Purpose:
    Best-effort extraction of a PDF's intrinsic metadata (title, author,
    subject, creator, dates) and its serialization as YAML front matter
    prepended to the Markdown file produced by OCR, so Pandoc/epubcheck
    see a valid title/date/lang instead of a bare document. In Calibre
    libraries the curated metadata.opf beside the PDF outranks the PDF's
    embedded dict for title/author/date (read_calibre_opf).

Inputs:
    PDF path (extract_pdf_meta / front_matter_for), a metadata dict, and a
    Markdown file path (inject_metadata).

Outputs:
    extract_pdf_meta -> dict of lowercased metadata keys.
    parse_pdf_date -> ISO "YYYY-MM-DD" string (or "").
    front_matter_for -> dict ready for yaml.safe_dump.
    inject_metadata -> writes front matter + sidecar meta.json next to the
                       Markdown file.
    parse_pdf_arg -> expanded path of the single CLI PDF argument (exits 2
                     on missing argument or non-file path).

Pipeline position:
    Stage 2 of pipeline.py ("Metadata injection"), between OCR and EPUB
    generation. The Markdown must exist on disk before injection.
"""

import json
import logging
import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from .pdfium import pdfium_lock
from .text_utils import HEADING_RE as _HEADING_RE_SHARED
from .text_utils import clean_text as _clean_text
from .text_utils import has_front_matter
from .validation import clean_lang as _clean_lang

logger = logging.getLogger(__name__)


def parse_pdf_arg(argv: list[str], usage: str) -> Path:
    """Parse the single-PDF-path argument shared by both metadata CLIs.

    ``python -m pdfs_to_epub.metadata`` and ``extract_pdf_meta.py`` take
    exactly one PDF path with identical error behaviour: a missing argument
    prints *usage* and exits 2, a path that is not a regular file prints an
    error and exits 2. Returns the expanded path on success (cohesion pass
    step 16 / A9 — one owner for the duplicated preamble).

    Example:
        >>> pdf = parse_pdf_arg(["prog", "~/book.pdf"], "Usage: prog <pdf>")  # doctest: +SKIP
    """
    if len(argv) < 2:
        print(usage, file=sys.stderr)
        sys.exit(2)
    pdf = Path(argv[1]).expanduser()
    if not pdf.is_file():
        print(f"Error: {pdf} is not a file", file=sys.stderr)
        sys.exit(2)
    return pdf


def extract_pdf_meta(pdf_path: Path) -> dict[str, Any]:
    """Extract metadata from a PDF file.

    Args:
        pdf_path: Path to the PDF file.

    Returns:
        Dictionary of extracted metadata.
    """
    metadata = {}
    try:
        # Open the PDF and read its metadata dictionary
        from pypdfium2 import PdfDocument  # optional dependency — metadata is best-effort
        # B116: PDFium is not thread-safe — the session runs under the
        # module-level lock (concurrent worker threads aborted the heap).
        with pdfium_lock():
            doc = PdfDocument(pdf_path)
            meta = doc.get_metadata_dict() or {}
            doc.close()

        # Keep every key we read, lowercased — date parsing needs creationdate/moddate
        for key, value in meta.items():
            if value:
                metadata[str(key).lower()] = value
    except Exception as e:
        # Metadata extraction is best-effort; log and continue with empty dict
        logger.warning("Could not extract metadata from %s: %s", pdf_path, e)

    return metadata


# Calibre writes metadata.opf (OPF package XML) beside each book file. When
# present it carries the library's curated title/author/date — the PDF's own
# Info dict is often missing on scans, and its creation date reflects
# scanning, not publication. Best-effort: absent or unparseable files yield
# {} and the PDF-only chain is untouched.
_CALIBRE_OPF = "metadata.opf"
_DC_NS = "{http://purl.org/dc/elements/1.1/}"
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def read_calibre_opf(pdf_path: Path) -> dict[str, str]:
    """Read Calibre's metadata.opf beside a PDF; {} when absent/unparseable.

    Returns any of {"title", "author", "date", "language"} from the DC
    elements — the curated library copy outranks the PDF's embedded metadata.
    Only dc:creator feeds author (dc:contributor carries the calibre backer
    role, not people); multiple creators join with ", ". The date is
    truncated to ISO YYYY-MM-DD. dc:language (B83) feeds the EPUB front
    matter's lang tag — the book's own library metadata outranks the corpus
    default; normalization happens at the front-matter build (clean_lang).
    """
    opf = Path(pdf_path).parent / _CALIBRE_OPF
    if not opf.is_file():
        return {}
    try:
        root = ET.parse(opf).getroot()
        out: dict[str, str] = {}
        title = (root.findtext(f".//{_DC_NS}title") or "").strip()
        if title:
            out["title"] = title
        creators = [(c.text or "").strip() for c in root.findall(f".//{_DC_NS}creator")]
        author = ", ".join(c for c in creators if c)
        if author:
            out["author"] = author
        m = _ISO_DATE_RE.match((root.findtext(f".//{_DC_NS}date") or "").strip())
        if m:
            out["date"] = m.group(0)
        language = (root.findtext(f".//{_DC_NS}language") or "").strip()
        if language:
            out["language"] = language
        return out
    except Exception:
        logger.debug("calibre metadata.opf unreadable for %s", pdf_path, exc_info=True)
        return {}


def parse_pdf_date(meta: dict[str, Any]) -> str:
    """Return an ISO date from PDF metadata (CreationDate/ModDate), else ''."""
    for key in ("creationdate", "moddate"):
        v = meta.get(key)
        if v:
            # PDF date format: D:YYYYMMDDHHmmSS... — grab first 8 digits
            m = re.match(r"D:(\d{4})(\d{2})(\d{2})", str(v))
            if m:
                return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


# Archaic-vocabulary cliff (roadmap 57): books published before this year use
# forms the modern top-10k reference under-scores, so the era-sensitive quality
# gates (the dictionary-hit demotion and the book word-form flag) are bypassed
# for them. 1826 is the measured cliff — docs/agents/editor.md §Archaic English
# (pre-1826: 40 books, ~0.7% of dated OPFs; pre-1726 above all).
ARCHAIC_CUTOFF_YEAR = 1826


def _year_from_date(value: object) -> int | None:
    """Extract a 4-digit year from an ISO-ish date string; None when absent."""
    if not value:
        return None
    m = re.match(r"\s*(\d{4})", str(value))
    return int(m.group(1)) if m else None


def publication_year(pdf_path: Path) -> int | None:
    """Best-effort publication year for a book (roadmap 57 era gate).

    The curated Calibre metadata.opf date beside the PDF is the publication
    date and wins; the PDF's embedded CreationDate/ModDate is a fallback proxy
    — for a scan it is the scan date, not the publication date, so it can only
    under-detect (an undetected archaic book keeps the standard gates, the
    documented advisory cost). Returns the year, or None when no parseable
    date exists.

    >>> publication_year(Path("book.pdf"))  # metadata.opf dated 1776-01-01
    1776
    """
    pdf_path = Path(pdf_path)
    # Curated OPF publication date wins (the reliable source on-library).
    year = _year_from_date(read_calibre_opf(pdf_path).get("date"))
    if year is not None:
        return year
    # Fallback proxy: the PDF's embedded date (under-detects for scans).
    return _year_from_date(parse_pdf_date(extract_pdf_meta(pdf_path)))


def is_archaic_era(pdf_path: Path, cutoff_year: int = ARCHAIC_CUTOFF_YEAR) -> bool:
    """Whether the book predates the archaic-vocabulary cliff (roadmap 57).

    True when the publication year is parseable and strictly below
    ``cutoff_year`` (default ``ARCHAIC_CUTOFF_YEAR``). Best-effort — no
    parseable date or any failure means False, so the standard quality gates
    apply; this never raises (the gates must not fail a conversion).

    >>> is_archaic_era(Path("old.pdf"))   # publication year 1776
    True
    """
    try:
        year = publication_year(pdf_path)
    except Exception:  # best-effort: era detection never fails a conversion
        logger.debug("era detection failed for %s", pdf_path, exc_info=True)
        return False
    return year is not None and year < cutoff_year


def front_matter_for(pdf_path: Path, metadata: dict[str, Any] | None = None,
                     lang: str = "en") -> dict[str, str]:
    """Build the YAML front-matter dict for a PDF (shared by inject_metadata
    and the standalone extract_pdf_meta helper).

    Calibre's metadata.opf beside the PDF outranks the PDF's embedded dict
    for title/author/date (read_calibre_opf — best-effort; {} off-library).
    Title fallback: OPF/PDF title → filename stem → "Untitled".
    Date: OPF curated date → any date already merged into the dict →
    CreationDate/ModDate when parseable → today.
    Lang (B83): an explicitly supplied lang (anything other than the corpus
    default "en") outranks auto-detection per the precedence chain
    (CLI > env > settings > auto-detect); otherwise the curated OPF's
    dc:language is the source; absent → "en". The tag is always written,
    so pandoc never falls back to the host locale (LANG=C emitted
    xml:lang="C" — invalid RFC 5646, OPF-092 under epubcheck strict).
    """
    pdf_path = Path(pdf_path)
    if metadata is None:
        # Lazy extraction: only open the PDF when no dict was supplied
        metadata = extract_pdf_meta(pdf_path)
    # Calibre library metadata outranks the PDF's embedded Info dict.
    calibre = read_calibre_opf(pdf_path)
    merged = {**metadata, **calibre}
    stem = pdf_path.stem
    # Title fallback chain: OPF/PDF title → stem with separators → "Untitled"
    title = merged.get("title") or stem.replace("_", " ").replace("-", " ") or "Untitled"
    title = _clean_text(title)
    # B83 lang resolution: explicit lang (non-default) wins; else the curated
    # dc:language — read from the merge so it also arrives via inject_metadata_for's
    # OPF merge when the Markdown sits in a different folder than the source PDF
    # (same pattern as the date chain below); else the passed lang / "en".
    curated_lang = (merged.get("language") or "").strip()
    explicit_lang = bool(lang) and lang != "en"
    front = {"title": title,
             "lang": _clean_lang(lang if explicit_lang else (curated_lang or lang), "en")}
    # Date: curated OPF publication date wins; then any date already merged
    # into the dict (inject_metadata_for merges the OPF before calling in —
    # the Markdown may sit in a different folder than the source PDF, so the
    # re-check above can miss it); then parseable PDF date; otherwise today
    # (ISO) so Pandoc always sees a date.
    front["date"] = (calibre.get("date") or metadata.get("date")
                     or parse_pdf_date(metadata) or date.today().isoformat())
    for key in ("author", "subject", "creator"):
        value = merged.get(key)
        if value and str(value).strip():
            v = _clean_text(value)
            if v:
                # Only write non-empty, cleaned values (skip whitespace-only entries)
                front[key] = v
    return front




def _first_heading(md_file: Path) -> str:
    """Return the text of the first Markdown heading in the file, or ""."""
    try:
        # errors="replace": never fail on OCR-mangled bytes
        for line in md_file.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _HEADING_RE_SHARED.match(line)
            if m:
                text = m.group(1).strip()
                # Skip orphaned/markup-leading lines (sanitize hoists
                # <span id="page-N-M"> above the heading) — require a plain heading.
                if not text or text.startswith("<") or "<span" in text:
                    continue
                return text
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return ""


def inject_metadata(md_file: Path, metadata: dict[str, Any], lang: str = "en") -> None:
    """Write YAML front matter to the Markdown file.

    Title fallback chain: metadata title (the caller may pre-merge Calibre's
    metadata.opf — see inject_metadata_for) → first heading in the Markdown
    → filename stem → "Untitled".

    Args:
        md_file: Path to the Markdown file to write front matter to.
        metadata: Dictionary of metadata to inject.
    """
    # Build the front matter dict via the shared path — one date path, one field filter.
    # Title fallback: metadata title → first heading → filename stem → "Untitled".
    front_matter = front_matter_for(md_file, metadata, lang=lang)
    if not metadata.get("title"):
        # No PDF title — try the first clean Markdown heading (better than a bare stem)
        heading = _first_heading(md_file)
        if heading:
            front_matter["title"] = _clean_text(heading)
    # Assemble YAML block as --- delimited front matter
    header = "---\n" + yaml.safe_dump(front_matter, allow_unicode=True) + "---\n\n"

    existing = md_file.read_text(encoding="utf-8", errors="replace") if md_file.exists() else ""
    if has_front_matter(existing):
        # Front matter already present — leave content untouched; do not
        # refresh the sidecar either (it may belong to a hand-edited file).
        return
    # Strip XML-invalid control characters (C0 controls + U+FFFE/U+FFFF,
    # which XML 1.0 forbids — B32) so Pandoc/epubcheck don't fail.
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", existing)
    if cleaned != existing:
        # Control characters removed — rewrite the file before anything else
        md_file.write_text(cleaned, encoding="utf-8")
    # Sidecar next to the Markdown (kept for compatibility) — only when front
    # matter is actually injected.
    try:
        (md_file.parent / "meta.json").write_text(json.dumps(metadata), encoding="utf-8")
    except OSError:
        logger.debug("sidecar update failed", exc_info=True)
    md_file.write_text(header + cleaned, encoding="utf-8")


if __name__ == "__main__":
    # CLI entry point: print the extracted metadata as JSON. The argument
    # preamble is the shared parse_pdf_arg owner (cohesion pass step 16).
    pdf = parse_pdf_arg(sys.argv, "Usage: python -m pdfs_to_epub.metadata <pdf>")
    result = extract_pdf_meta(pdf)
    print(json.dumps(result))


def inject_metadata_for(pdf_path: Path, md_file: Path, lang: str = "en") -> dict[str, Any]:
    """Shared front-matter path: extract PDF metadata, inject into the Markdown file.

    Calibre's metadata.opf beside the PDF (when present) is merged into the
    extracted dict here — this is the pipeline path, and it has the PDF path
    while inject_metadata only sees the Markdown (whose parent is the output
    folder). Downstream consumers (front matter, sidecar, heading fallback)
    all see the curated copy; front_matter_for re-checks for the standalone
    path.

    Returns the metadata dict that was injected (for logging/context). Raises only
    on extract_pdf_meta-level failures (injection itself is best-effort inside
    inject_metadata).
    """
    metadata = extract_pdf_meta(pdf_path)
    metadata.update(read_calibre_opf(pdf_path))
    inject_metadata(md_file, metadata, lang=lang)
    return metadata
