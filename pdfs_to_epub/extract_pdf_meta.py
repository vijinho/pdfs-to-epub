#!/usr/bin/env python3
"""Extract PDF metadata and print YAML front matter.

Thin shim over pdfs_to_epub.metadata — single implementation of the
extraction logic; this script only formats it as YAML on stdout.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
"""
import sys

import yaml

from pdfs_to_epub.metadata import front_matter_for, parse_pdf_arg


def main() -> None:
    """CLI: print the PDF metadata as YAML front matter on stdout."""
    # Shared argument preamble — metadata.parse_pdf_arg is the one owner
    # (cohesion pass step 16 / A9); usage text stays this entry point's.
    pdf = parse_pdf_arg(sys.argv, "Usage: extract_pdf_meta.py <pdf>")
    front = front_matter_for(pdf)
    print("---")
    print(yaml.safe_dump(front, allow_unicode=True).rstrip())
    print("---")


if __name__ == "__main__":
    main()
