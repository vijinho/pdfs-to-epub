"""Static-asset test (item 15): repo assets the GUI/docker rely on must exist.

Docker copies only pdfs_to_epub/ — the CLI path must never depend on repo
assets. The GUI font assets are checked here so a broken build is caught
before the container even runs.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def test_font_assets_present():
    fonts = ROOT / "assets" / "fonts"
    assert fonts.is_dir()
    assert (fonts / "Sora-Regular.ttf").is_file()
    assert (fonts / "IntelOneMono-Regular.ttf").is_file()
    assert (fonts / "OFL.txt").is_file()


def test_package_imports_without_repo_assets(monkeypatch):
    """The pdfs_to_epub CLI package must import with no assets/ directory."""
    import shutil
    assets = ROOT / "assets"
    backup = ROOT / ".assets_backup_test"
    if assets.exists():
        shutil.move(str(assets), str(backup))
    try:
        import importlib

        import pdfs_to_epub
        importlib.reload(pdfs_to_epub)
        from pdfs_to_epub import cli, pipeline  # noqa: F401
    finally:
        if backup.exists():
            shutil.move(str(backup), str(assets))
