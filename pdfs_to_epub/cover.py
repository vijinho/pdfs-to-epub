"""Cover image extraction (B3) — render the first page via pypdfium2.

No PIL/numpy dependency: the rendered bitmap is written directly as a PNG
(scanline filter 0 + zlib compression), with BGR→RGB channel swap.
"""

import struct
import zlib
from pathlib import Path

import pypdfium2 as pdfium


def _write_png(path: Path, bgr: bytes, width: int, height: int, stride: int | None = None) -> None:
    """Write raw BGR bitmap data as a PNG file (filter type 0, zlib)."""
    stride = stride or width * 3
    # Swap B and R channels per pixel (BGR → RGB)
    out = bytearray(height * width * 3)
    o = 0
    for y in range(height):
        row_start = y * stride
        row_end = row_start + width * 3
        for i in range(row_start, row_end, 3):
            out[o] = bgr[i + 2]
            out[o + 1] = bgr[i + 1]
            out[o + 2] = bgr[i]
            o += 3

    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw.extend(out[y * width * 3:(y + 1) * width * 3])

    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", ihdr)
           + chunk(b"IDAT", zlib.compress(bytes(raw)))
           + chunk(b"IEND", b""))
    path.write_bytes(png)


def cover_image(pdf_path: Path, out_dir: Path, dpi: int = 150) -> Path | None:
    """Render the first page of a PDF to a PNG cover.

    Returns the PNG path, or None if rendering fails (missing PDF, pypdfium2
    error, or no pages). Never raises.
    """
    try:
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            return None
        doc = pdfium.PdfDocument(str(pdf_path))
        if len(doc) == 0:
            return None
        bitmap = doc[0].render(scale=dpi / 72.0)
        if bitmap.n_channels != 3:
            return None
        w, h, stride = bitmap.width, bitmap.height, bitmap.stride
        bgr = bytes(bitmap.buffer)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / "cover.png"
        _write_png(out, bgr, w, h, stride)
        return out
    except Exception:
        return None
