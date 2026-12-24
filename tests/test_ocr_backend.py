"""Hermetic tests for the OCR backend abstraction (ocr.py) — no GPU, no marker_single."""

from pathlib import Path

import pytest

from pdfs_to_epub.ocr import (
    _BACKENDS,
    available_backends,
    get_backend,
    register_backend,
    resolve_backend_name,
)


class FakeBackend:
    name = "fake"

    def __init__(self):
        self.calls = []

    def is_available(self):
        return True

    def run(self, pdf_path, output_dir, *, parallel, dpi, detector_batch_size,
            cpu_cores=None, keep_alive=True, progress_cb=None):
        self.calls.append((pdf_path, parallel, dpi, detector_batch_size, cpu_cores, keep_alive))
        md = Path(output_dir) / pdf_path.stem / f"{pdf_path.stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# FAKE OCR\n")
        return md


def test_available_backends_defaults_to_marker():
    assert "marker" in available_backends()


def test_get_backend_defaults_to_marker():
    backend = get_backend()
    assert backend.name == "marker"


def test_get_backend_unknown_raises():
    with pytest.raises(ValueError, match="unknown OCR backend"):
        get_backend("nonexistent-backend-xyz")


def test_resolve_backend_name_cli_beats_settings_beats_default():
    assert resolve_backend_name(None, None) == "marker"
    assert resolve_backend_name({"ocr_backend": "something"}, None) == "something"
    assert resolve_backend_name({"ocr_backend": "settings-backend"}, "cli-backend") == "cli-backend"
    assert resolve_backend_name({"ocr_backend": ""}, None) == "marker"


def test_registry_accepts_fake_backend():
    register_backend(FakeBackend())
    try:
        assert "fake" in available_backends()
        assert get_backend("fake").name == "fake"
    finally:
        _BACKENDS.pop("fake", None)


def test_pipeline_dispatches_through_backend(tmp_path):
    """run_single_pdf must route OCR through the selected backend, not marker directly."""
    from pdfs_to_epub.pipeline import run_single_pdf

    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    out = tmp_path / "out"
    out.mkdir()

    backend = FakeBackend()
    result = run_single_pdf(pdf, out, 4, 96, 8, 2, backend=backend)

    assert result is not None and result["success"] is True
    assert backend.calls and backend.calls[0][0] == pdf
    assert Path(result["path"]).name == "book.md"


def test_pipeline_dispatches_by_name_string(tmp_path):
    """A plain backend name string must resolve through the factory."""
    from pdfs_to_epub.pipeline import run_single_pdf

    register_backend(FakeBackend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = src / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = tmp_path / "out"
        out.mkdir()
        result = run_single_pdf(pdf, out, 1, 96, 1, 1, backend="fake")
        assert result is not None and result["success"] is True
    finally:
        _BACKENDS.pop("fake", None)


def test_process_pdf_dispatches_through_backend(tmp_path):
    from pdfs_to_epub.pipeline import process_pdf

    register_backend(FakeBackend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = src / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = tmp_path / "out"
        out.mkdir()
        result = process_pdf(
            pdf, src, out, 1, 96, 1, 2, True, False, False, backend="fake",
        )
        assert result["status"] == "converted"
        assert Path(result["md_file"]).exists()
    finally:
        _BACKENDS.pop("fake", None)


def test_validate_settings_keeps_known_backend():
    from pdfs_to_epub.settings import validate_settings

    assert validate_settings({"ocr_backend": "marker"})["ocr_backend"] == "marker"


def test_validate_settings_falls_back_on_unknown_backend():
    from pdfs_to_epub.settings import validate_settings

    assert validate_settings({"ocr_backend": "nope-not-registered"})["ocr_backend"] == "marker"


def test_default_settings_includes_backend():
    from pdfs_to_epub.settings import default_settings

    assert default_settings()["ocr_backend"] == "marker"


def test_cli_settings_json_includes_backend(tmp_path):
    from pdfs_to_epub.settings import cli_settings_json

    f = tmp_path / "settings.yaml"
    f.write_text("ocr_backend: marker\n")
    assert cli_settings_json(f)["ocr_backend"] == "marker"

    f.write_text("ocr_backend: \"\"\n")
    assert cli_settings_json(f)["ocr_backend"] == "marker"
