"""OCR-path preprocessing: adaptive binarisation + noise-line drop + deskew (roadmap 53).

Purpose:
    The OCR path benefits from classical-OCR preprocessing (Tesseract-doc +
    practitioner findings):
    - **Adaptive binarisation** — Otsu first; when the page's mean word
      confidence is below RETRY_CONF_FLOOR, retry with Sauvola local
      thresholding and keep the better result (the phone-photo fix that cut
      errors one division).
    - **Noise-line drop** — lines whose mean TSV word confidence is below
      NOISE_LINE_MIN_CONF are stamps, show-through, page edges, and picture
      edges: the source of garbage lines and of "tesseract exit 1" corrupt
      pages. They are dropped before the text is used.
    - **Deskew** — the estimated skew angle triggers ``tesseract --deskew``
      when line angles demand it.

Dependency note:
    Pure Python — the pipeline environment carries no PIL/numpy (the
    requirements-lock pins neither), so no image libraries are assumed;
    pypdfium2 bitmaps are consumed directly. The deskew estimate downscales
    to DESKEW_PROBE_WIDTH so the pure-Python cost stays bounded; Sauvola runs
    at full resolution but only on the retry path (low-confidence pages).

Inputs / outputs:
    ``bitmap_to_gray`` (pypdfium2 BGR bitmap -> grayscale bytes),
    ``otsu_threshold``/``binarize``/``sauvola_binarize`` (binarisation),
    ``estimate_deskew_angle``/``needs_deskew`` (deskew gate),
    ``tsv_mean_confidence``/``drop_noise_lines`` (TSV noise handling),
    ``gray_to_bgr`` (re-expansion for cover._write_png).

Pipeline position:
    Inside consensus.tesseract_transcribe (the consensus gate's second
    engine). Best-effort: every failure path returns None or the unprocessed
    text, never an exception.
"""

from __future__ import annotations

import logging
import math
from typing import Any

logger = logging.getLogger(__name__)

# Mean TSV word confidence below which the page retries with Sauvola/adaptive
# thresholding (Tesseract-doc finding: Otsu first, adaptive retry on low
# confidence, keep the better result). Tesseract conf scale is 0-100.
RETRY_CONF_FLOOR = 90.0

# Mean per-line word confidence below which a line is noise (stamps,
# show-through, page edges, pictures) and is dropped.
NOISE_LINE_MIN_CONF = 40.0

# Estimated deskew angle magnitude (degrees) that triggers ``tesseract
# --deskew`` ("deskew when line angles demand it").
DESKEW_MIN_ANGLE_DEG = 0.3

# Deskew angle estimation: the probe image is downscaled to this width, and
# candidate angles in [-DESKEW_ANGLE_RANGE, +DESKEW_ANGLE_RANGE] at
# DESKEW_ANGLE_STEP degrees are scored by row-profile variance. The probe
# bounds the pure-Python cost.
DESKEW_PROBE_WIDTH = 120
DESKEW_ANGLE_RANGE = 3.0
DESKEW_ANGLE_STEP = 0.5


def bitmap_to_gray(bmp: Any) -> bytes:
    """pypdfium2 BGR bitmap -> grayscale bytes (one byte per pixel).

    Luma weighting (299/587/114); the bitmap stride is handled per row.
    Pure Python — the pipeline env carries no PIL/numpy. ``bmp`` is the
    pypdfium2 bitmap from cover.rasterize_page (attributes width, height,
    stride, buffer; BGR channel order).
    """
    w, h = bmp.width, bmp.height
    stride = bmp.stride or w * 3
    buf = bmp.buffer
    out = bytearray(w * h)
    o = 0
    for y in range(h):
        row = y * stride
        for x in range(w):
            i = row + x * 3
            # BGR order: b=buf[i], g=buf[i+1], r=buf[i+2].
            out[o] = (buf[i + 2] * 299 + buf[i + 1] * 587 + buf[i] * 114) // 1000
            o += 1
    return bytes(out)


def gray_to_bgr(gray: bytes) -> bytes:
    """Expand grayscale bytes to BGR triplets for cover._write_png.

    pypdfium2's bitmap order is BGR; a gray value written to all three
    channels survives _write_png's B->R swap unchanged.
    """
    out = bytearray(len(gray) * 3)
    for i, v in enumerate(gray):
        out[3 * i] = v
        out[3 * i + 1] = v
        out[3 * i + 2] = v
    return bytes(out)


