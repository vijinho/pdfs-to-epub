# settings.yml schema

Single YAML file consumed by both the CLI and the GUI (source of truth:
`pdfs_to_epub/settings.py`). `migrate_settings()` converges the file to this
schema (drops unknown keys, fills defaults, stamps `_version`); call it after
any manual edit.

Unknown keys are ignored: `validate_settings()` drops them on load and the
next save erases them from the file. The CLI names them in a startup warning
(one stderr line, warn-only — roadmap 114), so a typo'd key (e.g.
`parallelism` for `parallel`) is visible instead of silently doing nothing.

| Key | Type | Default | Notes |
|---|---|---|---|
| `running_hours_enabled` | bool | `false` | Gate conversion to the daily window |
| `start_hour` | int 0–23 | `0` | Window start (exclusive end handled by `stop_hour`) |
| `stop_hour` | int 0–23 | `8` | Window end |
| `parallel` | int 1–64 | hardware-derived | OCR inference workers (intra-book; the product `jobs` × `parallel` is the real GPU pressure — see the `jobs` row) |
| `jobs` | int 1–64 | `1` | Cross-PDF parallelism — the `--jobs` counterpart (roadmap 118); how many books the queue converts concurrently. The GUI worker and the CLI-without-flag read it. The product `jobs` × `parallel` is the real GPU pressure (concurrent OCR streams): a soft run-start warning surfaces when it exceeds twice the hardware's tier budget — guidance, never a cap (roadmap 140). A run-start note may also suggest this machine's fastest measured `jobs` value from its own benchmark history — guidance, never applied; the value above stays in effect (roadmap 148) |
| `dpi` | int 50–1200 | hardware-derived (`96`/`192`) | Raster DPI |
| `output_dir` | string | `""` (unset) | Explicit output root; unset → `<source>/output` |
| `allow_mount_output` | bool | `false` | Accept an explicitly named output under `/mnt` — the system-path check refuses any `/mnt` output by default; with the key (or the CLI `--allow-mount-output` flag, which overrides it) a named mount/NAS output is accepted. The resolved path must stay inside `/mnt`; other system paths and the default `<source>/output` branch are unchanged |
| `save_logs` | bool | `false` | GUI: keep timestamped log file |
| `log_file` | string | `""` | GUI: log file path |
| `keep_markdown` | bool | `true` | Keep intermediate [Markdown](https://daringfireball.net/projects/markdown/) after EPUB build |
| `lang` | BCP-47 | `"en"` | EPUB language tag |
| `[calibre](https://calibre-ebook.com)` | bool | `false` | Push finished EPUBs into Calibre — the CLI/GUI warn at startup when the target is unusable (roadmap 110) |
| `on_complete` | string | `""` (disabled) | User script path run after each EPUB build completes — receives the EPUB/Markdown/source paths as arguments (argv-list, no shell); warn-only on failure (item 41) |
| `strict_epub` | bool | `false` | Fail EPUB job if [epubcheck](https://github.com/w3c/epubcheck) reports ERROR/FATAL |
| `preserve_folders` | bool | `true` | Preserve source-relative layout in the output tree |
| `benchmark` | bool | `false` | GUI: append one benchmark history row when the run completes (the CLI's `--benchmark` additionally records per-file rows during the run — roadmap 63) |
| `ocr_backend` | enum | `"[surya](https://github.com/datalab-to/surya)"` | One of `available_backends()` (`--list-backends`) |
| `max_hours` | number ≥ 0 | `3` | Per-book wall-time cap in hours — the `--max-hours` counterpart (roadmap 89/96); `0` disables the cap. The GUI worker and the CLI-without-flag read it |
| `min_pages` | int ≥ 0 | unset = off | Discovery page-band lower bound — the `--min-pages` counterpart (roadmap 90/96); `0`/unset = off |
| `max_pages` | int ≥ 0 | unset = off | Discovery page-band upper bound — the `--max-pages` counterpart (roadmap 90/96); `0`/unset = off |
| `max_size` | `"auto"` or int ≥ 0 | unset = off | Discovery file-size cap in MB — the `--max-size` counterpart (roadmap 91/96); `"auto"` = the hardware-calibrated ceiling; `0`/unset = off |
| `health_load_window_seconds` | number ≥ 0 | `300` | In-book health monitor's post-spawn load window in seconds — the B113 tolerance: health failures inside the window are tolerated while the sentinel is young (a cold start's model load); `0` disables the tolerance. Applied at run-context resolution — both frontends read it (roadmap 152) |
| `copy_back_output` | string | `""` (unset) | The production EPUB root `--copy-back` merges into — the settings counterpart of `--copy-back-output`; the CLI flag wins (roadmap 159) |
| `copy_back_library` | string | `""` (unset) | The library root copy-back merges into — merge keys are library-relative against it; the counterpart of `--copy-back-library` (roadmap 159) |
| `copy_back_resolver` | `path` \| `match` | `""` (unset — `path`) | How a done key maps to a library entry; the counterpart of `--copy-back-resolver` (roadmap 159) |
| `copy_back_layout` | `flat` \| `foldered` | `""` (unset — `foldered`) | The staged tree's layout copy-back merges; the counterpart of `--copy-back-layout` (roadmap 159) |
| `theme` | enum | `"dark"` | GUI only: `"dark"` or `"light"` |
| `font_sans` | string | `""` (default) | GUI only: sans-serif family |
| `font_mono` | string | `""` (default) | GUI only: monospace family |

**Auto-derived keys** (`parallel`, `dpi`) are meant to track the hardware.
`save_settings()` omits them from the file when they carry exactly the
hardware-detected value, so a settings.yml never goes stale — missing key
means "auto" and `default_settings()` wins. An explicit user value (≠ the
auto-detected value) *is* persisted and still wins on load. If you hand-edit
the file and want auto-detection, delete the key.

`_version` is a stamp-only key (schema version), not user-editable.
Unknown keys are dropped by `validate_settings()`/`migrate_settings()`;
missing keys fall back to the defaults above.

## CLI-args → GUI bridge

The GUI ignores argv, so `settings.yml` is the only channel that reaches it.
`launch-gui.sh` (and `pdfs-to-epub.sh --gui`, which delegates to it) accepts
CLI arguments and merges them into this file via `pdfs_to_epub/gui_bridge.py`
before the GUI launches. How it behaves:

- **Mappable flags are written** — `--dpi`, `--parallel`,
  `--jobs` (roadmap 118 — maps onto the `jobs` settings key),
  `--ocr-backend`/`--backend`, `--lang`, `--calibre`, `--on-complete`,
  `--strict-epub`, `--window` (→ the running-hours keys), the cap flags
  `--max-hours`, `--min-pages`, `--max-pages`, `--max-size` (roadmap 96 —
  they map onto their settings keys), and an output-dir positional. Only the
  passed keys are written; fonts/theme and every other key survive.
- **The write is persistent** — the values also apply to later plain GUI
  launches.
- **Unmappable CLI-only flags warn once and are ignored** — `--pages`,
  `--force-ocr`, `--fresh`, `--files-from`, `--inbox`, `--inbox-wait`, `--reconvert`, `--reconvert-reason`, `--retries`, `--consensus`, `--layout`,
  `--lm-correct`, `--benchmark`, `--bench-report`, `--order`, `--corpus-verify`, `--pattern-review`, `--pattern-apply`, `--fix-markdown`, `--fix-epub`, `--rebuild`, `--undo`, `--backup`, `--no-backup`, `--no-epubcheck`, `--plain-markdown`,
  `--copy-back`, `--copy-back-layout`, `--copy-back-library`, `--copy-back-map`, `--copy-back-marker`, `--copy-back-matcher`, `--copy-back-output`, `--copy-back-resolver`, `--copy-back-source`, `--copy-back-stage`, `--copy-back-staging`,
  `--json`,
  `--verbose`,
  `--version`, `--dry-run`, `--setup`, `--info`, `--list-backends`, `--watch`,
  `--check`, `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`,
  `--verify-restore`, `--lock`, `--gui`, `--epub-inline` — plus unknown flags and invalid values.

User-facing walkthrough: docs/user/user-guide.md §Desktop GUI.
