#!/usr/bin/env python3
"""Extract PDF metadata and print YAML front matter.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
"""
import sys
import os
import re
from datetime import datetime

def main():
    pdf = sys.argv[1]
    meta = {}
    try:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(pdf)
        d = doc.get_metadata_dict() or {}
        meta = {k: v for k, v in d.items() if v}
        doc.close()
    except Exception:
        meta = {}

    base = os.path.basename(pdf)
    stem = os.path.splitext(base)[0]
    title = meta.get('Title') or stem.replace('_', ' ').replace('-', ' ')
    author = meta.get('Author') or ''
    subject = meta.get('Subject') or ''
    creator = meta.get('Creator') or ''
    date = ''
    for key in ('CreationDate', 'ModDate'):
        v = meta.get(key)
        if v:
            m = re.match(r'D:(\d{4})(\d{2})(\d{2})', v)
            if m:
                date = f'{m.group(1)}-{m.group(2)}-{m.group(3)}'
                break
    if not date:
        date = datetime.now().strftime('%Y-%m-%d')

    def q(s):
        s = str(s).replace('"', '\\"')
        return f'"{s}"'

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
