"""Reading-order regression test (A3) + surya parsing helpers."""

from pathlib import Path

import pytest

from pdfs_to_epub.surya_worker import _markdown_from_results


def test_reading_order_sorts_blocks():
    """Blocks must appear in reading_order, not in payload order."""
    payload = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "text", "reading_order": 3, "html": "<p>third</p>"},
                    {"label": "text", "reading_order": 1, "html": "<p>first</p>"},
                    {"label": "text", "reading_order": 2, "html": "<p>second</p>"},
                ],
            }
        ]
    }
    md = _markdown_from_results(payload, "doc")
    assert md.index("first") < md.index("second") < md.index("third")


def test_two_column_page_reading_order():
    """Two columns interleaved across reading_order emit in sequence."""
    payload = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "text", "reading_order": 1, "html": "<p>left-1</p>"},
                    {"label": "text", "reading_order": 2, "html": "<p>right-1</p>"},
                    {"label": "text", "reading_order": 3, "html": "<p>left-2</p>"},
                    {"label": "text", "reading_order": 4, "html": "<p>right-2</p>"},
                ],
            }
        ]
    }
    md = _markdown_from_results(payload, "doc")
    assert md.index("left-1") < md.index("right-1") < md.index("left-2") < md.index("right-2")


def test_skipped_blocks_dropped():
    payload = {
        "doc": [
            {"page": 0, "blocks": [
                {"label": "text", "reading_order": 0, "skipped": True, "html": "<p>gone</p>"},
                {"label": "text", "reading_order": 1, "html": "<p>kept</p>"},
            ]}
        ]
    }
    md = _markdown_from_results(payload, "doc")
    assert "gone" not in md
    assert "kept" in md


def _image_payload():
    return {
        "doc": [
            {
                "page": 1,
                "blocks": [
                    {"label": "Picture", "reading_order": 1, "html": "", "skipped": True,
                     "bbox": [10, 20, 100, 80]},
                    {"label": "Text", "reading_order": 2, "html": "<p>kept</p>"},
                ],
            }
        ]
    }


def test_image_blocks_emit_embed_and_survive_skip_flag():
    """Picture blocks are skip-marked by OCR by design; embeds must still be emitted."""
    from pdfs_to_epub.surya_worker import _markdown_from_results
    images = {(1, 0): "images/p1_1.png"}
    md = _markdown_from_results(_image_payload(), "doc", images)
    assert "![page 1 image](images/p1_1.png)" in md
    assert "kept" in md


def test_image_blocks_dropped_without_images_map():
    md = _markdown_from_results(_image_payload(), "doc")
    assert "![" not in md
    assert "kept" in md


def test_extract_block_images_writes_real_png(tmp_path):
    """Picture blocks over a real sample PDF render to a real PNG file."""
    samples = Path(__file__).resolve().parent.parent / "samples"
    pdf = next(samples.rglob("*.pdf"), None) if samples.exists() else None
    if pdf is None:
        pytest.skip("no sample PDF under samples/")
    # First real block on page 1, cropped to a small region of the page

    import pypdfium2  # noqa: F401
    import pypdfium2 as pdfium

    from pdfs_to_epub.surya_worker import extract_block_images
    doc = pdfium.PdfDocument(str(pdf))
    w, h = doc[0].get_size()
    # surya reports bboxes in dpi-pixel space (image_bbox = [0,0,W,H] at that dpi)
    ib_w, ib_h = w * 96 / 72, h * 96 / 72
    results = {pdf.stem: [{"page": 1, "image_bbox": [0, 0, ib_w, ib_h], "blocks": [{
        "label": "Picture", "reading_order": 0, "html": "", "skipped": True,
        "bbox": [ib_w * 0.1, ib_h * 0.1, ib_w * 0.9, ib_h * 0.9],
    }]}]}
    images = extract_block_images(results, pdf.stem, pdf, tmp_path, 96)
    assert images == {(1, 0): "images/p1_0.png"}
    png = tmp_path / "images" / "p1_0.png"
    assert png.exists()
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    import struct
    d = png.read_bytes()
    pw, ph = struct.unpack(">II", d[16:24])
    # Crop is the bbox plus a ~2% padding on each side (clamped to the page).
    # Allow for the padding (~2*0.02*max(w,h)) and the scale factor between the
    # render width and the 96-DPI image_bbox space (usually ~1.01-1.02).
    assert int(ib_w * 0.8) <= pw <= int(ib_w * 0.8) + int(ib_w * 0.05) + 8
    assert int(ib_h * 0.8) <= ph <= int(ib_h * 0.8) + int(ib_h * 0.05) + 8
