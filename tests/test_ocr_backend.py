"""Hermetic tests for the OCR backend abstraction (ocr.py) — no GPU, no surya_ocr."""

from pathlib import Path

import pytest
from helpers import fake_backend, no_conda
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
    assert backend.calls and backend.calls[0]["pdf_path"] == pdf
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


def test_process_pdf_zero_byte_md_reruns_ocr(tmp_path):
    """B31: a zero-byte Markdown file does not count as converted.

    The skip rule is non-empty Markdown everywhere (md_exists_nonempty —
    the same owner as resolve_resume and the CLI count); a zero-byte md
    (crash mid-write) re-runs OCR instead of returning "skipped".
    """
    from pdfs_to_epub.pipeline import process_pdf

    register_backend(fake_backend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = _touch(src / "doc.pdf")
        out = tmp_path / "out"
        out.mkdir()
        # Crash mid-write: the md file exists but is empty.
        empty_md = out / "doc" / "doc.md"
        empty_md.parent.mkdir(parents=True)
        empty_md.write_text("")
        result = process_pdf(
            pdf, src, out, 1, 96, 2, True, False, False, backend="fake",
        )
        assert result["already_converted"] is False
        assert result["status"] == "converted"  # re-OCRed, not skipped
    finally:
        _BACKENDS.pop("fake", None)


def test_process_pdf_truncated_md_not_already_converted(tmp_path):
    """Roadmap 123: the already_converted check integrity-tests the Markdown
    (md_intact on top of md_exists_nonempty) — a non-empty-but-truncated md
    is not "already converted", so layer 2 re-OCRs instead of silently
    re-skipping what the resume demotion caught (same shape as B31's
    zero-byte rule, one level up)."""
    from pdfs_to_epub.pipeline import process_pdf

    register_backend(fake_backend())
    try:
        src = tmp_path / "src"
        src.mkdir()
        pdf = _touch(src / "doc.pdf")
        out = tmp_path / "out"
        out.mkdir()
        # Crash mid-write: the md exists, non-empty, but cut mid-multibyte.
        md = out / "doc" / "doc.md"
        md.parent.mkdir(parents=True)
        raw = "# café\n".encode()
        md.write_bytes(raw[: raw.index(b"\xc3\xa9") + 1])  # keep the lead byte only
        result = process_pdf(
            pdf, src, out, 1, 96, 2, True, False, False, backend="fake",
        )
        assert result["already_converted"] is False
        assert result["status"] == "converted"  # re-OCRed, not skipped
    finally:
        _BACKENDS.pop("fake", None)


def test_validate_settings_marker_falls_back_to_surya():
    """Legacy "marker" name is not registered; falls back to the default backend."""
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

    f = tmp_path / "settings.yml"
    f.write_text("ocr_backend: surya\n")
    assert cli_settings_json(f)["ocr_backend"] == "surya"

    f.write_text("ocr_backend: \"\"\n")
    assert cli_settings_json(f)["ocr_backend"] == "surya"


def test_backend_fallback_chain_unknown_then_surya(tmp_path):
    """Fallback chain, one place: unknown backend -> ValueError (exit-2 contract);
    unavailable non-surya backend -> warning, never raises; valid surya -> clean."""
    from pdfs_to_epub.ocr import backend_unavailable_warning, get_backend, resolve_backend_name
    # Legacy/unknown names: resolve falls back to default resolution only by name,
    # get_backend raises on unknown — that is the exit-2 contract.
    try:
        get_backend("marker_single")
        raised = False
    except ValueError:
        raised = True
    assert raised
    assert resolve_backend_name({"ocr_backend": "marker_single"}) == "marker_single"
    # Non-surya unavailable backend: warning, never an exception.
    warn = backend_unavailable_warning("bogus", backend=None)
    assert warn and "not available" in warn
    # surya path never warns.
    assert backend_unavailable_warning("surya", backend=None) is None


def test_cli_backend_flag_persists_and_exit_2(tmp_path, monkeypatch):
    """--backend persists to settings.yml (single key, rest of file intact).

    B71: both rcs are asserted under no_conda — the second main() run fails
    on the missing source directory (exit 1), and that rc was previously
    assigned but never checked (dead).
    """
    import yaml

    import pdfs_to_epub.cli as cli
    no_conda(monkeypatch)
    sfile = tmp_path / "settings.yml"
    sfile.write_text("parallel: 2\ndpi: 100\n")
    # unknown backend -> error path (exit 2), no persistence attempted
    rc = cli.main(["--backend", "bogus", str(tmp_path)])
    assert rc == 2
    # known backend persists to the settings file; the pipeline run fails on
    # the missing source dir — rc 1, pinned (B71), and the persist happened.
    rc = cli.main(["--backend", "surya", "--settings", str(sfile), str(tmp_path / "empty")])
    assert rc == 1
    assert sfile.exists()
    raw = yaml.safe_load(sfile.read_text())
    assert raw["ocr_backend"] == "surya"
    assert raw["parallel"] == 2
