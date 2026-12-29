"""EPUB generation using Pandoc.

Pipeline position: the LAST stage of the pdfs-to-epub pipeline. Upstream
modules (OCR/cleanup/metadata injection) produce a per-document Markdown
file; this module converts that Markdown into an EPUB3 file via Pandoc and
optionally validates the result with epubcheck.

Inputs: a Markdown file (already sanitized for OCR artifacts) and,
optionally, a cover image. Outputs: an EPUB3 file (written next to the
Markdown by default) plus a list of human-readable log messages.

Key guarantees:
  - The source .md is never mutated: a scratch copy is built from, and the
    copy is paragraphised for the EPUB (roadmap 52 — the .md keeps its line
    structure for LLM consumption; `pdfs_to_epub/epub_text.paragraphize`).
  - The build is skipped when a non-empty EPUB already exists and is newer
    than the Markdown (incremental rebuilds).
  - Transient Pandoc failures are retried with backoff; deterministic ones
    are not.
"""

import logging  # structured log lines for the build (CLI prints messages to stdout)
import re  # regex-based markdown/YAML front-matter cleaning
import shutil  # used to check whether epubcheck is on PATH
import subprocess  # run pandoc / epubcheck
import time  # backoff sleep between pandoc retries
from pathlib import Path  # path types for inputs/outputs

from .constants import PANDOC_TIMEOUT_S
from .epub_text import paragraphize  # line-structured md -> paragraph form (roadmap 52)
from .text_utils import clean_text  # strips OCR markup from metadata values
from .toc import chapterize  # demotes non-chapter headings so --split-level works

logger = logging.getLogger(__name__)


def sanitize_markdown(md_file: Path) -> bool:
    """Strip OCR-output constructs that Pandoc turns into epubcheck errors.

    Known-bad constructs (verified against a live OCR'd manual):
      - Empty page-anchor spans (`<span id="page-N-M"></span>` / self-closing):
        Pandoc embeds them in TOC anchors, producing spans with no text (RSC-005).
      - Images with an empty src (`![alt]()`): Pandoc emits `<img src="../">`,
        which epubcheck rejects as an unresolvable resource (RSC-007). The alt
        text is kept as italic text so nothing is lost.

    Returns True if the file was modified.
    """
    try:
        # Read with errors="replace" so malformed bytes don't abort the build.
        original = md_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        # Unreadable/empty file: nothing to sanitize; treat as no-op.
        logger.debug('ignored exception', exc_info=True)
        return False

    text = original

    # U+FFFE/U+FFFF: OCR output can carry them; XML 1.0 forbids both, so
    # pandoc embeds them and epubcheck fatals the EPUB (RSC-016, B32).
    text = text.replace("\ufffe", "").replace("\uffff", "")

    # Front matter written before the inject_metadata fix may carry junk.
    # Drop empty scalar keys and strip OCR markup from the title — a raw
    # HTML span or markdown link inside the title is rendered by pandoc as
    # an empty span in nav.xhtml and as a duplicate page-anchor id (RSC-005).
    text = re.sub(r'\A(---\n)(.*?)(---\n)', _clean_fm, text, flags=re.DOTALL)

    # Images with empty src: pandoc emits src="../" (RSC-007). Keep the alt text.
    text = re.sub(r'!\[([^\]]*)\]\(\s*\)', _empty_img, text)

    # Raw HTML <img> tags with no src attribute: pandoc passes them through
    # verbatim and epubcheck rejects them (RSC-005). Keep the alt text as italics.
    text = re.sub(r'<img\b[^>]*?/?>', _src_less_img, text, flags=re.IGNORECASE)

    # Page-anchor spans inside headings: pandoc embeds them in TOC anchors,
    # producing spans with no text (RSC-005). Move them to a standalone
    # HTML-block line before the heading; they still define the fragment id.
    out: list[str] = []
    for line in text.splitlines():
        m = re.match(r'^(\s*#{1,6}\s*)(.*)$', line)
        if m:
            hashes, rest = m.groups()
            ids = re.findall(r'<span id="(page-[^"]+)"', rest)
            if ids:
                # Remove the span tags (both self-closing and paired forms).
                rest = re.sub(r'<span id="page-[^"]+"(?:\s*/>|>\s*</span>)', '', rest).strip()
                span_line = "".join(f'<span id="{i}"></span>' for i in ids)
                # Separate the span line from surrounding content so pandoc treats it as a block.
                if out and out[-1].strip():
                    out.append("")
                out.append(span_line)
                out.append("")
                out.append(f"{hashes}{rest}")
                continue
        out.append(line)
    text = "\n".join(out)

    # Preserve the trailing newline if the original had one.
    if original.endswith("\n") and not text.endswith("\n"):
        text += "\n"

    if text == original:
        return False  # nothing changed — avoid a needless rewrite
    md_file.write_text(text, encoding="utf-8")  # mutate the scratch file in place
    logger.info("Sanitized markdown (%s)", md_file.name)
    return True


