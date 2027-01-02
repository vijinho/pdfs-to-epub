"""PDFium serialization pins (B116) — the module-level lock and every site.

B116: the production CLI aborted with a native heap SIGABRT (~20 s after
fast-path completions); the faulthandler stack showed two worker threads
inside PDFium at once — an in-flight born-digital probe racing the inline
handoff's cover rasterisation. The fix serialises every pypdfium2 session
behind one re-entrant lock (pdfs_to_epub/pdfium.py). These tests pin the
mechanism (exclusive + re-entrant), the public render entry, and — per
site — the crash shape itself: a site function and the probe run
concurrently against a recording fake pypdfium2, and no two recorded PDFium
intervals may overlap. Hermetic — no real PDF, no real PDFium.
"""

import itertools
import shutil
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pdfs_to_epub.pdfium import pdfium_lock

#: Each fake PDFium call holds this long — wide enough that an unlocked run
#: overlaps the other thread's calls deterministically (the overlap
#: assertion fails the moment two threads are inside PDFium at once).
_FAKE_CALL_SECONDS = 0.005


def _fake_pypdfium(events: list[tuple[str, float, float]],
                   events_lock: threading.Lock):
    """Build a fake pypdfium2 whose every call records a timed interval.

    Returns (module, raw) — install both via monkeypatch.setitem so the
    lazy ``import pypdfium2`` / ``from pypdfium2.raw import ...`` sites pick
    them up. The one-page fake satisfies every site's API surface: document
    open/len/getitem/close, page size/render/textpage/objects, and the
    metadata dict.
    """

    def record(name: str) -> None:
        """Record one PDFium call as a (name, start, end) interval."""
        t0 = time.monotonic()
        time.sleep(_FAKE_CALL_SECONDS)
        with events_lock:
            events.append((name, t0, time.monotonic()))

    class FakeTextPage:
        """Empty text page — count 0 keeps the provenance/object paths inert."""

        def count_chars(self) -> int:
            record("count_chars")
            return 0

        def get_text_range(self) -> str:
            record("get_text_range")
            return ""

        def get_textobj(self, i: int):
            record("get_textobj")
            return None

    class FakePage:
        """One 612x792-point page; render returns a valid 3-channel bitmap."""

        def get_size(self):
            record("get_size")
            return (612.0, 792.0)

        def get_height(self) -> float:
            record("get_height")
            return 792.0

        def get_width(self) -> float:
            record("get_width")
            return 612.0

        def get_textpage(self):
            record("get_textpage")
            return FakeTextPage()

        def get_objects(self, filter=None):
            record("get_objects")
            return []

        def render(self, scale=1.0):
            record("render")
            return SimpleNamespace(n_channels=3, width=8, height=8, stride=24,
                                   buffer=bytes(8 * 8 * 3))

    class FakeDocument:
        """A one-page document; context-manager and explicit close both record."""

        def __init__(self, path):
            record("open")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            record("context-exit")
            return False

        def __len__(self) -> int:
            record("len")
            return 1

        def __getitem__(self, i):
            record("getitem")
            return FakePage()

        def close(self) -> None:
            record("close")

        def get_metadata_dict(self):
            record("get_metadata_dict")
            return {"title": "fake"}

    raw = SimpleNamespace(FPDF_PAGEOBJ_IMAGE=1,
                          FPDFTextObj_GetTextRenderMode=lambda obj: 0)
    return SimpleNamespace(PdfDocument=FakeDocument, raw=raw), raw


def _assert_no_overlap(events: list[tuple[str, float, float]]) -> None:
    """Assert every recorded PDFium interval is exclusive of every other."""
    events.sort(key=lambda e: e[1])
    for prev, nxt in itertools.pairwise(events):
        assert nxt[1] >= prev[2], (
            f"PDFium overlap between {prev[0]!r} [{prev[1]:.5f}, {prev[2]:.5f}] "
            f"and {nxt[0]!r} [{nxt[1]:.5f}, {nxt[2]:.5f}]")


def test_pdfium_lock_serializes_across_threads():
    """B116 mechanism: the lock is exclusive — no two threads hold it at
    once (four threads x three acquisitions, all intervals disjoint)."""
    events: list[tuple[float, float]] = []
    guard = threading.Lock()  # guards the events list itself

    def worker():
        for _ in range(3):
            with pdfium_lock():
                t0 = time.monotonic()
                time.sleep(0.005)
                with guard:
                    events.append((t0, time.monotonic()))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert all(not t.is_alive() for t in threads)
    assert len(events) == 12
    events.sort(key=lambda e: e[0])
    for prev, nxt in itertools.pairwise(events):
        assert nxt[0] >= prev[1], f"lock overlap: {prev} vs {nxt}"


