"""B2: quality_report aggregates low-confidence blocks."""

from pdfs_to_epub.surya_worker import quality_report


def test_low_confidence_blocks_reported():
    results = {
        "doc": [
            {"page": 0, "blocks": [
                {"label": "text", "reading_order": 0, "confidence": 0.95, "bbox": [0, 0, 1, 1]},
                {"label": "text", "reading_order": 1, "confidence": 0.55, "bbox": [1, 1, 2, 2]},
                {"label": "text", "reading_order": 2, "confidence": 0.70, "bbox": [2, 2, 3, 3]},
            ]},
            {"page": 1, "blocks": [
                {"label": "table", "reading_order": 0, "confidence": 0.40, "bbox": None},
            ]},
        ]
    }
    report = quality_report(results, "doc", threshold=0.80)
    assert report["threshold"] == 0.80
    assert report["total_blocks"] == 4
    assert report["low_count"] == 3
    pages = {b["page"] for b in report["low_confidence"]}
    assert pages == {0, 1}
    assert report["low_confidence"][0]["confidence"] == 0.55


def test_missing_confidence_ignored():
    results = {"doc": [{"page": 0, "blocks": [{"label": "text", "reading_order": 0}]}]}
    report = quality_report(results, "doc")
    assert report["total_blocks"] == 0
    assert report["low_confidence"] == []


def test_skipped_and_error_blocks_ignored():
    results = {"doc": [{"page": 0, "blocks": [
        {"label": "text", "reading_order": 0, "skipped": True, "confidence": 0.10},
        {"label": "text", "reading_order": 1, "error": True, "confidence": 0.10},
    ]}]}
    report = quality_report(results, "doc")
    assert report["total_blocks"] == 0
