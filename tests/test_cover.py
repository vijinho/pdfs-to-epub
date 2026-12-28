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