def make_epub(
    md_file: Path,
    epub_file: Path,
    use_resource_path: bool = True,
    toc_depth: int = 2,
    split_level: int = 1,
    strict_epub: bool = False,
    cover: Path | None = None,
) -> tuple[bool, list[str]]:
    """Convert a Markdown file to EPUB3 using Pandoc.

    Args:
        md_file: Path to the Markdown file.
        epub_file: Path where the EPUB file will be written.
        use_resource_path: Whether to include the image folder as a resource path.
        toc_depth: Maximum depth of the TOC (1 or 2).
        split_level: Maximum heading level to split chapters at.
        strict_epub: If True, epubcheck ERROR/FATAL lines make the build fail.
            Default False — epubcheck findings are logged as warnings.
        cover: Optional cover image (B3). Rendered next to the Markdown and
            embedded via Pandoc `cover-image` metadata (epub3; B15).

    Returns:
        Tuple of (success: bool, messages: list of log messages).
    """
    messages = []  # human-readable log lines, returned to callers for display

    # Guard: missing or empty source markdown — nothing to build.
    if not md_file.exists() or md_file.stat().st_size == 0:
        logger.error(f"[EPUB ✗] markdown missing/empty: {md_file}")
        messages.append(f"[EPUB ✗] markdown missing/empty: {md_file}")
        return False, messages

    # Skip if the EPUB already exists, is non-empty (a zero-byte file left
    # behind by a killed build must not be treated as done), and is not older
    # than the Markdown it was built from (a stale EPUB must be rebuilt).
    if (epub_file.exists() and epub_file.stat().st_size > 0
            and epub_file.stat().st_mtime > md_file.stat().st_mtime):
        # Fresh, non-empty EPUB newer than source: skip the expensive rebuild.
        logger.info(f"[EPUB SKIP] {epub_file.name}")
        messages.append(f"[EPUB SKIP] {epub_file.name}")
        return True, messages

    # Build on a temp copy so a failed/killed build never mutates the source
    # .md. The copy is paragraphised (roadmap 52): the source .md keeps its
    # line structure for LLM consumption, the EPUB gets real paragraphs.
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".md", dir=md_file.parent, delete=False
    ) as tmp:
        tmp.write(paragraphize(md_file.read_text(encoding="utf-8")))
        build_file = Path(tmp.name)
    try:
        build_file = _sanitize_and_chapterize(build_file)
        return _pandoc_build(build_file, epub_file, use_resource_path, toc_depth, split_level, strict_epub, cover, messages)
    finally:
        # Always remove the scratch file, even if the build fails or raises.
        try:
            build_file.unlink()
        except OSError:
            pass  # best-effort cleanup; a stray temp file is not fatal




def _classify_output(text: str) -> str:
    """Classify pandoc output as deterministic (never worth retrying) or transient."""
    t = text.lower()
    if "not found" in t or "not installed" in t or "invalid" in t or "usage" in t or ("cannot" in t and "resource" not in t):
        return "deterministic"
    return "transient"


def _append_output(messages: list, seen: set, text: str) -> None:
    """Append non-blank, non-duplicate lines of `text` to the messages list."""
    for line in text.strip().split("\n"):
        line = line.strip()
        if not line or line in seen:
            continue
        seen.add(line)
        messages.append(line)


