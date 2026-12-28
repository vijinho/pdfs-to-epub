"""Regression test: the CLI must import on a bare install (no optional extras).

pip install pdfs-to-epub must work without the `metadata` extra — no top-level
pip-pdfium2 imports anywhere in the CLI chain.
"""

import subprocess
import sys

_BLOCK = """
import sys

class _Blocker:
    def find_spec(self, name, path=None, target=None):
        # Modern finder protocol (find_module/load_module were removed in
        # py3.12 — a blocker using them silently never blocks).
        if name == "pypdfium2" or name.startswith("pypdfium2."):
            raise ImportError("pypdfium2 blocked by test")
        return None

sys.meta_path.insert(0, _Blocker())
import pdfs_to_epub.cli
import pdfs_to_epub.pipeline
print("IMPORTS_OK")
"""


def test_cli_imports_without_pypdfium2():
    """Bare-install import chain (cli → cover/metadata → pypdfium2) never touches pypdfium2."""
    proc = subprocess.run(
        [sys.executable, "-c", _BLOCK],
        capture_output=True, text=True, timeout=60,
    )
    assert "IMPORTS_OK" in proc.stdout, proc.stderr
