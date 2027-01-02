"""Cover image extraction (B3) — render the first page via pypdfium2.

Purpose: render the first page of a source PDF to a PNG cover image with no
PIL/numpy dependency. The rendered bitmap is written directly as a PNG
(scanline filter 0 + zlib compression), with a BGR→RGB channel swap.

Inputs: a PDF path, an output directory, and a DPI (default 150).
Output: a Path to the generated ``cover-<stem>.png`` inside ``out_dir``,
or ``None`` if rendering fails (missing PDF, open/render error, zero pages,
or unexpected channel count). Never raises.

Pipeline position: cover extraction stage of the PDF→EPUB pipeline. Runs
before assembly so the cover PNG can be embedded in the EPUB package;
downstream steps treat ``None`` as "no cover" and proceed without one.
"""

import logging
import struct
import zlib
from pathlib import Path
from typing import Any

from .constants import COVER_DPI
from .pdfium import pdfium_lock

logger = logging.getLogger(__name__)




def rasterize_page(doc: Any, page_index: int, dpi: int = COVER_DPI) -> Any:
    """Render one page of an open pypdfium2 doc; return the bitmap or None.

    Only 3-channel (BGR) bitmaps are handled downstream; anything else → None.
    Never raises.
    """
    try:
        # B116: PDFium is not thread-safe — every render runs under the
        # module-level lock (re-entrant: the caller's own session may hold it).
        with pdfium_lock():
            bitmap = doc[page_index].render(scale=dpi / 72.0)
    except Exception:
        return None
    if bitmap.n_channels != 3:
        return None
    return bitmap


def crop_bitmap_rows(buffer: bytes, width: int, height: int, stride: int,
                     px: int, py: int, pw: int, ph: int) -> bytes:
    """Crop a (stride-padded) BGR region out of a rendered bitmap into one contiguous buffer.

    Rows are reassembled contiguously so _write_png can write the crop without
    stride bookkeeping. Returns empty bytes when pw/ph <= 0.
    """
    if pw <= 0 or ph <= 0:
        return b""
    raw = bytearray()
    for row in range(ph):
        base = (py + row) * stride + px * 3
        raw.extend(buffer[base: base + pw * 3])
    return bytes(raw)


def _write_png(path: Path, bgr: bytes, width: int, height: int, stride: int | None = None) -> None:
    """Write raw BGR bitmap data as a PNG file (filter type 0, zlib)."""
    # Default stride to exactly width*3 (no padding) when the caller omits it.
    stride = stride or width * 3
    # Swap B and R channels per pixel (BGR → RGB); allocate the output buffer up front.
    out = bytearray(height * width * 3)
    o = 0
    for y in range(height):
        row_start = y * stride
        row_end = row_start + width * 3
        for i in range(row_start, row_end, 3):
            out[o] = bgr[i + 2]      # red (top byte of BGR) -> R
            out[o + 1] = bgr[i + 1]  # green passes through unchanged
            out[o + 2] = bgr[i]      # blue (bottom byte of BGR) -> B
            o += 3

    # Prefix each scanline with filter byte 0 ("None") — required by the PNG spec.
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(out[y * width * 3:(y + 1) * width * 3])

    # Build one PNG chunk: length-prefixed data + CRC32 over tag+data.
    def chunk(tag: bytes, data: bytes) -> bytes:
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)

    # IHDR: width, height, bit depth 8, color type 2 (RGB), no interlace.
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(bytes(raw)))
           + chunk(b"IEND", b""))
    # Persist the assembled PNG; the caller treats this path as the cover asset.
    path.write_bytes(png)


def cover_image(pdf_path: Path, out_dir: Path, dpi: int = COVER_DPI) -> Path | None:
    """Render the first page of a PDF to a PNG cover.

    Returns the PNG path, or None if rendering fails (missing PDF, pypdfium2
    error, or no pages). Never raises.
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — render only when available
    except Exception:
        logger.warning("pypdfium2 not available — no cover")
        return None
    try:
        pdf_path = Path(pdf_path)
        # Bail out early for a missing file — no exception, just no cover.
        if not pdf_path.exists():
            return None
        # B116: the whole PDFium session runs under the module-level lock —
        # the inline handoff renders covers concurrent with in-flight OCR
        # probes (the crash shape: two threads inside PDFium → heap abort).
        with pdfium_lock():
            # Open the document; raises on corrupt/unreadable PDFs → caught below.
            with pdfium.PdfDocument(str(pdf_path)) as doc:
                # A pageless PDF has nothing to render; treat as failure.
                if len(doc) == 0:
                    return None
                # Render page 0; scale = dpi / 72 (PDF points are 72-per-inch).
                bitmap = rasterize_page(doc, 0, dpi)
                if bitmap is None:
                    return None
                w, h, stride = bitmap.width, bitmap.height, bitmap.stride
                bgr = bytes(bitmap.buffer)
                # Ensure the output directory exists (create parents) before writing the PNG.
                out_dir = Path(out_dir)
                out_dir.mkdir(parents=True, exist_ok=True)
                out = out_dir / f"cover-{pdf_path.stem}.png"
                _write_png(out, bgr, w, h, stride)
                return out
    except Exception:
        # Deliberately broad: any open/render/write failure degrades to "no cover".
        return None