def _empty_img(m: re.Match):
    """Keep the alt text of an empty-src image (pandoc emits src='../' — RSC-007)."""
    alt = m.group(1).strip()
    return f"*{alt}*" if alt else ""  # keep alt as italics; drop it entirely if blank


def _clean_title_line(line: str) -> str:
    """Strip OCR markup from the front-matter title value (HTML tags + markdown links)."""
    hm = re.match(r'^(title:)\s*(.*)$', line)
    if not hm:
        return line  # non-title lines pass through untouched
    v = clean_text(hm.group(2))
    if not v:
        return ""  # drop the title key entirely if it cleans to nothing
    return f"{hm.group(1)} {v}"


def _clean_fm(m: re.Match):
    """Drop empty scalar keys and strip OCR markup from the front-matter title."""
    header, body, footer = m.group(1), m.group(2), m.group(3)
    lines = [_clean_title_line(line) for line in body.splitlines() if line.strip()]
    lines = [line for line in lines if line]
    # Drop empty scalar keys (RSC-005) — but keep unknown keys intact.
    lines = [line for line in lines if not re.match(r'^(?:subject|author|creator|producer):\s*(?:""|\'\'|)\s*$', line)]
    return header + "\n".join(lines) + "\n" + footer


def _src_less_img(m: re.Match):
    tag = m.group(0)
    if re.search(r'\bsrc\s*=', tag):
        return tag  # has a src — leave it alone
    alt = re.search(r'\balt\s*=\s*"([^"]*)"', tag) or re.search(r"\balt\s*=\s*'([^']*)'", tag)
    a = alt.group(1).strip() if alt else ""
    return f"*{a}*" if a else ""


def _sanitize_and_chapterize(build_file: Path) -> Path:
    """Sanitize + chapterize a scratch markdown file in place; returns its path."""
    sanitize_markdown(build_file)  # strip OCR constructs pandoc would choke on
    md_text = build_file.read_text(encoding="utf-8")
    build_file.write_text(chapterize(md_text), encoding="utf-8")  # demote non-chapter headings
    return build_file


