"""easyocr backend: contract tests (imports, availability, failure paths, happy path)."""

import sys
import types

import pytest

from pdfs_to_epub.easyocr_worker import MIN_CONFIDENCE, EasyOcrBackend


class FakeBitmap:
    def __init__(self, w=100, h=100):
        self.width, self.height = w, h
        self.stride = w * 3
        self.buffer = bytes(w * 3 * h)


class FakeDoc:
    def __init__(self, pages=1):
        self.pages = pages

    def __len__(self):
        return self.pages

    def __getitem__(self, i):
        return self

    def render(self, scale):
        return FakeBitmap()


def _fake_easyocr(lines, conf=0.9):
    """Fake easyocr module: Reader returns the given (text, conf) lines."""
    mod = types.ModuleType("easyocr")

    class Reader:
        def __init__(self, langs, gpu=False):
            self.langs = langs

        def readtext(self, rgb):
            return [(None, t, c) for t, c in lines]

    mod.Reader = Reader
    return mod


def _fake_pypdfium2():
    mod = types.ModuleType("pypdfium2")

    class PdfDocument:
        def __init__(self, path):
            self.path = path

        def __len__(self):
            return 1

        def __getitem__(self, i):
            return FakeDoc(1)

    mod.PdfDocument = PdfDocument
    return mod


def _install_fakes(monkeypatch, easyocr_lines, conf=0.9, pages=1):
    monkeypatch.setitem(sys.modules, "easyocr", _fake_easyocr(easyocr_lines, conf))
    monkeypatch.setitem(sys.modules, "pypdfium2", _fake_pypdfium2())


class TestAvailability:
    def test_unavailable_when_easyocr_missing(self, monkeypatch):
        """is_available() is False when easyocr cannot be imported."""
        monkeypatch.setitem(sys.modules, "easyocr", None)
        assert EasyOcrBackend().is_available() is False

    def test_available_when_importable(self, monkeypatch):
        """is_available() is True when the easyocr module imports."""
        _install_fakes(monkeypatch, [("x", 0.9)])
        assert EasyOcrBackend().is_available() is True


class TestRun:
    def test_returns_none_when_easyocr_missing(self, monkeypatch, tmp_path):
        """run() returns None (no crash) when easyocr is unimportable."""
        monkeypatch.setitem(sys.modules, "easyocr", None)
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        assert EasyOcrBackend().run(pdf, tmp_path, parallel=1, dpi=96) is None

    def test_returns_none_for_missing_pdf(self, monkeypatch, tmp_path):
        """run() returns None for a non-existent PDF."""
        _install_fakes(monkeypatch, [("x", 0.9)])
        assert EasyOcrBackend().run(tmp_path / "nope.pdf", tmp_path, parallel=1, dpi=96) is None

    def test_returns_none_when_reader_init_fails(self, monkeypatch, tmp_path):
        """run() returns None when easyocr's Reader init raises."""
        mod = types.ModuleType("easyocr")

        class Reader:
            def __init__(self, langs, gpu=False):
                raise RuntimeError("no native lib")

        mod.Reader = Reader
        monkeypatch.setitem(sys.modules, "easyocr", mod)
        monkeypatch.setitem(sys.modules, "pypdfium2", _fake_pypdfium2())
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        assert EasyOcrBackend().run(pdf, tmp_path, parallel=1, dpi=96) is None

    def test_happy_path_writes_markdown(self, monkeypatch, tmp_path):
        """run() writes the Markdown file and returns its path."""
        pytest.importorskip("numpy")
        _install_fakes(monkeypatch, [("hello", 0.9), ("world", 0.8)])
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = tmp_path / "out"
        out.mkdir()
        result = EasyOcrBackend().run(pdf, out, parallel=1, dpi=96)
        assert result is not None
        assert result.exists()
        assert "hello" in result.read_text()

    def test_low_confidence_lines_filtered(self, monkeypatch, tmp_path):
        """Lines below MIN_CONFIDENCE are dropped."""
        pytest.importorskip("numpy")
        _install_fakes(monkeypatch, [("keep", MIN_CONFIDENCE + 0.1), ("drop", MIN_CONFIDENCE - 0.1)])
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = tmp_path / "out"
        out.mkdir()
        result = EasyOcrBackend().run(pdf, out, parallel=1, dpi=96)
        assert result is not None
        text = result.read_text()
        assert "keep" in text
        assert "drop" not in text

    def test_progress_callback_invoked(self, monkeypatch, tmp_path):
        """progress_cb is called once per page."""
        pytest.importorskip("numpy")
        _install_fakes(monkeypatch, [("x", 0.9)])
        pdf = tmp_path / "book.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = tmp_path / "out"
        out.mkdir()
        fracs = []
        EasyOcrBackend().run(pdf, out, parallel=1, dpi=96, progress_cb=fracs.append)
        assert fracs == [1.0]
