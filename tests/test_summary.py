"""Tests for the copy/paste-ready run summary (markdown + --json)."""

import json
from pathlib import Path

from helpers import layout, no_conda, settings_file

from pdfs_to_epub.cli import _markdown_summary, _run_summary, main

_SRC = Path("/tmp/fake-src")


def _rows(table: str) -> list[str]:
    return [ln for ln in table.splitlines() if ln.startswith("|")]


def test_run_summary_fields():
    s = _run_summary(
        source=_SRC, single_pdf=None, pages_raw="1-3",
        total=2, converted=1, skipped=1, failures=[], epub_failures=0,
        window_count=1, wall_seconds=12.34, backend_name="surya",
        gpu="Test GPU", vram=8192, cores=8, gpu_enabled=True,
        backend_lib="/lib/libggml-cuda.so", python_ver="3.12.0",
        date="2026-12-28 00:00:00",
    )
    assert s["total"] == 2 and s["converted"] == 1
    assert s["failed"] == 0 and s["window_count"] == 1
    assert s["wall_seconds"] == 12.3
    assert s["backend"] == "surya"
    assert s["backend_lib"] == "/lib/libggml-cuda.so"


def test_markdown_summary_table_shape():
    s = _run_summary(
        source=_SRC, single_pdf=None, pages_raw=None,
        total=1, converted=1, skipped=0, failures=[], epub_failures=0,
        window_count=1, wall_seconds=1.5, backend_name="surya",
        gpu="Test GPU", vram=8192, cores=8, gpu_enabled=True,
        backend_lib=None, python_ver="3.12.0", date="2026-12-28 00:00:00",
    )
    md = _markdown_summary(s)
    rows = _rows(md)
    assert len(rows) == 3  # header, separator, one data row
    assert "Machine" in rows[0] and "Wall time" in rows[0]
    assert "(none found)" in md


def test_markdown_summary_marks_gpu_disabled():
    s = _run_summary(
        source=_SRC, single_pdf=None, pages_raw=None,
        total=1, converted=1, skipped=0, failures=[], epub_failures=0,
        window_count=0, wall_seconds=1.0, backend_name="surya",
        gpu="Test GPU", vram=8192, cores=8, gpu_enabled=False,
        backend_lib=None, python_ver="3.12.0", date="2026-12-28 00:00:00",
    )
    md = _markdown_summary(s)
    assert "GPU not enabled" in md


def test_markdown_summary_energy_line():
    """The summary appends an energy line when power measurements exist (item 43)."""
    s = _run_summary(
        source=_SRC, single_pdf=None, pages_raw=None,
        total=1, converted=1, skipped=0, failures=[], epub_failures=0,
        window_count=0, wall_seconds=42.0, backend_name="surya",
        gpu="Test GPU", vram=8192, cores=8, gpu_enabled=True,
        backend_lib=None, python_ver="3.12.0", date="2026-12-28 00:00:00",
        power={"cpu_w": 30.0, "gpu_w": 20.0, "total_w": 50.0,
               "seconds": 72.0, "source": "rapl+nvidia"},
    )
    md = _markdown_summary(s)
    assert "Energy: 1.00 Wh (CPU 30.0 W + GPU 20.0 W avg) over 72.0 s" in md


def test_summary_power_key_stable_schema():
    """The summary carries the power key even when unmeasured; no energy line."""
    s = _run_summary(
        source=_SRC, single_pdf=None, pages_raw=None,
        total=1, converted=1, skipped=0, failures=[], epub_failures=0,
        window_count=0, wall_seconds=1.0, backend_name="surya",
        gpu="Test GPU", vram=8192, cores=8, gpu_enabled=True,
        backend_lib=None, python_ver="3.12.0", date="2026-12-28 00:00:00",
    )
    assert s["power"] is None
    assert "Energy:" not in _markdown_summary(s)


def test_dry_run_prints_markdown_summary(monkeypatch, capsys, tmp_path):
    no_conda(monkeypatch)
    src, out, pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    out_txt = capsys.readouterr().out
    assert rc == 0
    assert "## Run summary" in out_txt
    # The Markdown summary carries the results table — pin the header row;
    # the machine cell is host-dependent, so its value is not pinned.
    assert "| Machine |" in out_txt


def test_dry_run_json_payload_carries_summary(monkeypatch, capsys, tmp_path):
    no_conda(monkeypatch)
    src, out, pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path)
    rc = main(["--dry-run", "--json", "--settings", str(sfile), str(src), str(out)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 0
    summary = data["summary"]
    for key in ("machine", "date", "sample", "pages", "total", "converted",
                "skipped", "failed", "epub_failures", "window_count",
                "wall_seconds", "backend", "gpu", "gpu_enabled", "backend_lib", "python"):
        assert key in summary
    assert data["total"] == summary["total"]
