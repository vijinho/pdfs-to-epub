#!/usr/bin/env python3
"""Extract PDF metadata and print YAML front matter.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
"""
import sys
import os
import re
from datetime import datetime

def main():
    # The PDF path is the only required argument
    pdf = sys.argv[1]
    meta = {}
    try:
        # Try to read the PDF's metadata dictionary via pypdfium2 (fast C parser)
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(pdf)
        d = doc.get_metadata_dict() or {}
        # Keep only non-empty values
        meta = {k: v for k, v in d.items() if v}
        doc.close()
    except Exception:
        # Metadata extraction is best-effort; fall back to empty dict
        meta = {}

    base = os.path.basename(pdf)
    stem = os.path.splitext(base)[0]
    # Title: from metadata, or derive from the filename (underscores/hyphens -> spaces)
    title = meta.get('Title') or stem.replace('_', ' ').replace('-', ' ')
    author = meta.get('Author') or ''
    subject = meta.get('Subject') or ''
    creator = meta.get('Creator') or ''
    date = ''
    # Prefer CreationDate, then ModDate; parse the PDF date format "D:YYYYMMDD..."
    for key in ('CreationDate', 'ModDate'):
        v = meta.get(key)
        if v:
            m = re.match(r'D:(\d{4})(\d{2})(\d{2})', v)
            if m:
                date = f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
                break
    # Fall back to today's date if no parseable date was found
    if not date:
        date = datetime.now().strftime('%Y-%m-%d')

    def q(s):
        # Quote a string for YAML, escaping embedded double quotes
        s = str(s).replace('"', '\\"')
        return f'"{s}"'

    # Emit the YAML front matter block (--- delimited)
    print('---')
    print(f'title: {q(title)}')
    if author:
        print(f'author: {q(author)}')
    if subject:
        print(f'subject: {q(subject)}')
    if creator:
        print(f'creator: {q(creator)}')
    print('lang: en')
    print(f'date: "{date}"')
    print('---')

if __name__ == '__main__':
    main()
