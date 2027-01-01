"""Archive-relative path resolution against zip entry names.

One shared helper for both archive readers — epub.py's structural pass and
corpus_verify.py's verification checks (roadmap 113 folded the duplicated
bodies into this module; the epub superset convention is canonical). Pure
string logic: no I/O, no side effects.
"""

import posixpath
import urllib.parse


def resolve_in_archive(target: str, names: list[str]) -> str | None:
    """Resolve an archive-relative path to a zip entry name, or None.

    Fragments and queries are stripped; percent-encoding is decoded; an
    empty result is None. Exact match wins; otherwise any entry whose name
    ends with ``/<target>`` matches (a document referencing a file across
    a directory boundary, e.g. the OPF directory vs the archive root).

    >>> resolve_in_archive("cover.xhtml", ["cover.xhtml"])
    'cover.xhtml'
    >>> resolve_in_archive("images/cover.png", ["META-INF/images/cover.png"])
    'META-INF/images/cover.png'
    >>> resolve_in_archive("text.xhtml#chapter", ["text.xhtml"])
    'text.xhtml'
    >>> resolve_in_archive("", ["text.xhtml"]) is None
    True
    """
    target = urllib.parse.unquote(target.split("#", 1)[0].split("?", 1)[0]).strip()
    if not target:
        return None
    target = posixpath.normpath(target)
    if target in names:
        return target
    suffix = "/" + target
    return next((n for n in names if n.endswith(suffix)), None)