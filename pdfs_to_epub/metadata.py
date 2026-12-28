"""PDF metadata extraction and YAML front-matter injection (pypdfium2).

Purpose:
    Best-effort extraction of a PDF's intrinsic metadata (title, author,
    subject, creator, dates) and its serialization as YAML front matter
    prepended to the Markdown file produced by OCR, so Pandoc/epubcheck
    see a valid title/date/lang instead of a bare document.

Inputs:
    PDF path (extract_pdf_meta / front_matter_for), a metadata dict, and a
    Markdown file path (inject_metadata).

Outputs:
    extract_pdf_meta -> dict of lowercased metadata keys.
    parse_pdf_date -> ISO "YYYY-MM-DD" string (or "").
    front_matter_for -> dict ready for yaml.safe_dump.
    inject_metadata -> writes front matter + sidecar meta.json next to the
                       Markdown file.

Pipeline position:
    Stage 2 of pipeline.py ("Metadata injection"), between OCR and EPUB
    generation. The Markdown must exist on disk before injection.
"""

import json
import logging
import re
from datetime import date
from pathlib import Path

import yaml

from .text_utils import HEADING_RE as _HEADING_RE_SHARED
from .text_utils import clean_text as _clean_text
from .validation import clean_lang as _clean_lang

logger = logging.getLogger(__name__)


def extract_pdf_meta(pdf_path: Path) -> dict:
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


def parse_pdf_date(meta: dict) -> str:
    """Return an ISO date from PDF metadata (CreationDate/ModDate), else ''."""
    for key in ("creationdate", "moddate"):
        v = meta.get(key)
        if v:
            # PDF date format: D:YYYYMMDDHHmmSS... — grab first 8 digits
            m = re.match(r"D:(\d{4})(\d{2})(\d{2})", str(v))
            if m:
                return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def front_matter_for(pdf_path: Path, metadata: dict | None = None, lang: str = "en") -> dict:
    """Build the YAML front-matter dict for a PDF (shared by inject_metadata
    and the standalone extract_pdf_meta helper).

    Title fallback: PDF metadata title → filename stem → "Untitled".
    Date: CreationDate/ModDate when parseable, else today.
    """
    pdf_path = Path(pdf_path)
    if metadata is None:
        # Lazy extraction: only open the PDF when no dict was supplied
        metadata = extract_pdf_meta(pdf_path)
    stem = pdf_path.stem
    # Title fallback chain: PDF title → stem with separators → "Untitled"
    title = metadata.get("title") or stem.replace("_", " ").replace("-", " ") or "Untitled"
    title = _clean_text(title)
    # Sanitize title via text_utils (strips HTML spans/markdown links); normalize lang tag
    front = {"title": title, "lang": _clean_lang(lang, "en")}
    # Date: parseable PDF date wins; otherwise today (ISO) so Pandoc always sees a date
    front["date"] = parse_pdf_date(metadata) or date.today().isoformat()
    for key in ("author", "subject", "creator"):
        value = metadata.get(key)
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


def inject_metadata(md_file: Path, metadata: dict, lang: str = "en") -> None:
    """Write YAML front matter to the Markdown file.

    Title fallback chain: PDF metadata title → first heading in the Markdown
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
    if existing.lstrip().startswith("---"):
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
    import sys

    # CLI entry point: print the extracted metadata as JSON
    if len(sys.argv) < 2:
        print("Usage: python -m pdfs_to_epub.metadata <pdf>", file=sys.stderr)
        sys.exit(2)
    pdf = Path(sys.argv[1]).expanduser()
    if not pdf.is_file():
        print(f"Error: {pdf} is not a file", file=sys.stderr)
        sys.exit(2)
    result = extract_pdf_meta(pdf)
    print(json.dumps(result))


def inject_metadata_for(pdf_path: Path, md_file: Path, lang: str = "en") -> dict:
    """Shared front-matter path: extract PDF metadata, inject into the Markdown file.

    Returns the metadata dict that was injected (for logging/context). Raises only
    on extract_pdf_meta-level failures (injection itself is best-effort inside
    inject_metadata).
    """
    metadata = extract_pdf_meta(pdf_path)
    inject_metadata(md_file, metadata, lang=lang)
    return metadata
