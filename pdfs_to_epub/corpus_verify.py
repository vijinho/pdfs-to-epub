"""Corpus verifier — read-only post-run QA audit over converted EPUBs (roadmap 58).

Purpose:
    The quality chain scores the conversion as it runs (items 45/46/47 on the
    roadmap-55 harness) and strict-epub validates at build time — but neither
    audits the finished deliverable after the fact. This module re-audits
    every EPUB in a directory, automating the JHR refresh verify pattern
    (docs/history.md Ch 8): the old magazine EPUBs carried the Calibre add
    date on the title page instead of the issue's own date, and the refresh
    only became honest once every deliverable was checked against the truth.

Checks (per book, all best-effort — one bad file never stops the audit):
    - epubcheck strict: ERROR/FATAL lines become findings; an absent binary
      records "unavailable" and skips (the machine without epubcheck still
      gets every other check).
    - date match: the first spine document's (title page) full ISO dates must
      match the curated OPF ``dc:date``; undecidable (either side dateless)
      yields no finding. Year-only mentions are ignored — full dates only.
    - literal emphasis residue: ``*word*`` pairs left as plain text in the
      EPUB (pandoc would have rendered them as <em>/<strong>).
    - artifact scan: U+FFFD replacement characters, page-span anchors
      (``<span id="page-N-M">``) leaked into headings, and unclosed/malformed
      tags (strict XML parse of each content document).
    - image integrity: every ``<img src>`` reference must resolve to a file
      inside the EPUB (relative to the document, then the archive root).

Usage::

    >>> from pathlib import Path
    >>> record = verify_epub(Path("book.epub"))   # {"epub", "book", "findings", "checks"}
    >>> summary = audit_corpus(Path("output"))    # walks *.epub, writes .corpus-verify.jsonl

Exit codes for triage (the CLI maps these): 0 clean, 1 findings present,
2 usage/audit error (bad directory, no EPUBs found). Nothing here writes to
the audited tree except the aggregate JSONL (``.corpus-verify.jsonl`` beside
the audit root, matching the hidden-file convention of ``.progress.json``).
"""

from __future__ import annotations

import json
import logging
import posixpath
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

#: Triage exit codes — 0 clean, 1 findings present, 2 usage/audit error.
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

#: epubcheck subprocess timeout (matches the build-time validation, epub.py).
EPUBCHECK_TIMEOUT = 60

#: Full ISO dates (YYYY-MM-DD) — the date-match check compares these only;
#: year-only mentions are undecidable noise and are ignored.
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")

#: Literal emphasis residue — ``*word...`` pairs left as plain text in the
#: EPUB (pandoc renders real markdown emphasis; residue means raw-source leak).
_LITERAL_EMPHASIS_RE = re.compile(r"\*[A-Za-z0-9][^*\n]*\*")

#: Page-span anchors produced by the layout pipeline (empty, self-closing).
_PAGE_SPAN_RE = re.compile(r"<span\b[^>]*\bid=\"page-", re.IGNORECASE)
#: Heading elements — a page-span anchor inside one is a leak (sanitize moves
#: them out of headings; a survivor here means the anchor leaked).
_HEADING_RE = re.compile(r"<h[1-6]\b[^>]*>.*?</h[1-6]>", re.IGNORECASE | re.DOTALL)

#: ``<img src="...">`` references in the xhtml content documents.
_IMG_SRC_RE = re.compile(r"<img\b[^>]*\bsrc=\"([^\"]+)\"", re.IGNORECASE)

#: Content-document extensions audited (pandoc emits xhtml; htm(l) tolerated).
_DOC_SUFFIXES = (".xhtml", ".html", ".htm")

#: OPF namespaces for the date/spine reads (stdlib ET — no new dependency).
_OPF_NS = {"opf": "http://www.idpf.org/2007/opf",
           "dc": "http://purl.org/dc/elements/1.1/"}


def _text_only(text: str) -> str:
    """Strip tags from a document (best-effort regex — heuristic checks only).

    Attribute values containing '>' would split early, but every consumer here
    is a residue heuristic, never a fidelity claim — the strict XML parse in
    ``_scan_document`` owns well-formedness.
    """
    return re.sub(r"<[^>]+>", " ", text)


def _resolve_in_zip(target: str, names: list[str]) -> str | None:
    """Resolve an archive-relative path to a zip entry name, or None.

    Exact match wins; otherwise any entry whose name ends with ``/<target>``
    matches (handles a document referencing images across a directory
    boundary, e.g. the OPF directory vs the archive root).
    """
    target = posixpath.normpath(target)
    if target in names:
        return target
    suffix = "/" + target
    return next((n for n in names if n.endswith(suffix)), None)


