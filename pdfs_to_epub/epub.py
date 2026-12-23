"""EPUB generation using Pandoc."""

import subprocess
import logging
import shutil
import time
from pathlib import Path


logger = logging.getLogger(__name__)


def make_epub(
    md_file: Path,
    epub_file: Path,
    use_resource_path: bool = True,
    toc_depth: int = 2,
    split_level: int = 1,
) -> tuple[bool, list[str]]:
    """Convert a Markdown file to EPUB3 using Pandoc.

    Args:
        md_file: Path to the Markdown file.
        epub_file: Path where the EPUB file will be written.
        use_resource_path: Whether to include the image folder as a resource path.
        toc_depth: Maximum depth of the TOC (1 or 2).
        split_level: Maximum heading level to split chapters at.

    Returns:
        Tuple of (success: bool, messages: list of log messages).
    """
    messages = []

    # Skip if the EPUB already exists
    if epub_file.exists():
        logger.info(f"[EPUB SKIP] {epub_file.name}")
        messages.append(f"[EPUB SKIP] {epub_file.name}")
        return True, messages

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
    if use_resource_path:
        # Let pandoc find images next to the Markdown
        cmd += ["--resource-path", str(md_file.parent)]

    logger.info(f"Pandoc: {' '.join(cmd)}")

    # Retry transient failures (e.g. disk full, temporary resource exhaustion)
    # with backoff. Deterministic failures (timeout, pandoc missing) are not retried.
    max_attempts = 3
    backoff_seconds = 5
    result = None
    for attempt in range(1, max_attempts + 1):
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=1800,  # 30 min timeout per EPUB
            )
            messages.extend((result.stdout + result.stderr).strip().split("\n"))

            if result.returncode == 0:
                break

            logger.error(f"pandoc exited with code {result.returncode} for {md_file.name} (attempt {attempt}/{max_attempts})")
            if attempt < max_attempts:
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

    # Optionally validate with epubcheck (warnings are tolerated).
    # NOTE: epubcheck may report RSC-012 fragment-identifier warnings (toc.ncx / nav.xhtml).
    # These are non-fatal and can be ignored — they do not affect EPUB readability.
    if result.returncode == 0 and shutil.which("epubcheck"):
        try:
            result = subprocess.run(
                ["epubcheck", str(epub_file)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            # Surface epubcheck errors in the messages so the GUI/CLI can show them.
            # epubcheck writes ERROR/WARNING lines to stderr (stdout only has the summary).
            for line in (result.stdout + result.stderr).splitlines():
                upper = line.upper()
                if upper.startswith("ERROR") or upper.startswith("FATAL"):
                    logger.warning(f"epubcheck error: {line}")
                    messages.append(f"  [EPUB ⚠] epubcheck error: {line}")
                elif upper.startswith("WARNING"):
                    logger.debug(f"epubcheck warning: {line}")
            if result.returncode != 0:
                logger.warning(f"epubcheck reported errors for {epub_file.name}")
        except Exception as e:
            logger.debug(f"epubcheck failed: {e}")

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

    args = parser.parse_args()

    md_file = args.md_file.resolve()
    epub_file = (
        args.output.resolve()
        if args.output
        else (md_file.parent / f"{md_file.stem}.epub")
    )

    success, messages = make_epub(md_file, epub_file, use_resource_path=True)

    print("\n".join(messages))
    sys.exit(0 if success else 1)
