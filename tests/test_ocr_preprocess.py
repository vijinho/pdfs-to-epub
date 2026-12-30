"""Hermetic tests for OCR-path preprocessing (roadmap 53).

No tesseract binary, no GPU — the preprocessing functions are pure Python
over byte buffers, and the consensus integration monkeypatches the tesseract
subprocess (variant selection by the PNG filename tag) against a hand-written
PDF. Pins:

- bitmap_to_gray (BGR -> luma), gray_to_bgr round-trip,
- otsu_threshold (bimodal separation, single-class default), binarize,
- sauvola_binarize adapting to uneven illumination,
- estimate_deskew_angle recovering a known skew + blank-page guard,
- needs_deskew threshold,
- tsv_mean_confidence + drop_noise_lines (malformed rows skipped, noise
  lines dropped, kept lines re-joined),
- tesseract_transcribe: low-confidence Otsu pass retries with Sauvola and
  keeps the better result; a high-confidence pass runs once; noise lines are
  dropped from the kept variant.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import make_pdf, tsv

import pdfs_to_epub.consensus as consensus
from pdfs_to_epub.ocr_preprocess import (
    DESKEW_ANGLE_STEP,
    DESKEW_MIN_ANGLE_DEG,
    binarize,
    bitmap_to_gray,
    drop_noise_lines,
    estimate_deskew_angle,
    gray_to_bgr,
    needs_deskew,
    otsu_threshold,
    sauvola_binarize,
    tsv_mean_confidence,
)


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (rendering needs it)."""
    pytest.importorskip("pypdfium2")


class _Bmp:
    """Minimal stand-in for a pypdfium2 bitmap (BGR buffer + dims)."""

    def __init__(self, bgr: bytes, width: int, height: int):
        """Store the raw buffer and geometry."""
        self.buffer = bgr
        self.width = width
        self.height = height
        self.stride = width * 3


# ── bitmap conversion ─────────────────────────────────────────────────────

def test_bitmap_to_gray_luma():
    """BGR bytes convert with the 299/587/114 luma weighting."""
    # One white pixel, one black pixel, stride-padded.
    bgr = bytes([255, 255, 255, 0, 0, 0, 0])  # 2 px + 1 padding byte
    gray = bitmap_to_gray(_Bmp(bgr, 2, 1))
    assert gray == bytes([255, 0])


def test_gray_to_bgr_roundtrip():
    """Gray expands to identical BGR triplets."""
    assert gray_to_bgr(bytes([10, 20])) == bytes([10, 10, 10, 20, 20, 20])


# ── Otsu / binarise ───────────────────────────────────────────────────────

def test_otsu_threshold_separates_bimodal():
    """A two-class image's threshold falls between the classes."""
    gray = bytes([0] * 30 + [200] * 70)
    t = otsu_threshold(gray)
    assert 0 < t < 200
    assert binarize(gray, t) == bytes([0] * 30 + [255] * 70)


def test_otsu_threshold_single_class_default():
    """A one-class image yields the neutral default (127)."""
    assert otsu_threshold(bytes([100] * 50)) == 127
    assert otsu_threshold(b"") == 127


# ── Sauvola ───────────────────────────────────────────────────────────────

def test_sauvola_adapts_to_illumination_gradient():
    """Local thresholding recovers dark text across a bright->dark gradient
    where a global threshold would fail in the dark half."""
    w, h = 100, 60
    gray = bytearray(w * h)
    for y in range(h):
        for x in range(w):
            gray[y * w + x] = 220 - x  # 220 (left) -> 121 (right)
    # A dark text band across both halves.
    for y in range(25, 31):
        for x in range(10, 90):
            gray[y * w + x] = 30
    out = sauvola_binarize(bytes(gray), w, h)
    # Text pixels black in both halves...
    for x in (20, 80):
        assert out[28 * w + x] == 0
    # ...and background white in both halves.
    for x in (20, 80):
        assert out[10 * w + x] == 255


# ── deskew ────────────────────────────────────────────────────────────────