def _read_opf(zf: zipfile.ZipFile) -> tuple[str, ET.Element | None]:
    """Return the OPF's entry name and parsed root; ("", None) when absent.

    Best-effort: an unparseable OPF yields the name with a None root — the
    date/spine checks go undecidable while the content checks still run.
    """
    opf_name = next((n for n in zf.namelist() if n.endswith(".opf")), None)
    if opf_name is None:
        return "", None
    try:
        return opf_name, ET.fromstring(zf.read(opf_name).decode("utf-8", errors="replace"))
    except ET.ParseError:
        return opf_name, None


def _opf_date(opf_root: ET.Element) -> str | None:
    """The curated publication date (dc:date) from the OPF, or None."""
    node = opf_root.find(".//dc:date", _OPF_NS)
    if node is None or not node.text:
        return None
    m = _ISO_DATE_RE.search(node.text)
    return m.group(0) if m else None


def _first_spine_href(opf_root: ET.Element) -> str | None:
    """href of the first spine item — the title-page/front document."""
    spine = opf_root.find("opf:spine", _OPF_NS)
    if spine is None:
        return None
    refs = spine.findall("opf:itemref", _OPF_NS)
    if not refs:
        return None
    idref = refs[0].get("idref")
    if not idref:
        return None
    for item in opf_root.findall("opf:manifest/opf:item", _OPF_NS):
        if item.get("id") == idref:
            return item.get("href")
    return None


def _check_date_match(opf_name: str, opf_root: ET.Element | None,
                      zf: zipfile.ZipFile, findings: list[dict]) -> None:
    """Title-page date vs the curated date (the JHR refresh audit, automated).

    Compares full ISO dates on the first spine document against the OPF's
    ``dc:date``: the JHR failure mode was a title page carrying the add date
    instead of the issue's own. Undecidable — no OPF, no curated date, no
    spine, no readable title document, or no date on the title page — yields
    no finding (best-effort, never a hard gate).
    """
    if opf_root is None:
        return
    curated = _opf_date(opf_root)
    href = _first_spine_href(opf_root)
    if not curated or not href:
        return
    base = posixpath.dirname(opf_name)
    target = posixpath.join(base, href) if base else href
    doc_name = _resolve_in_zip(target, zf.namelist())
    if doc_name is None:
        return
    dates = _ISO_DATE_RE.findall(_text_only(zf.read(doc_name).decode("utf-8", errors="replace")))
    mismatches = [d for d in dates if d != curated]
    if mismatches:
        findings.append({
            "check": "date-match",
            "detail": f"{doc_name} carries {', '.join(sorted(set(mismatches)))} "
                      f"vs curated {curated}",
            "count": len(mismatches),
        })


def _scan_document(name: str, text: str, zip_names: list[str],
                   findings: list[dict]) -> None:
    """Run the text-level artifact checks over one content document.

    U+FFFD damage, literal emphasis residue, page-span anchors leaked into
    headings, malformed/unclosed tags (strict XML parse), and image references
    that do not resolve inside the archive. Each check appends findings; none
    raises (a document that cannot be parsed is itself the finding).
    """
    fffd = text.count("\ufffd")
    if fffd:
        findings.append({"check": "fffd",
                         "detail": f"{name}: {fffd} U+FFFD replacement characters",
                         "count": fffd})

    residue = _LITERAL_EMPHASIS_RE.findall(_text_only(text))
    if residue:
        findings.append({"check": "literal-emphasis",
                         "detail": f"{name}: {len(residue)} literal *...* pairs in text",
                         "count": len(residue)})

    leaked = sum(1 for h in _HEADING_RE.findall(text) if _PAGE_SPAN_RE.search(h))
    if leaked:
        findings.append({"check": "page-span-leak",
                         "detail": f"{name}: page-span anchor inside {leaked} heading(s)",
                         "count": leaked})

    try:
        ET.fromstring(text)
    except ET.ParseError as e:
        findings.append({"check": "malformed",
                         "detail": f"{name}: XML parse error — {e}"})

    doc_dir = posixpath.dirname(name)
    for src in _IMG_SRC_RE.findall(text):
        if not src or src.startswith(("http://", "https://", "data:")):
            continue  # external or inline resources — nothing on disk to check
        target = posixpath.join(doc_dir, src) if doc_dir else src
        if _resolve_in_zip(target, zip_names) is None:
            findings.append({"check": "missing-image",
                             "detail": f"{name}: image '{src}' not found in the EPUB"})


