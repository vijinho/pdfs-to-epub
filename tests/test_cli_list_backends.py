"""--list-backends: CLI flag inventory of registered OCR backends."""

import json

import pdfs_to_epub.ocr as ocr_mod
from pdfs_to_epub.cli import main


def _fake_availability(monkeypatch):
    """Patch cheap availability probes so no real env/GPU is touched."""
    import pdfs_to_epub.surya_worker as sw

    monkeypatch.setattr(sw, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(ocr_mod, "get_backend", lambda name=None: type("B", (), {"name": name or "stub", "is_available": lambda self: True})())


class TestListBackends:
    def test_human_output_lists_default_and_all_backends(self, monkeypatch, capsys):
        _fake_availability(monkeypatch)
        rc = main(["--list-backends"])
        out = capsys.readouterr().out
        assert rc == 0
        assert "surya" in out
        assert "surya" in out and "*surya" in out  # default marked

    def test_json_output_parses(self, monkeypatch, capsys):
        _fake_availability(monkeypatch)
        rc = main(["--list-backends", "--json"])
        data = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert data["default"] == "surya"
        names = {b["name"] for b in data["backends"]}
        assert names == {"surya"}
        assert all(b["available"] for b in data["backends"])

    def test_availability_false_reported(self, monkeypatch, capsys):
        import pdfs_to_epub.surya_worker as sw

        monkeypatch.setattr(sw, "surya_ocr_path", lambda: None)
        monkeypatch.setattr(
            ocr_mod, "get_backend",
            lambda name=None: type("B", (), {"name": name or "stub", "is_available": lambda self: False})(),
        )
        rc = main(["--list-backends", "--json"])
        data = json.loads(capsys.readouterr().out)
        assert rc == 0
        assert all(not b["available"] for b in data["backends"])



class TestOcrBackendFlag:
    def test_flag_overrides_settings_default(self, monkeypatch, capsys, tmp_path):
        """--ocr-backend flag wins over settings.yml."""
        from helpers import fake_hw, no_conda, no_epubs, touch_pdf
        from helpers import settings_file as mk_settings

        import pdfs_to_epub.pipeline as pipeline

        no_conda(monkeypatch)
        no_epubs(monkeypatch)
        monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
        touch_pdf(tmp_path / "src" / "x.pdf")
        settings = mk_settings(tmp_path, "ocr_backend: surya\n")
        rc = main(["--dry-run", "--settings", str(settings),
                   "--ocr-backend", "surya",
                   str(tmp_path / "src"), str(tmp_path / "out")])
        out = capsys.readouterr().out
        assert rc == 0
        assert "OCR:       surya" in out

    def test_flag_unknown_backend_exits_2(self, capsys, tmp_path):
        """An unknown --ocr-backend is an exit-2 contract error."""
        # --settings pins the settings source — without it main() reads the
        # real home settings.yml (a machine-dependent leak).
        from helpers import settings_file as mk_settings

        settings = mk_settings(tmp_path, "ocr_backend: surya\n")
        rc = main(["--ocr-backend", "bogus", "--dry-run", "--settings", str(settings), str(tmp_path)])
        assert rc == 2
        err = capsys.readouterr().err
        assert "unknown OCR backend" in err