def otsu_threshold(gray: bytes) -> int:
    """Otsu's threshold over a 256-bin histogram (0-255, split-point semantics).

    Maximises between-class variance over all split points (class B = values
    strictly below the threshold, matching binarize's ``v < threshold``); a
    single-class image (all one value) yields 127. Pure Python over the
    histogram only — linear in the pixel count.
    """
    hist = [0] * 256
    for v in gray:
        hist[v] += 1
    total = len(gray)
    if total == 0:
        return 127
    sum_all = sum(v * hist[v] for v in range(256))
    best_t, best_var = 127, -1.0
    w_b = 0
    sum_b = 0.0
    for t in range(1, 256):
        w_b += hist[t - 1]          # class B = values < t
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += (t - 1) * hist[t - 1]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > best_var:
            best_var, best_t = var, t
    return best_t


def binarize(gray: bytes, threshold: int) -> bytes:
    """Apply a global threshold: below -> 0 (black), at/above -> 255 (white)."""
    return bytes(0 if v < threshold else 255 for v in gray)


def sauvola_binarize(gray: bytes, width: int, height: int,
                     window: int = 25, k: float = 0.2) -> bytes:
    """Sauvola local thresholding (adaptive binarisation).

    t(x,y) = mean(x,y) * (1 + k * (std(x,y) / 128 - 1)) — local mean and
    standard deviation over a `window`-sized neighbourhood (border-clipped),
    via integral images (one pass each, pure Python). A pixel at or below its
    local threshold is black (text), above it white — the adaptive threshold
    copes with uneven illumination (phone photos, show-through) where a
    global Otsu threshold fails. Only used on the retry path.
    """
    w, h = width, height
    stride = w + 1
    ii = [0] * (stride * (h + 1))    # integral of values
    ii2 = [0] * (stride * (h + 1))   # integral of squared values
    for y in range(h):
        row, irow, prev = y * w, (y + 1) * stride, y * stride
        acc = acc2 = 0
        for x in range(w):
            v = gray[row + x]
            acc += v
            acc2 += v * v
            ii[irow + x + 1] = ii[prev + x + 1] + acc
            ii2[irow + x + 1] = ii2[prev + x + 1] + acc2
    half = window // 2
    out = bytearray(w * h)
    for y in range(h):
        y0 = max(y - half, 0)
        y1 = min(y + half + 1, h)
        r0, r1 = y0 * stride, y1 * stride
        for x in range(w):
            x0 = max(x - half, 0)
            x1 = min(x + half + 1, w)
            area = (x1 - x0) * (y1 - y0)
            s = ii[r1 + x1] - ii[r0 + x1] - ii[r1 + x0] + ii[r0 + x0]
            s2 = ii2[r1 + x1] - ii2[r0 + x1] - ii2[r1 + x0] + ii2[r0 + x0]
            mean = s / area
            var = max(s2 / area - mean * mean, 0.0)
            t = mean * (1.0 + k * (math.sqrt(var) / 128.0 - 1.0))
            out[y * w + x] = 0 if gray[y * w + x] <= t else 255
    return bytes(out)


def _downscale(gray: bytes, w: int, h: int, target_w: int) -> tuple[bytes, int, int]:
    """Nearest-neighbour downscale to target_w — bounds the deskew probe cost."""
    if w <= target_w:
        return gray, w, h
    nh = max(int(h * target_w / w), 1)
    sx, sy = w / target_w, h / nh
    out = bytearray(target_w * nh)
    for y in range(nh):
        for x in range(target_w):
            out[y * target_w + x] = gray[int(y * sy) * w + int(x * sx)]
    return bytes(out), target_w, nh


def _rotated_row_variance(gray: bytes, w: int, h: int, angle_deg: float) -> float:
    """Row-profile variance of the image rotated by angle_deg (nearest mapping).

    Inverse-maps each output pixel to the source and accumulates dark-pixel
    counts per row; text lines aligned with the rows produce a peaked profile
    (high variance). Pure Python over the probe-sized image.
    """
    rad = math.radians(angle_deg)
    cos, sin = math.cos(rad), math.sin(rad)
    cx, cy = (w - 1) / 2.0, (h - 1) / 2.0
    total_var = 0.0
    row_sums = [0] * h
    for y in range(h):
        dy = y - cy
        acc = 0
        for x in range(w):
            dx = x - cx
            sx = int(cos * dx - sin * dy + cx)
            sy = int(sin * dx + cos * dy + cy)
            if 0 <= sx < w and 0 <= sy < h:
                acc += 255 - gray[sy * w + sx]
        row_sums[y] = acc
    mean = sum(row_sums) / h
    total_var = sum((s - mean) ** 2 for s in row_sums) / h
    return total_var