def _check_epubcheck(epub: Path, findings: list[dict], checks: dict) -> None:
    """epubcheck strict: ERROR/FATAL lines are findings; absent binary skips.

    Mirrors the build-time validation (epub.py): argv-list subprocess,
    ``errors="replace"`` (B43 — epubcheck output quotes the book's content),
    explicit timeout. A failing run records "error" and moves on — the other
    checks still apply.
    """
    if shutil.which("epubcheck") is None:
        checks["epubcheck"] = "unavailable"
        return
    try:
        proc = subprocess.run(
            ["epubcheck", str(epub)],
            capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            timeout=EPUBCHECK_TIMEOUT,
        )
    except Exception as e:
        checks["epubcheck"] = f"error: {e}"
        return
    bad = [ln.strip() for ln in (proc.stdout + proc.stderr).splitlines()
           if re.search(r"\b(ERROR|FATAL)\b", ln)]
    checks["epubcheck"] = "errors" if bad else "ok"
    for ln in bad:
        # Detail is truncated: the JSONL stays triage-sized, not book-sized.
        findings.append({"check": "epubcheck", "detail": ln[:300]})


def verify_epub(epub: Path) -> dict:
    """Audit one EPUB; returns its record. Never raises — a corrupt zip is a finding.

    Record shape::

        {"epub": "<path>", "book": "<stem>",
         "findings": [{"check": str, "detail": str, "count"?: int}, ...],
         "checks": {"epubcheck": "ok"|"errors"|"unavailable"|"error: ..."}}

    Findings are advisory (triage input), never gates: the audit writes
    nothing to the audited tree.
    """
    epub = Path(epub)
    record: dict = {"epub": str(epub), "book": epub.stem, "findings": [], "checks": {}}
    findings: list[dict] = record["findings"]
    _check_epubcheck(epub, findings, record["checks"])
    try:
        with zipfile.ZipFile(epub) as zf:
            names = zf.namelist()
            opf_name, opf_root = _read_opf(zf)
            _check_date_match(opf_name, opf_root, zf, findings)
            for name in sorted(n for n in names if n.endswith(_DOC_SUFFIXES)):
                _scan_document(name, zf.read(name).decode("utf-8", errors="replace"),
                               names, findings)
    except zipfile.BadZipFile:
        findings.append({"check": "zip", "detail": "unreadable (not a zip / corrupt)"})
    except OSError as e:
        findings.append({"check": "zip", "detail": f"unreadable — {e}"})
    record["checks"]["zip"] = "unreadable" if any(f["check"] == "zip" for f in findings) else "ok"
    return record


def audit_corpus(root: Path, jsonl_path: Path | None = None) -> dict:
    """Audit every EPUB under ``root``; write the aggregate JSONL; return the summary.

    Walks ``*.epub`` recursively (sorted — deterministic output), verifies each
    book (best-effort: ``verify_epub`` never raises, so one bad file never
    stops the audit), and writes one JSON record per line to ``jsonl_path``
    (default ``<root>/.corpus-verify.jsonl`` — hidden, beside the audit root).
    Raises ``ValueError`` when ``root`` is not a directory (the CLI maps that
    to exit 2). Summary::

        {"root", "audited", "clean", "with_findings", "findings_total",
         "flagged": [{"epub", "book", "findings"}...], "jsonl"}
    """
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"'{root}' is not a directory")
    epubs = sorted(root.rglob("*.epub"))
    records = [verify_epub(e) for e in epubs]
    if jsonl_path is None:
        jsonl_path = root / ".corpus-verify.jsonl"
    jsonl_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records),
        encoding="utf-8")
    flagged = [{"epub": r["epub"], "book": r["book"], "findings": len(r["findings"])}
               for r in records if r["findings"]]
    return {
        "root": str(root),
        "audited": len(records),
        "clean": len(records) - len(flagged),
        "with_findings": len(flagged),
        "findings_total": sum(len(r["findings"]) for r in records),
        "flagged": flagged,
        "jsonl": str(jsonl_path),
    }


def exit_code_for(summary: dict) -> int:
    """Triage exit code for an audit summary: 1 when any findings, else 0.

    An empty corpus (``audited == 0``) is the CLI's usage error (exit 2) —
    this helper only distinguishes clean from findings.
    """
    return EXIT_FINDINGS if summary["findings_total"] else EXIT_CLEAN