def test_pdfium_lock_is_reentrant():
    """B116: the lock is re-entrant — nested sessions on one thread (the
    consensus gate and cover_image rasterise through a document their own
    session opened) re-acquire without deadlocking. Runs in a thread so a
    regression to a plain Lock fails instead of hanging the suite."""
    done = threading.Event()

    def nested():
        with pdfium_lock():
            with pdfium_lock():
                done.set()

    t = threading.Thread(target=nested)
    t.start()
    t.join(timeout=10)
    assert done.is_set(), "nested pdfium_lock acquisition deadlocked — lock not re-entrant"


def test_rasterize_page_serializes_direct_calls(tmp_path, monkeypatch):
    """B116: rasterize_page is a public entry — its render runs under the
    lock even when called without an enclosing session (two threads call
    it directly; the recorded render intervals stay disjoint)."""
    events: list[tuple[str, float, float]] = []
    guard = threading.Lock()
    fake_mod, fake_raw = _fake_pypdfium(events, guard)
    monkeypatch.setitem(sys.modules, "pypdfium2", fake_mod)
    monkeypatch.setitem(sys.modules, "pypdfium2.raw", fake_raw)

    from pdfs_to_epub.cover import rasterize_page
    doc = fake_mod.PdfDocument(str(tmp_path / "book.pdf"))

    errors: list[Exception] = []

    def render():
        try:
            rasterize_page(doc, 0)
        except Exception as e:  # recorded, not fatal — the overlap pin is the test
            errors.append(e)

    threads = [threading.Thread(target=render) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    _assert_no_overlap(events)


# ── the crash shape, per site ──────────────────────────────────────────────

def _site_cover(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.cover import cover_image
    cover_image(pdf, tmp_path / "cover-out")


def _site_page_count(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.pdfinfo import pdf_page_count
    pdf_page_count(pdf)


def _site_page_heights(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.layout import page_heights_pt
    page_heights_pt(pdf)


def _site_metadata(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.metadata import extract_pdf_meta
    extract_pdf_meta(pdf)


def _site_extract_text(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.textlayer import extract_text
    extract_text(pdf, [1])


def _site_baseline(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.structure import _baseline_pages
    _baseline_pages(pdf, [1])


def _site_consensus(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.consensus import tesseract_transcribe
    tesseract_transcribe(pdf, 1, 96)


def _site_block_images(pdf: Path, tmp_path: Path) -> None:
    from pdfs_to_epub.surya_worker import extract_block_images
    extract_block_images(
        {"book": [{"page": 1,
                   "blocks": [{"label": "Picture", "bbox": [0, 0, 4, 4],
                              "reading_order": 0}],
                   "image_bbox": [0, 0, 8, 8]}]},
        "book", pdf, tmp_path / "mdc", 96)


def _probe(pdf: Path) -> None:
    from pdfs_to_epub.textlayer import probe_pages
    probe_pages(pdf)


#: Every wrapped PDFium entry point, exercised concurrently with the
#: born-digital probe — the exact B116 shape (a probe racing another
#: PDFium session on the worker threads).
_SITES = [
    ("cover_image", _site_cover),
    ("pdf_page_count", _site_page_count),
    ("page_heights_pt", _site_page_heights),
    ("extract_pdf_meta", _site_metadata),
    ("extract_text", _site_extract_text),
    ("baseline_pages", _site_baseline),
    ("tesseract_transcribe", _site_consensus),
    ("block_images", _site_block_images),
]


@pytest.mark.parametrize("site_name, site_fn", _SITES,
                         ids=[name for name, _ in _SITES])
def test_concurrent_site_and_probe_do_not_overlap_pdfium(site_name, site_fn,
                                                         tmp_path, monkeypatch):
    """B116 shape per site: the site function and the probe run
    concurrently on two threads against the recording fake — under the
    lock, no two recorded PDFium intervals overlap (the assertion fails
    the moment two threads are inside PDFium at once)."""
    events: list[tuple[str, float, float]] = []
    guard = threading.Lock()
    fake_mod, fake_raw = _fake_pypdfium(events, guard)
    monkeypatch.setitem(sys.modules, "pypdfium2", fake_mod)
    monkeypatch.setitem(sys.modules, "pypdfium2.raw", fake_raw)
    # The consensus gate probes for tesseract before rendering — a fake
    # executable stands in (the test never needs its output).
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/true")
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake\n")

    errors: list[Exception] = []

    def run(fn, args):
        try:
            fn(*args)
        except Exception as e:  # a site raising is recorded, not fatal
            errors.append(e)

    t_site = threading.Thread(target=run, args=(site_fn, (pdf, tmp_path)))
    t_probe = threading.Thread(target=run, args=(_probe, (pdf,)))
    t_site.start()
    t_probe.start()
    t_site.join(timeout=30)
    t_probe.join(timeout=30)
    assert not t_site.is_alive() and not t_probe.is_alive()
    assert not errors, f"{site_name} or probe raised: {errors}"
    assert events, "no PDFium calls recorded — the fake was not exercised"
    _assert_no_overlap(events)