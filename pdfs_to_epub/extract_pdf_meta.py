#!/usr/bin/env python3
"""Extract PDF metadata and print YAML front matter.

Thin shim over pdfs_to_epub.metadata — single implementation of the
extraction logic; this script only formats it as YAML on stdout.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
"""
import sys
from pathlib import Path

import yaml

from pdfs_to_epub.metadata import front_matter_for


def main():
    """CLI: print the PDF metadata as JSON on stdout."""
    if len(sys.argv) < 2:
        print("Usage: extract_pdf_meta.py <pdf>", file=sys.stderr)
        sys.exit(2)
    pdf = Path(sys.argv[1]).expanduser()
    if not pdf.is_file():
        print(f"Error: {pdf} is not a file", file=sys.stderr)
        sys.exit(2)
    front = front_matter_for(pdf)
    print("---")
    print(yaml.safe_dump(front, allow_unicode=True).rstrip())
    print("---")


if __name__ == "__main__":
    main()