def _pandoc_build(md_file: Path, epub_file: Path, use_resource_path: bool, toc_depth: int, split_level: int, strict_epub: bool, cover: Path | None, messages: list):
    """Run pandoc on the scratch markdown file.

    Returns (success, messages). Side effects: appends log lines to `messages`.
    """

    # Build pandoc command
    cmd = [
        "pandoc",
        str(md_file),
        "--from=gfm",
        "--to=epub3",
        "--output", str(epub_file),
        "--toc",
        f"--toc-depth={toc_depth}",
        f"--split-level={split_level}",
    ]
    if cover is not None and Path(cover).exists():
        # B15: pandoc's EPUB writer keys off `cover-image` (not `cover`) —
        # the old key was silently ignored, so EPUBs shipped cover-less.
        cmd += ["--metadata", f"cover-image:{cover}"]
    if use_resource_path:
        # Let pandoc find images next to the Markdown
        cmd += ["--resource-path", str(md_file.parent)]

    logger.info(f"Pandoc: {' '.join(cmd)}")

    # Retry transient failures (e.g. disk full, temporary resource exhaustion)
    # with backoff. Deterministic failures (timeout, pandoc missing, invalid
    # input) are not retried.
    max_attempts = 3
    backoff_seconds = 5
    result = None
    seen: set[str] = set()  # dedupe identical stdout/stderr lines across attempts

    for attempt in range(1, max_attempts + 1):
        try:
            # B43 hardening: pandoc output can quote book content; replace
            # invalid bytes instead of raising on the strict decode.
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=PANDOC_TIMEOUT_S,  # 30 min timeout per EPUB
            )
            _append_output(messages, seen, result.stdout + result.stderr)

            if result.returncode == 0:
                break  # success — don't enter the retry path

            outcome = _classify_output(result.stdout + result.stderr)
            logger.error(f"pandoc exited with code {result.returncode} for {md_file.name} (attempt {attempt}/{max_attempts}): {outcome}")
            if outcome == "deterministic" or attempt >= max_attempts:
                return False, messages  # no useful retry left
            logger.info(f"Retrying pandoc in {backoff_seconds}s…")
            time.sleep(backoff_seconds)  # linear backoff, doubled each retry
            backoff_seconds *= 2
            continue
        except subprocess.TimeoutExpired:
            logger.error(f"pandoc timed out (1800s) for {md_file.name}")
            return False, messages
        except FileNotFoundError:
            logger.error("pandoc not found in PATH")
            messages.append("  [EPUB ✗] pandoc not found in PATH")
            return False, messages
        except Exception as e:
            logger.error(f"pandoc error for {md_file.name}: {e}")
            messages.append(f"  [EPUB ✗] pandoc error: {e}")
            return False, messages

    # Defensive: exhausted attempts without a successful run
    if result is None or result.returncode != 0:
        logger.error(f"pandoc failed after {max_attempts} attempts for {md_file.name}")
        return False, messages

    if not epub_file.exists():
        logger.error(f"EPUB file not generated: {epub_file}")
        return False, messages

    # Optionally validate with epubcheck. Epubcheck complaints are non-fatal
    # by default — surface them as warnings and ignore the outcome. With
    # strict_epub, ERROR/FATAL lines make the build fail loudly.
    epubcheck_errors: list[str] = []
    if result.returncode == 0 and shutil.which("epubcheck"):
        try:
            # B43 hardening: epubcheck output quotes the book's content;
            # replace invalid bytes instead of raising on the strict decode.
            ec = subprocess.run(
                ["epubcheck", str(epub_file)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
            for line in (ec.stdout + ec.stderr).splitlines():
                if line.strip():
                    logger.warning(f"epubcheck: {line}")
                    if strict_epub and re.search(r"\b(ERROR|FATAL)\b", line):
                        epubcheck_errors.append(line.strip())
        except Exception as e:
            logger.warning(f"epubcheck failed: {e}")  # validation is best-effort

    if strict_epub and epubcheck_errors:
        for msg in epubcheck_errors:
            messages.append(f"  [EPUB ✗] epubcheck: {msg}")
        logger.error(f"[EPUB ✗] epubcheck failed for {epub_file.name}")
        return False, messages

    logger.info(f"[EPUB ✓] {epub_file.name}")
    return True, messages


if __name__ == "__main__":
    import argparse
    import sys

    # CLI entry point: convert a Markdown file to EPUB
    parser = argparse.ArgumentParser(description="Convert Markdown to EPUB")
    parser.add_argument("md_file", type=Path, help="Input Markdown file")
    parser.add_argument("--output", type=Path, default=None, help="Output EPUB file")
    parser.add_argument("--toc-depth", type=int, default=2, help="TOC depth")
    parser.add_argument("--split-level", type=int, default=1, help="Split chapter level")
    parser.add_argument("--strict-epub", action="store_true", help="Fail if epubcheck reports ERROR/FATAL")
    parser.add_argument("--cover", type=Path, default=None, help="Cover image (epub3)")

    args = parser.parse_args()

    from .validation import check_int_range, resolve_existing_file
    try:
        # Validate numeric ranges and that input/cover files exist before building.
        args.toc_depth = check_int_range(args.toc_depth, 0, 9, "toc-depth")
        args.split_level = check_int_range(args.split_level, 0, 9, "split-level")
        md_file = resolve_existing_file(args.md_file, "md_file")
        if args.output is not None:
            args.output = args.output.expanduser()
        if args.cover is not None:
            args.cover = resolve_existing_file(args.cover, "cover")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)  # CLI usage error exit code

    # Default output: same folder as the input, .epub extension
    epub_file = (
        args.output.resolve()
        if args.output
        else (md_file.parent / f"{md_file.stem}.epub")
    )

    success, messages = make_epub(md_file, epub_file, use_resource_path=True, strict_epub=args.strict_epub, cover=args.cover)

    print("\n".join(messages))
    sys.exit(0 if success else 1)  # 0 on success, 1 on build failure
