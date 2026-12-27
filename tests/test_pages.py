"""Tests for the --pages range option (1-indexed, inclusive)."""

import pytest

from pdfs_to_epub.validation import pages_to_surya_string, parse_pages_range


def test_parse_single_page():
    assert parse_pages_range("5") == [5]


def test_parse_range_expands_inclusive():
    assert parse_pages_range("1-3") == [1, 2, 3]


def test_parse_mixed_and_dedup_sorted():
    assert parse_pages_range("3,1-2,2") == [1, 2, 3]


def test_parse_rejects_bad_input():
    for bad in ("", "0", "0-5", "5-1", "1-", "a", "1-0"):
        with pytest.raises(ValueError):
            parse_pages_range(bad)


def test_parse_rejects_empty_selection():
    with pytest.raises(ValueError):
        parse_pages_range("  ,  ")


def test_surya_string_converts_to_zero_indexed():
    assert pages_to_surya_string([1, 2, 3, 5]) == "0-2,4"


def test_surya_string_collapses_runs():
    assert pages_to_surya_string(parse_pages_range("1-50,83")) == "0-49,82"


def test_surya_string_single():
    assert pages_to_surya_string([7]) == "6"


def test_cli_rejects_bad_pages(monkeypatch, tmp_path, capsys):
    """Bad --pages value fails loudly (exit 2) before any work starts."""
    from helpers import fake_hw, no_conda, no_epubs, touch_pdf

    import pdfs_to_epub.pipeline as pipeline
    from pdfs_to_epub.cli import main
    no_conda(monkeypatch)
    no_epubs(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    monkeypatch.setattr(pipeline, "process_pdf", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must bail before conversion")))
    touch_pdf(tmp_path / "src" / "b.pdf")
    rc = main(["--pages", "0-5", str(tmp_path / "src"), str(tmp_path / "out")])
    assert rc == 2


def test_remap_page_numbers_maps_results_to_original_pages():
    """surya renumbers pages 1..N in processed order; remap restores original numbers."""
    from pdfs_to_epub.surya_worker import _remap_page_numbers
    results = {"book": [{"page": 1}, {"page": 2}, {"page": 3}]}
    _remap_page_numbers(results, "book", [10, 20, 30])
    assert [p["page"] for p in results["book"]] == [10, 20, 30]


def test_remap_page_numbers_noncontiguous_range():
    """Remap survives a non-contiguous range (e.g. 1,83 → 0-indexed 0,82)."""
    from pdfs_to_epub.surya_worker import _remap_page_numbers
    results = {"book": [{"page": 1}, {"page": 2}]}
    _remap_page_numbers(results, "book", [1, 83])
    assert [p["page"] for p in results["book"]] == [1, 83]


def test_remap_page_numbers_tolerates_missing_results():
    """Missing/empty results payload is a no-op, not a crash."""
    from pdfs_to_epub.surya_worker import _remap_page_numbers
    payload = {"other": [{"page": 1}]}
    _remap_page_numbers(payload, "book", [1, 2])
    assert payload == {"other": [{"page": 1}]}