def _skewed_lines(w: int, h: int, slope_per_x: float) -> bytes:
    """Three dark text-like lines (3 px thick) sheared by slope_per_x.

    White background (bytearray defaults to 0 = black — initialize
    explicitly). Thick enough to survive the deskew probe's
    nearest-neighbour downscale — 1 px lines fall between sampled rows.
    """
    gray = bytearray(b"\xff" * (w * h))  # white
    for base in (40, 80, 120):
        for x in range(w):
            y = base + int(slope_per_x * (x - w // 2))
            for dy in range(3):
                if 0 <= y + dy < h:
                    gray[(y + dy) * w + x] = 0
    return bytes(gray)


def test_estimate_deskew_angle_recovers_skew():
    """A skewed page estimates a positive angle near the true skew.

    Slope 0.03 rows/column -> atan(0.03) ~= 1.72 deg. The probe's
    nearest-neighbour sampling biases the estimate low (measured: 1.0 deg
    on this fixture — a multiple of the 0.5-degree probe step).
    B75: the tolerance is now one probe step (DESKEW_ANGLE_STEP) around
    the measured estimate — the old +/- 1.0 window around the ideal 1.72
    accepted (0.72, 2.72), a third of the whole probe range.
    """
    est = estimate_deskew_angle(_skewed_lines(160, 200, 0.03), 160, 200)
    assert est > 0                         # sign tracks the skew direction
    assert abs(abs(est) - 1.0) <= DESKEW_ANGLE_STEP   # one probe step of measured
    assert needs_deskew(est)               # the gate fires on this skew


def test_estimate_deskew_angle_blank_page():
    """A near-blank page has no lines to align — 0.0 returned."""
    assert estimate_deskew_angle(bytes([255] * (100 * 100)), 100, 100) == 0.0


def test_needs_deskew_threshold():
    """Only skew at/above the minimum angle demands --deskew."""
    assert not needs_deskew(0.0)
    assert not needs_deskew(DESKEW_MIN_ANGLE_DEG - 0.1)
    assert needs_deskew(DESKEW_MIN_ANGLE_DEG)
    assert needs_deskew(-DESKEW_MIN_ANGLE_DEG)


# ── TSV handling ──────────────────────────────────────────────────────────


def test_tsv_mean_confidence():
    """Mean word confidence over word rows; None with no words."""
    assert tsv_mean_confidence(tsv([(90.0, "a", 1), (70.0, "b", 1)])) == 80.0
    assert tsv_mean_confidence("level\tpage_num\n") is None


def test_tsv_malformed_rows_skipped():
    """Rows with too few columns or bad numbers are skipped, never fatal."""
    text = tsv([(95.0, "good", 1)]) + "\nshort\trow\t5\nbad\tconf\tx\n"
    assert tsv_mean_confidence(text) == 95.0


def test_drop_noise_lines():
    """Lines below the confidence floor drop; kept lines re-join with spaces."""
    text = tsv([(96.0, "hello", 1), (97.0, "world", 1),
                 (20.0, "stamp", 2), (25.0, "showthrough", 2),
                 (88.0, "keep", 3)])
    assert drop_noise_lines(text) == "hello world\nkeep"


def test_drop_noise_lines_all_noise():
    """An all-noise page yields empty text."""
    assert drop_noise_lines(tsv([(10.0, "x", 1)])) == ""


# ── tesseract_transcribe integration (monkeypatched subprocess) ───────────

def _fake_run_factory(ots_tsv: str, sau_tsv: str):
    """Build a fake subprocess.run returning the canned TSVs by variant tag."""
    calls: list = []

    def fake_run(cmd, **kw):
        """Record the command; return the variant's canned TSV."""
        calls.append(cmd)
        name = Path(cmd[1]).name
        stdout = sau_tsv if "_sau" in name else ots_tsv
        return SimpleNamespace(returncode=0, stdout=stdout)

    return fake_run, calls


def _make_pdf_page(tmp_path):
    """Write a one-page text PDF for the transcribe tests."""
    pdf = tmp_path / "page.pdf"
    pdf.write_bytes(make_pdf([{"text": "The quick brown fox jumps over the lazy dog. " * 8}]))
    return pdf


def test_transcribe_low_confidence_retries_with_sauvola(tmp_path, monkeypatch,
                                                        pypdfium2_available):
    """Otsu below the confidence floor triggers the Sauvola retry; the better
    result is kept and its noise lines are dropped."""
    pdf = _make_pdf_page(tmp_path)
    ots = tsv([(50.0, "weak", 1), (55.0, "text", 1)])          # mean 52.5 < 90
    sau = tsv([(96.0, "strong", 1), (95.0, "text", 1),         # mean 95.5 >= 90
                (25.0, "stampnoise", 2)])                        # noise line dropped
    fake, calls = _fake_run_factory(ots, sau)
    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake)

    result = consensus.tesseract_transcribe(pdf, 1, 24)
    assert result == "strong text"
    assert len(calls) == 2
    assert "_ots" in Path(calls[0][1]).name
    assert "_sau" in Path(calls[1][1]).name


def test_transcribe_high_confidence_runs_once(tmp_path, monkeypatch,
                                              pypdfium2_available):
    """Otsu at/above the floor: no retry; noise lines still dropped.

    The retry signal is the mean over ALL word rows (roadmap 53: "mean page
    confidence"), so the fixture needs enough high-confidence words to hold
    the mean at/above the floor despite the noise line: (99x9 + 15)/10 = 90.6.
    """
    pdf = _make_pdf_page(tmp_path)
    # The retry signal is the mean over ALL word rows (roadmap 53: "mean page
    # confidence"), so the fixture needs enough high-confidence words to hold
    # the mean at/above the floor despite the noise line: (99*9 + 15)/10 = 90.6.
    ots = tsv([(99.0, w, 1) for w in ("solid", "text", "alpha", "beta",
                                      "gamma", "delta", "eps", "zeta", "eta")]
              + [(15.0, "garbage", 2)])
    fake, calls = _fake_run_factory(ots, "")
    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake)

    result = consensus.tesseract_transcribe(pdf, 1, 24)
    assert result == "solid text alpha beta gamma delta eps zeta eta"
    assert len(calls) == 1


def test_transcribe_subprocess_failure_returns_none(tmp_path, monkeypatch,
                                                    pypdfium2_available):
    """A non-zero tesseract exit is a warning, never an exception."""
    pdf = _make_pdf_page(tmp_path)

    def fake_run(cmd, **kw):
        """Always fail."""
        return SimpleNamespace(returncode=1, stdout="")

    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/fake/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake_run)
    assert consensus.tesseract_transcribe(pdf, 1, 24) is None


def test_transcribe_no_tesseract_binary(tmp_path, monkeypatch):
    """No tesseract on PATH -> None (the gate degrades)."""
    pdf = _make_pdf_page(tmp_path)
    monkeypatch.setattr(consensus.shutil, "which", lambda name: None)
    assert consensus.tesseract_transcribe(pdf, 1, 24) is None