"""EPUB generation using Pandoc."""

import logging
import re
import shutil
import subprocess
import time
from pathlib import Path

from .text_utils import clean_text
from .toc import chapterize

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
        original = md_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return False

    def _empty_img(m):
        """Keep the alt text of an empty-src image (pandoc emits src='../' — RSC-007)."""
        alt = m.group(1).strip()
        return f"*{alt}*" if alt else ""

    text = original

    # Front matter written before the inject_metadata fix may carry junk.
    # Drop empty scalar keys and strip OCR markup from the title — a raw
    # HTML span or markdown link inside the title is rendered by pandoc as
    # an empty span in nav.xhtml and as a duplicate page-anchor id (RSC-005).
    def _clean_fm(m):
        """Drop empty scalar keys and strip OCR markup from the front-matter title."""
        header, body, footer = m.group(1), m.group(2), m.group(3)

        def _clean_title(line):
            """Strip OCR markup from the front-matter title value (HTML tags + markdown links)."""
            hm = re.match(r'^(title:)\s*(.*)$', line)
            if not hm:
                return line
            v = clean_text(hm.group(2))
            if not v:
                return ""
            return f"{hm.group(1)} {v}"

        lines = [_clean_title(line) for line in body.splitlines() if line.strip()]
        lines = [line for line in lines if line]
        # Drop empty scalar keys (RSC-005) — but keep unknown keys intact.
        lines = [line for line in lines if not re.match(r'^(?:subject|author|creator|producer):\s*(?:""|\'\'|)\s*$', line)]
        return header + "\n".join(lines) + "\n" + footer

    text = re.sub(r'\A(---\n)(.*?)(---\n)', _clean_fm, text, flags=re.DOTALL)

    # Images with empty src: pandoc emits src="../" (RSC-007). Keep the alt text.
    text = re.sub(r'!\[([^\]]*)\]\(\s*\)', _empty_img, text)

    # Page-anchor spans inside headings: pandoc embeds them in TOC anchors,
    # producing spans with no text (RSC-005). Move them to a standalone
    # HTML-block line before the heading; they still define the fragment id.
    out = []
    for line in text.splitlines():
        m = re.match(r'^(\s*#{1,6}\s*)(.*)$', line)
        if m:
            hashes, rest = m.groups()
            ids = re.findall(r'<span id="(page-[^"]+)"', rest)
            if ids:
                rest = re.sub(r'<span id="page-[^"]+"(?:\s*/>|>\s*</span>)', '', rest).strip()
                span_line = "".join(f'<span id="{i}"></span>' for i in ids)
                if out and out[-1].strip():
                    out.append("")
                out.append(span_line)
                out.append("")
                out.append(f"{hashes}{rest}")
                continue
        out.append(line)
    text = "\n".join(out)
    if original.endswith("\n") and not text.endswith("\n"):
        text += "\n"

    if text == original:
        return False
    md_file.write_text(text, encoding="utf-8")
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
            added as Pandoc `cover` metadata (epub3).

    Returns:
        Tuple of (success: bool, messages: list of log messages).
    """
    messages = []

    # Skip if the EPUB already exists (and is non-empty — a zero-byte file
    # left behind by a killed build must not be treated as done)
    if epub_file.exists() and epub_file.stat().st_size > 0:
        logger.info(f"[EPUB SKIP] {epub_file.name}")
        messages.append(f"[EPUB SKIP] {epub_file.name}")
        return True, messages

    # Build on a temp copy so a failed/killed build never mutates the source .md
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".md", dir=md_file.parent, delete=False
    ) as tmp:
        tmp.write(md_file.read_text(encoding="utf-8"))
        build_file = Path(tmp.name)
    try:
        build_file = _sanitize_and_chapterize(build_file)
        return _pandoc_build(build_file, epub_file, use_resource_path, toc_depth, split_level, strict_epub, cover, messages)
    finally:
        try:
            build_file.unlink()
        except OSError:
            pass


def _sanitize_and_chapterize(build_file):
    """Sanitize + chapterize a scratch markdown file in place; returns its path."""
    sanitize_markdown(build_file)
    md_text = build_file.read_text(encoding="utf-8")
    build_file.write_text(chapterize(md_text), encoding="utf-8")
    return build_file


def _pandoc_build(md_file, epub_file, use_resource_path, toc_depth, split_level, strict_epub, cover, messages):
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
        # B3: pandoc emits the cover image as the epub3 cover page
        cmd += ["--metadata", f"cover:{cover}"]
    if use_resource_path:
        # Let pandoc find images next to the Markdown
        cmd += ["--resource-path", str(md_file.parent)]

    logger.info(f"Pandoc: {' '.join(cmd)}")

    # Retry transient failures (e.g. disk full, temporary resource exhaustion)
    # with backoff. Deterministic failures (timeout, pandoc missing, invalid
    # input) are not retried.
    def _classify(text):
        """Classify a line: image, heading, page-anchor, text (for the heading-fix pass)."""
        t = text.lower()
        if "not found" in t or "not installed" in t or "invalid" in t or "usage" in t or ("cannot" in t and "resource" not in t):
            return "deterministic"
        return "transient"

    max_attempts = 3
    backoff_seconds = 5
    result = None
    seen = set()

    def _add_output(text):
        """Append the epub-resource-path include lines to the document body."""
        for line in text.strip().split("\n"):
            line = line.strip()
            if not line or line in seen:
                continue
            seen.add(line)
            messages.append(line)

    for attempt in range(1, max_attempts + 1):
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=1800,  # 30 min timeout per EPUB
            )
            _add_output(result.stdout + result.stderr)

            if result.returncode == 0:
                break

            outcome = _classify(result.stdout + result.stderr)
            logger.error(f"pandoc exited with code {result.returncode} for {md_file.name} (attempt {attempt}/{max_attempts}): {outcome}")
            if outcome == "deterministic" or attempt >= max_attempts:
                return False, messages
            logger.info(f"Retrying pandoc in {backoff_seconds}s…")
            time.sleep(backoff_seconds)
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
            ec = subprocess.run(
                ["epubcheck", str(epub_file)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            for line in (ec.stdout + ec.stderr).splitlines():
                if line.strip():
                    logger.warning(f"epubcheck: {line}")
                    if strict_epub and re.search(r"\b(ERROR|FATAL)\b", line):
                        epubcheck_errors.append(line.strip())
        except Exception as e:
            logger.warning(f"epubcheck failed: {e}")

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

    md_file = args.md_file.resolve()
    epub_file = (
        args.output.resolve()
        if args.output
        else (md_file.parent / f"{md_file.stem}.epub")
    )

    success, messages = make_epub(md_file, epub_file, use_resource_path=True, strict_epub=args.strict_epub, cover=args.cover)

    print("\n".join(messages))
    sys.exit(0 if success else 1)