def estimate_deskew_angle(gray: bytes, width: int, height: int) -> float:
    """Estimate the page's skew angle (degrees) via projection-profile variance.

    Downscales to DESKEW_PROBE_WIDTH, scores candidate angles in
    [-DESKEW_ANGLE_RANGE, +DESKEW_ANGLE_RANGE] at DESKEW_ANGLE_STEP steps, and
    returns the angle with the highest row-profile variance. Near-blank pages
    (fewer than 1% dark pixels) return 0.0 — no lines to align.
    """
    pw, ph = width, height
    if pw > DESKEW_PROBE_WIDTH:
        gray, pw, ph = _downscale(gray, width, height, DESKEW_PROBE_WIDTH)
    dark = sum(1 for v in gray if v < 128)
    if dark < 0.01 * pw * ph:
        return 0.0
    best_angle, best_var = 0.0, -1.0
    n_steps = int(2 * DESKEW_ANGLE_RANGE / DESKEW_ANGLE_STEP)
    for i in range(n_steps + 1):
        angle = -DESKEW_ANGLE_RANGE + i * DESKEW_ANGLE_STEP
        var = _rotated_row_variance(gray, pw, ph, angle)
        if var > best_var:
            best_var, best_angle = var, angle
    return round(best_angle, 2)


def needs_deskew(angle_deg: float) -> bool:
    """True when the estimated skew magnitude demands ``tesseract --deskew``."""
    return abs(angle_deg) >= DESKEW_MIN_ANGLE_DEG


# TSV column layout (tesseract): level, page_num, block_num, par_num,
# line_num, word_num, left, top, width, height, conf, text. Word rows carry
# level 5 with a 0-100 confidence; structural rows (levels 1-4) carry -1.
_TSV_WORD_LEVEL = 5
_TSV_MIN_COLS = 12


def _tsv_word_rows(tsv_text: str) -> list[dict[str, Any]]:
    """Parse a tesseract TSV into word-row dicts; malformed rows are skipped.

    The caller decodes tesseract's stdout with errors="replace" (B43: invalid
    UTF-8 bytes on bad scans); rows with fewer columns or unparseable numbers
    are skipped, never fatal.
    """
    rows: list[dict[str, Any]] = []
    for line in (tsv_text or "").splitlines():
        cols = line.split("\t")
        if len(cols) < _TSV_MIN_COLS or cols[0] == "level":
            continue
        try:
            level = int(cols[0])
            if level != _TSV_WORD_LEVEL:
                continue
            row = {
                "page": int(cols[1]), "block": int(cols[2]),
                "par": int(cols[3]), "line": int(cols[4]),
                "conf": float(cols[10]), "text": cols[11],
            }
        except ValueError:
            continue
        if row["text"]:
            rows.append(row)
    return rows


def tsv_mean_confidence(tsv_text: str) -> float | None:
    """Mean word confidence over a page's TSV word rows; None when no words.

    The retry decision signal (roadmap 53): below RETRY_CONF_FLOOR the page
    retries with Sauvola adaptive thresholding.
    """
    rows = _tsv_word_rows(tsv_text)
    if not rows:
        return None
    return sum(r["conf"] for r in rows) / len(rows)


def drop_noise_lines(tsv_text: str, min_conf: float = NOISE_LINE_MIN_CONF) -> str:
    """Drop lines whose mean word confidence is below min_conf; return text.

    Word rows group by (page, block, par, line); a line is noise when its mean
    confidence < min_conf — stamps, show-through, page edges, picture edges
    (roadmap 53). Kept lines' words join with single spaces; lines join with
    newlines. An all-noise page yields "" (the caller treats it as an empty
    transcription).
    """
    by_line: dict[tuple[int, int, int, int], list[dict[str, Any]]] = {}
    for r in _tsv_word_rows(tsv_text):
        by_line.setdefault((r["page"], r["block"], r["par"], r["line"]), []).append(r)
    kept: list[str] = []
    for words in by_line.values():
        mean = sum(w["conf"] for w in words) / len(words)
        if mean >= min_conf:
            kept.append(" ".join(w["text"] for w in words))
    return "\n".join(kept)