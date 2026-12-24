"""Real tests for the package __init__ lazy-import surface."""

import pdfs_to_epub


def test_run_pipeline_lazy_import():
    from pdfs_to_epub import run_pipeline
    assert callable(run_pipeline)


def test_make_epub_lazy_import():
    from pdfs_to_epub import make_epub
    assert callable(make_epub)


def test_unknown_attribute_raises():
    import pytest
    with pytest.raises(AttributeError):
        pdfs_to_epub.does_not_exist  # noqa: B018


def test_top_level_exports_present():
    for name in ("detect_hardware", "auto_parallel", "auto_batch_size",
                 "extract_pdf_meta", "inject_metadata", "load_settings",
                 "save_settings", "validate_settings", "cli_settings_json",
                 "SETTINGS_FILE", "parse_settings", "resolve_context"):
        assert hasattr(pdfs_to_epub, name), name
