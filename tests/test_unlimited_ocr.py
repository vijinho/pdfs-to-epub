"""unlimited_ocr backend: contract tests (availability, failure paths, happy path)."""

import sys
import types

import pytest

from pdfs_to_epub.unlimited_ocr_worker import UnlimitedOcrBackend


class FakeBitmap:
    def __init__(self, w=100, h=100):
        self.width, self.height = w, h

    def to_pil(self):
        class Img:
            def save(self, path):
                with open(path, "wb") as f:
                    f.write(b"png")
        return Img()


class FakePage:
    def __init__(self):
        pass

    def render(self, scale=1.0):
        return FakeBitmap()


def _fake_pypdfium2(pages=2):
    mod = types.ModuleType("pypdfium2")

    class PdfDocument:
        def __init__(self, path):
            self.path = path

        def __len__(self):
            return pages

        def __getitem__(self, i):
            return FakePage()

        def close(self):
            pass

    mod.PdfDocument = PdfDocument
    return mod


class FakeTorch(types.ModuleType):
    def __init__(self, cuda=True):
        super().__init__("torch")
        self.cuda = types.SimpleNamespace(is_available=lambda: cuda)
        self.bfloat16 = "bf16"


class FakeModel:
    def __init__(self, text="# Title\n\nBody text", ntok=10):
        self.text = text
        self.ntok = ntok
        self.calls = []

    def infer(self, tokenizer, image_file=None, prompt=None, output_path=None, **kwargs):
        self.calls.append(("infer", image_file))
        return self.text

    def infer_multi(self, tokenizer, image_files=None, prompt=None, output_path=None, **kwargs):
        self.calls.append(("infer_multi", list(image_files)))
        return self.text, self.ntok

    def eval(self):
        return self

    def cuda(self):
        return self


class FakeTokenizer:
    pass


def _fake_transformers(model):
    mod = types.ModuleType("transformers")
    mod.AutoTokenizer = types.SimpleNamespace(
        from_pretrained=lambda *a, **k: FakeTokenizer())
    mod.AutoModel = types.SimpleNamespace(
        from_pretrained=lambda *a, **k: model)
    return mod


def _install_fakes(monkeypatch, model, cuda=True, pages=2):
    monkeypatch.setitem(sys.modules, "torch", FakeTorch(cuda))
    monkeypatch.setitem(sys.modules, "transformers", _fake_transformers(model))
    monkeypatch.setitem(sys.modules, "pypdfium2", _fake_pypdfium2(pages))


@pytest.fixture(autouse=True)
def _clear_model_cache():
    import pdfs_to_epub.unlimited_ocr_worker as u
    u._MODEL_CACHE.clear()
    yield
    u._MODEL_CACHE.clear()


class TestAvailability:
    def test_unavailable_when_deps_missing(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "torch", None)
        monkeypatch.setitem(sys.modules, "transformers", None)
        assert UnlimitedOcrBackend().is_available() is False

    def test_unavailable_without_cuda(self, monkeypatch):
        _install_fakes(monkeypatch, FakeModel(), cuda=False)
        assert UnlimitedOcrBackend().is_available() is False

    def test_available(self, monkeypatch):
        _install_fakes(monkeypatch, FakeModel(), cuda=True)
        assert UnlimitedOcrBackend().is_available() is True


class TestRun:
    def test_missing_pdf_returns_none(self, tmp_path):
        b = UnlimitedOcrBackend()
        assert b.run(tmp_path / "nope.pdf", tmp_path, parallel=1, dpi=150) is None

    def test_multi_page_uses_infer_multi(self, monkeypatch, tmp_path):
        model = FakeModel()
        _install_fakes(monkeypatch, model, pages=3)
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        md = UnlimitedOcrBackend().run(pdf, tmp_path / "out", parallel=1, dpi=150)
        assert md is not None and md.name == "doc.md"
        assert md.read_text() == "# Title\n\nBody text"
        assert model.calls and model.calls[0][0] == "infer_multi"
        assert len(model.calls[0][1]) == 3

    def test_single_page_uses_infer(self, monkeypatch, tmp_path):
        model = FakeModel(text="single")
        _install_fakes(monkeypatch, model, pages=1)
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        md = UnlimitedOcrBackend().run(pdf, tmp_path / "out", parallel=1, dpi=150)
        assert md.read_text() == "single"
        assert model.calls[0][0] == "infer"

    def test_empty_output_returns_none(self, monkeypatch, tmp_path):
        model = FakeModel(text="   ")
        _install_fakes(monkeypatch, model, pages=1)
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        assert UnlimitedOcrBackend().run(pdf, tmp_path / "out", parallel=1, dpi=150) is None

    def test_inference_exception_returns_none(self, monkeypatch, tmp_path):
        class BadModel(FakeModel):
            def infer_multi(self, tokenizer, image_files=None, prompt=None, output_path=None, **kwargs):
                raise RuntimeError("boom")

        _install_fakes(monkeypatch, BadModel(), pages=3)
        pdf = tmp_path / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        assert UnlimitedOcrBackend().run(pdf, tmp_path / "out", parallel=1, dpi=150) is None

    def test_fallback_per_page_when_no_infer_multi(self, monkeypatch, tmp_path):
        # Delete the class attribute to simulate a v1 model without infer_multi
        saved = FakeModel.infer_multi
        del FakeModel.infer_multi
        try:
            _install_fakes(monkeypatch, FakeModel(text="x"), pages=2)
            pdf = tmp_path / "doc.pdf"
            pdf.write_bytes(b"%PDF-1.4 fake")
            md = UnlimitedOcrBackend().run(pdf, tmp_path / "out", parallel=1, dpi=150)
            assert md is not None
        finally:
            FakeModel.infer_multi = saved
