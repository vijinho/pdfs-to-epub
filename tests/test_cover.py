"""B3: cover image extraction."""
import pytest

from pdfs_to_epub.cover import cover_image


def test_cover_missing_pdf_returns_none(tmp_path):
    assert cover_image(tmp_path / "nope.pdf", tmp_path) is None


def test_cover_invalid_file_returns_none(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    assert cover_image(bad, tmp_path) is None


def test_cover_renders_real_pdf(tmp_path):
    """Rendering a generated PDF produces a PNG cover."""
    pytest.importorskip("pypdfium2")
    from helpers import make_pdf
    # A real generated PDF in place of the (local-only) samples/ tree —
    # cover_image renders page 0 of any valid PDF.
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": "x", "image": True}]))
    out = cover_image(pdf, tmp_path)
    assert out is not None and out.exists() and out.suffix == ".png"


def test_cover_for_caches_and_invalidates(tmp_path, monkeypatch):
    """B73: cover_for resolves once per (pdf, out_dir); invalidation re-resolves,
    and a None result is cached too (key presence, not truthiness).

    Hermetic — cover_image is faked (scripted results), and the module-level
    cache is replaced with a fresh dict (monkeypatch restores it after).
    """
    import pdfs_to_epub.cover as cover_mod
    import pdfs_to_epub.pipeline as pipeline_mod

    results: list = []  # scripted returns for the fake, consumed in order
    calls: list = []    # one entry per cover_image resolution

    def fake_cover_image(pdf, out_dir):
        """Stand in for cover_image: record the resolution, pop the next result."""
        calls.append(str(pdf))
        return results.pop(0) if results else None

    monkeypatch.setattr(cover_mod, "cover_image", fake_cover_image)
    monkeypatch.setattr(pipeline_mod, "_COVER_CACHE", {})  # isolate module state

    pdf = tmp_path / "book.pdf"  # cover_image is faked — bytes never read
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    cover_a, cover_b = tmp_path / "a.png", tmp_path / "b.png"
    cover_a.write_bytes(b"a")
    cover_b.write_bytes(b"b")
    results.extend([cover_a, cover_b])

    first = pipeline_mod.cover_for(pdf, out_dir)
    second = pipeline_mod.cover_for(pdf, out_dir)
    assert first == cover_a
    assert second == cover_a      # cache hit — the second call did not re-resolve
    assert len(calls) == 1        # cover_image was called exactly once

    # Invalidate: a stale entry must not survive — re-resolve to the fresh cover.
    pipeline_mod._COVER_CACHE.clear()
    third = pipeline_mod.cover_for(pdf, out_dir)
    assert third == cover_b
    assert len(calls) == 2        # re-resolved exactly once after invalidation

    # A None result is cached too — the key's presence, not truthiness.
    pipeline_mod._COVER_CACHE.clear()
    results.append(None)
    assert pipeline_mod.cover_for(pdf, out_dir) is None
    assert pipeline_mod.cover_for(pdf, out_dir) is None  # cached None, no re-resolve
    assert len(calls) == 3        # the None key resolved exactly once
