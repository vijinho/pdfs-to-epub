"""Regression test: the CLI must import on a bare install (no optional extras).

pip install pdfs-to-epub must work without the `metadata` extra — no top-level
pip-pdfium2 imports anywhere in the CLI chain.
"""

import subprocess
import sys

_BLOCK = """
import sys

class _Blocker:
    def find_module(self, name, path=None):
        if name.startswith("pypdfium2"):
            return self
        return None
    def load_module(self, name):
        raise ImportError("pypdfium2 blocked by test")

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
