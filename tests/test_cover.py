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
    """Rendering a real sample PDF produces a PNG cover."""
    pytest.importorskip("pypdfium2")
    from pathlib import Path
    samples = Path(__file__).resolve().parent.parent / "samples"
    pdf = next(samples.rglob("*.pdf"), None)
    if pdf is None:
        pytest.skip("no sample PDF under samples/")
    out = cover_image(pdf, tmp_path)
    assert out is not None and out.exists() and out.suffix == ".png"
