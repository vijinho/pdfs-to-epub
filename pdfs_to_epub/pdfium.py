"""PDFium access serialization (B116) — one module-level lock for every
pypdfium2 session in the process.

PDFium (the C library pypdfium2 wraps) is not thread-safe: the B116 crashes
showed two worker threads inside PDFium simultaneously — a fast-path book's
text-layer probe racing the inline handoff's cover rasterisation
(`--epub-inline` moves the cover render into the window concurrent with
in-flight OCR) — ending in a libmalloc heap abort (~20 s later; lazy
detection). Serialising every pypdfium2 use makes concurrent conversion safe
at any ``--jobs`` value and with ``--epub-inline`` active; the serialized
surface is small (page probes and cover renders — OCR itself runs as a
subprocess), so the lock costs almost nothing in wall time.

The lock is re-entrant (``RLock``): nested sessions exist — the consensus
gate and the block-image extractor rasterise through a document their own
session opened, and ``cover_image`` delegates the render to
``rasterize_page``.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

#: The single PDFium gate — every pypdfium2 session acquires it (B116).
_PDFIUM_LOCK = threading.RLock()


@contextmanager
def pdfium_lock() -> Iterator[None]:
    """Serialize pypdfium2 access across threads (B116).

    Usage: ``with pdfium_lock(): ...`` around every pypdfium2 session —
    document open, page iteration, render, and text extraction. Re-entrant:
    a nested session on the same thread (e.g. ``cover_image`` →
    ``rasterize_page``) re-acquires without deadlocking.
    """
    with _PDFIUM_LOCK:
        yield