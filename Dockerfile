# syntax=docker/dockerfile:1
# pdfs-to-epub — containerized OCR → Markdown → EPUB3 pipeline.
#
# What it gives you: python 3.12 + surya-ocr (llama.cpp ROCm/Metal build is
# NOT bundled — the container uses the pip `surya-ocr` wheel + torch, CPU/GPU
# depending on the host GPU passthrough) + pandoc + pypdfium2 + the CLI.
#
# The container is for the CLI (pdfs-to-epub), not the PySide6 GUI — the GUI
# intentionally needs a display and stays on the host.
#
# Build:  docker build -t pdfs-to-epub .
# Run:    docker compose run --rm pdfs-to-epub /data/input /data/output

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# pandoc (EPUB builder) + fonts for cover rendering + surya_ocr runtime deps
RUN apt-get update && apt-get install -y --no-install-recommends \
        pandoc \
        libgl1 libglib2.0-0 \
        fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

# Runtime deps: core package + metadata extra (pypdfium2). Declared in
# pyproject.toml; the CI/release lockfile covers CI installs.
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY pdfs_to_epub/ ./pdfs_to_epub/
RUN pip install --no-cache-dir -e '.[metadata]'

# OCR engine (surya_ocr CLI) — torch is pulled in transitively.
# NOTE: surya-ocr is not pip-installable on all Python/platform combos; the
# host conda env (./setup.sh) remains the reference path. The container path
# targets the stock PyPI wheel.
RUN pip install --no-cache-dir surya-ocr

# Entrypoint: the CLI (GUI is a host concern — needs a display)
ENTRYPOINT ["pdfs-to-epub"]
CMD ["--help"]
