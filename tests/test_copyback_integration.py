"""Real-rsync copy-back staging integration (roadmap 151).

The hermetic copy-back tests monkeypatch the subprocess seam, so the real
rsync surface — argv list, trailing-slash normalisation, *.lock/.checkpoint
exclusions, timeout — is never exercised end-to-end there. These tests run
the full staging→merge flow with real rsync against temp directories.
Opt-in: `pytest -m integration`; rsync is the only real dependency (no
GPU/conda — the copy-back mode is pure file work).
"""

import json
from pathlib import Path

import pytest

from pdfs_to_epub.cli import main
from pdfs_to_epub.progress import load_progress


def _write(root: Path, rel: str, content: str = "") -> Path:
    """Create a file (with parents) under root; returns the path."""
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _book_out(root: Path, rel: str, stem: str) -> Path:
    """Create a staged output dir <root>/<rel>/<stem>/ with the CLI's artifact
    set (epub + md); returns the dir."""
    d = root / rel / stem
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.epub").write_text(f"epub:{stem}", encoding="utf-8")
    (d / f"{stem}.md").write_text(f"# {stem}\n", encoding="utf-8")
    return d


@pytest.mark.integration
def test_copy_back_local_stage_real_rsync(tmp_path):
    """A bare local directory spec stages via real rsync — the exclusions
    travel nowhere — and the merge folds the done book into the production
    tree. Pins the real rsync surface end-to-end (roadmap 151; the hermetic
    tests monkeypatch the subprocess seam)."""
    # The worker's output tree: one done book + lock/checkpoint noise.
    src = tmp_path / "worker-out"
    _book_out(src, "Author/Book (1)", "book")
    _write(src, "Author/Book (1)/book.lock", "lock")
    _write(src, "Author/Book (1)/.checkpoint", "ckpt")
    _write(src, ".progress.json",
           json.dumps({"pdfs": {"Author/Book (1)/book.pdf": "done"}}))
    # The production tree: the library holds the source PDF.
    library = tmp_path / "library"
    _write(library, "Author/Book (1)/book.pdf", "pdf")
    staging = tmp_path / "staging"
    output = tmp_path / "output"
    output.mkdir()

    rc = main(["--copy-back", "--copy-back-stage", str(src),
               "--copy-back-staging", str(staging),
               "--copy-back-output", str(output),
               "--copy-back-library", str(library)])
    assert rc == 0
    # Exclusions honoured by the real rsync: neither file travelled.
    assert not (staging / "Author/Book (1)/book.lock").exists()
    assert not (staging / "Author/Book (1)/.checkpoint").exists()
    # The tree's contents staged, then merged into the production tree.
    assert (staging / "Author/Book (1)/book/book.epub").exists()
    assert (output / "Author/Book (1)/book/book.epub").exists()
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}