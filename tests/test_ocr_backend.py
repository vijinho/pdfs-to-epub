"""Hermetic tests for the OCR backend abstraction (ocr.py) — no GPU, no surya_ocr."""

from pathlib import Path

import pytest
from helpers import fake_backend
from helpers import touch_pdf as _touch

from pdfs_to_epub.ocr import (
    _BACKENDS,
    available_backends,
    get_backend,
    register_backend,
    resolve_backend_name,
)


def test_available_backends_defaults_to_surya():
    """Tests available backends defaults to surya."""
    assert "surya" in available_backends()


def test_get_backend_defaults_to_surya():
    """Tests get backend defaults to surya."""
    backend = get_backend()
    assert backend.name == "surya"


def test_get_backend_unknown_raises():
    """Tests get backend unknown raises."""
    with pytest.raises(ValueError, match="unknown OCR backend"):
        get_backend("nonexistent-backend-xyz")


def test_resolve_backend_name_settings_beats_default():
    """Tests resolve backend name settings beats default."""
    assert resolve_backend_name(None) == "surya"
    assert resolve_backend_name({"ocr_backend": "something"}) == "something"
    assert resolve_backend_name({"ocr_backend": ""}) == "surya"


def test_registry_accepts_fake_backend():
    """Tests registry accepts fake backend."""
    register_backend(fake_backend())
    try:
        assert "fake" in available_backends()
        assert get_backend("fake").name == "fake"
    finally:
        _BACKENDS.pop("fake", None)


def test_pipeline_dispatches_through_backend(tmp_path):
    """run_single_pdf must route OCR through the selected backend, not surya directly."""
    from pdfs_to_epub.pipeline import run_single_pdf

    src = tmp_path / "src"
    src.mkdir()
    pdf = _touch(src / "book.pdf")
    out = tmp_path / "out"
    out.mkdir()

    backend = fake_backend()
    result = run_single_pdf(pdf, out, 4, 96, 2, backend=backend)

    assert result is not None and result["success"] is True
    assert backend.calls and backend.calls[0][0] == pdf
    assert Path(result["path"]).name == "book.md"


def test_pipeline_dispatches_by_name_string(tmp_path):
    """A plain backend name string must resolve through the factory."""
    from pdfs_to_epub.pipeline import run_single_pdf

    register_backend(fake_backend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = _touch(src / "doc.pdf")
        out = tmp_path / "out"
        out.mkdir()
        result = run_single_pdf(pdf, out, 1, 96, 1, backend="fake")
        assert result is not None and result["success"] is True
    finally:
        _BACKENDS.pop("fake", None)


def test_process_pdf_dispatches_through_backend(tmp_path):
    """Tests process pdf dispatches through backend."""
    from pdfs_to_epub.pipeline import process_pdf

    register_backend(fake_backend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = _touch(src / "doc.pdf")
        out = tmp_path / "out"
        out.mkdir()
        result = process_pdf(
            pdf, src, out, 1, 96, 2, True, False, False, backend="fake",
        )
        assert result["status"] == "converted"
        assert Path(result["md_file"]).exists()
    finally:
        _BACKENDS.pop("fake", None)


def test_validate_settings_marker_alias_falls_back_to_surya():
    """Legacy "marker" backend is remapped to the registered "surya" backend."""
    from pdfs_to_epub.settings import validate_settings

    assert validate_settings({"ocr_backend": "marker"})["ocr_backend"] == "surya"


def test_validate_settings_falls_back_on_unknown_backend():
    """Tests validate settings falls back on unknown backend."""
    from pdfs_to_epub.settings import validate_settings

    assert validate_settings({"ocr_backend": "nope-not-registered"})["ocr_backend"] == "surya"


def test_default_settings_includes_backend():
    """Tests default settings includes backend."""
    from pdfs_to_epub.settings import default_settings

    assert default_settings()["ocr_backend"] == "surya"


def test_cli_settings_json_includes_backend(tmp_path):
    """Tests cli settings json includes backend."""
    from pdfs_to_epub.settings import cli_settings_json

    f = tmp_path / "settings.yaml"
    f.write_text("ocr_backend: surya\n")
    assert cli_settings_json(f)["ocr_backend"] == "surya"

    f.write_text("ocr_backend: \"\"\n")
    assert cli_settings_json(f)["ocr_backend"] == "surya"
