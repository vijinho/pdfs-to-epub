---
name: pdfs-to-epub-repair
description: Repair converted books with the pdfs-to-epub repair modes — on-demand Markdown repair, post-hoc EPUB repair, rebuild-from-Markdown, repairability triage, and the reprocessing queue. Use when the user asks to fix, repair, rebuild, or re-check already-converted Markdown or EPUBs, or to triage damaged books.
license: MIT
---

# Repair converted books

The repair modes operate on already-converted output; the conversion
pipeline sanitises its scratch copy before pandoc, but post-hoc repair is
always an explicit request — never silent.

## Modes

```bash
pdfs-to-epub --fix-markdown [PATH]   # repair the Markdown deliverables
pdfs-to-epub --fix-epub [PATH]       # repair the built EPUBs (content,
                                     # container.xml/OPF manifest/spine,
                                     # EPUB3 nav)
pdfs-to-epub --fix-epub --rebuild    # rebuild EPUBs from the source
                                     # Markdown beside them
```

- `--fix-markdown` and `--fix-epub` are mutually exclusive — passing both
  is a conflict error (exit 2, B92).
- Backups are on by default (`.bak` via `--backup[=EXT]`); `--no-backup`
  disables; an existing backup wins on collision.
- `--rebuild` rebuilds each EPUB from its source Markdown; without a source
  it patches in place. The structural doctor (container/OPF/nav
  reconciliation) runs on the patched path; pandoc re-derives structure on
  the rebuild path.
- `--dry-run` prints a repairs-by-category table without writing; `--json`
  emits the machine-readable summary.

## What repair fixes (fidelity only — words never change)

- Markdown: math-tag conversion, emphasis escaping, unclosed
  block/formatting tags (quote-aware balance gate with a document-wide
  balance guard), OCR garbage classes.
- EPUB: entity-safe structural repair (OPF manifest↔spine, EPUB3 nav),
  dangling nav entries — fragment-only (`#…`) and empty hrefs are
  same-document references, never dropped — XHTML well-formedness.

## Triage and the reprocessing queue

- Every repaired file carries a repairability verdict: clean / repaired /
  partial / needs-reconversion / undecidable.
- needs-reconversion verdicts append to the reprocessing queue beside the
  repair root; the queue consumer re-converts flagged books (see the
  pdfs-to-epub-convert skill).

## Canonical detail

- Repair engines + structural passes: docs/dev/design.md (the repair entries).
- User-facing repair workflow: docs/user/user-guide.md.
- Re-converting flagged books: the pdfs-to-epub-convert skill.