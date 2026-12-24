"""PDF metadata extraction using pypdfium2."""

import json
import logging
import re
from datetime import date
from pathlib import Path

import yaml
from pypdfium2 import PdfDocument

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
        doc = PdfDocument(pdf_path)
        meta = doc.get_metadata_dict() or {}
        doc.close()

        # Keep only the keys we care about, lowercased
        for key in ("Title", "Author", "Subject", "Creator", "Subject", "Producer"):
            if meta.get(key):
                metadata[key.lower()] = meta[key]
    except Exception as e:
        # Metadata extraction is best-effort; log and continue with empty dict
        logger.warning("Could not extract metadata from %s: %s", pdf_path, e)

    return metadata


def parse_pdf_date(meta: dict) -> str:
    """Return an ISO date from PDF metadata (CreationDate/ModDate), else ''."""
    for key in ("creationdate", "moddate"):
        v = meta.get(key)
        if v:
            m = re.match(r"D:(\d{4})(\d{2})(\d{2})", str(v))
            if m:
                return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return ""


def front_matter_for(pdf_path: Path, metadata: dict | None = None) -> dict:
    """Build the YAML front-matter dict for a PDF (shared by inject_metadata
    and the standalone extract_pdf_meta helper).

    Title fallback: PDF metadata title → filename stem → "Untitled".
    Date: CreationDate/ModDate when parseable, else today.
    """
    pdf_path = Path(pdf_path)
    if metadata is None:
        metadata = extract_pdf_meta(pdf_path)
    stem = pdf_path.stem
    title = metadata.get("title") or stem.replace("_", " ").replace("-", " ") or "Untitled"
    title = _clean_text(title)
    front = {"title": title, "lang": "en"}
    front["date"] = parse_pdf_date(metadata) or date.today().isoformat()
    for key in ("author", "subject", "creator"):
        value = metadata.get(key)
        if value and str(value).strip():
            v = _clean_text(value)
            if v:
                front[key] = v
    return front


def _clean_text(value: str) -> str:
    """Strip raw OCR markup from a metadata string.

    PDFs with OCR'd titles carry HTML spans and markdown links — both are
    invalid inside YAML front matter (Pandoc embeds the title into nav.xhtml
    and the document <h1>, where unquoted HTML/links either vanish or produce
    epubcheck errors). Keep only the plain text.
    """
    s = re.sub(r"<[^>]+>", "", str(value))          # HTML tags → drop
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)  # [text](url) → text
    return s.strip()


def _first_heading(md_file: Path) -> str:
    """Return the text of the first Markdown heading in the file, or ""."""
    try:
        for line in md_file.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*#{1,6}\s+(.*)", line)
            if m:
                return m.group(1).strip()
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return ""


def inject_metadata(md_file: Path, metadata: dict) -> None:
    """Write YAML front matter to the Markdown file.

    Title fallback chain: PDF metadata title → first heading in the Markdown
    → filename stem → "Untitled".

    Args:
        md_file: Path to the Markdown file to write front matter to.
        metadata: Dictionary of metadata to inject.
    """
    # Build the front matter dict; fall back through heading → filename → "Untitled"
    title = metadata.get("title") or _first_heading(md_file) or md_file.stem or "Untitled"
    title = _clean_text(title)
    front_matter = {
        "title": title,
        "lang": "en",
        "date": date.today().isoformat(),
    }
    # Only emit fields with non-empty values — empty subject/author/creator
    # produce dc:subject elements that epubcheck rejects (RSC-005).
    for key in ("author", "subject", "creator"):
        value = metadata.get(key)
        if value and str(value).strip():
            value = _clean_text(value)
            if value:
                front_matter[key] = value
    header = "---\n" + yaml.safe_dump(front_matter, allow_unicode=True) + "---\n\n"

    # Sidecar next to the Markdown (kept for compatibility)
    (md_file.parent / "meta.json").write_text(json.dumps(metadata), encoding="utf-8")

    existing = md_file.read_text(encoding="utf-8", errors="replace") if md_file.exists() else ""
    # Strip XML-invalid control characters so Pandoc/epubcheck don't fail
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", existing)
    if cleaned != existing:
        md_file.write_text(cleaned, encoding="utf-8")
    if existing.lstrip().startswith("---"):
        # Already has front matter; leave content untouched
        return
    md_file.write_text(header + cleaned, encoding="utf-8")


if __name__ == "__main__":
    import sys

    # CLI entry point: print the extracted metadata as JSON
    pdf = sys.argv[1] if len(sys.argv) > 1 else "sample.pdf"
    result = extract_pdf_meta(Path(pdf))
    print(json.dumps(result))
