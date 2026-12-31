"""Shared literals for the pdfs-to-epub pipeline."""

CONDA_ENV = "pdfs-to-epub"
COVER_DPI = 150
PANDOC_TIMEOUT_S = 1800
EPUBCHECK_TIMEOUT = 60  # epubcheck subprocess timeout — build-time validation + corpus audit

# Audit-mode triage exit codes (corpus_verify + repair): 0 clean, 1
# findings present, 2 usage/audit error.
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2
