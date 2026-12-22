# DESIGN-GUI.md — pdfs-to-epub-gui.py

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

A design reference for the desktop GUI re-implementation of the `pdfs-to-epub`
pipeline. It explains exactly how the PySide6 application works, in English,
with pseudo-code, so it can be re-implemented or re-coded in another language.

The shared pipeline design (hardware detection, conda activation, requirements
check, source/output resolution, per-PDF processing, metadata injection, EPUB
generation, environment variables, output layout, error handling, dependencies)
lives in **`DESIGN-COMMON.md`** — read that first. This document covers only the
GUI-specific parts.

This document is the GUI counterpart of `DESIGN-CLI.md` (the bash CLI). The two
implement the same pipeline; the GUI adds desktop-specific elements: drag &
drop, file selectors, a settings dialog, progress bars, a log console, and a
dark theme.

**EPUB is the only deliverable shown to the user.** Markdown files are
intermediate and hidden from the user (they live in the output folder but are
never presented as the result).

---

## Versioning

The project uses Semantic Versioning (`vMAJOR.MINOR.PATCH`) for stable releases.
Each stable version is a commit on the `stable` branch, tagged `vMAJOR.MINOR.PATCH`;
`CHANGES.md` lists the changes between each stable version.

## 1. High-level flow

```
launch (launch-gui.sh or pdfs-to-epub-gui.py)
  → activate conda env (wrapper) / auto-detect marker_single
  → build MainWindow (dark theme)
  → user adds PDFs (drag & drop, Add PDFs…, Add Folder…)
  → user presses Convert
  → ConversionWorker (QThread) runs serially per PDF:
        skip if Markdown exists (still build EPUB)
        else: marker_single OCR → Markdown
        inject metadata (YAML front matter)
        pandoc → EPUB3 (next to source PDF)
  → progress bars + log console update live
  → summary dialog (converted / skipped / failed) with YES/NO "Keep intermediary markdown files?"
  → if NO: delete the intermediary markdown folders generated this run
```

PDFs are processed **serially** (one at a time) to keep GPU memory predictable.
EPUB generation runs synchronously inside the worker thread (not a separate
background job) so the log stays ordered and the progress bar is accurate.

---

## 2. Entry points

| Script | Role |
|---|---|
| `launch-gui.sh` | Bash wrapper: locates `conda.sh`, activates `markerpdf` env, warns if `marker_single` is missing, then `exec python3 pdfs-to-epub-gui.py` |
| `pdfs-to-epub-gui.py` | The PySide6 application (executable, shebang `#!/usr/bin/env python3`) |

Run:

```bash
./launch-gui.sh                  # recommended
./pdfs-to-epub-gui.py            # direct
python3 pdfs-to-epub-gui.py      # explicit
```

---

## 3. Architecture

```
main()
  → QApplication + dark stylesheet
  → MainWindow (QMainWindow)
      ├── header (title, ⚙ Settings, ? help)
      ├── hardware info bar (CPU/RAM/GPU/VRAM)
      ├── DroppableFrame (drag & drop zone)
      ├── button row (Add PDFs…, Add Folder…, Remove, Clear List, ▶ Convert, Cancel, Show Log / Hide Log)
      ├── file list (QListWidget, ExtendedSelection, DEL key support)
      ├── overall progress bar (done / total)
      ├── current-file label + progress bar
      ├── log console (QTextEdit, auto-scroll, hideable)
      └── status bar
  → ConversionWorker (QThread) — runs the pipeline
      └── _inject_metadata()  (calls lib/extract_pdf_meta.py)
      └── _make_epub()        (pandoc + optional epubcheck)
```

### Classes

- **`ConversionWorker(QThread)`** — the pipeline. Emits signals:
  - `log(str)` — log line
  - `file_started(str, int)` — filename, 1-based index
  - `file_done(str, bool)` — filename, success
  - `file_epub(str, bool)` — filename, EPUB ok
  - `markdown_created(str)` — absolute path of generated .md
  - `overall_progress(int, int)` — done, total
  - `finished(int, int, int)` — converted, skipped, failed
- **`SettingsDialog(QDialog)`** — modal settings form.
- **`DroppableFrame(QFrame)`** — drop zone; accepts drops, calls
  `window()._add_paths(paths)`.
- **`MainWindow(QMainWindow)`** — UI + orchestration.

---

## 4. Hardware detection

Same thresholds as the bash CLI — see DESIGN-COMMON.md §2. The GUI additionally
shows the detected CPU/RAM/GPU/VRAM in the info bar.

---

## 5. Conda / marker_single detection

The GUI resolves the absolute path to `marker_single` via `shutil.which` or a
scan of `~/miniconda3`, `~/anaconda3`, `~/miniforge3`, `~/mambaforge` for
`envs/markerpdf/bin/marker_single`. `ensure_marker_single()` (unused by the
worker directly, kept for parity with the bash script) activates the env in a
subshell via `conda.sh` and returns the path. The wrapper `launch-gui.sh` does
the same activation at launch time and warns if `marker_single` is missing.

---

## 6. Settings dialog

Fields (all editable, saved via `values()`):

| Field | Type | Range | Default |
|---|---|---|---|
| Run During Set Hours? | QCheckBox | — | False |
| Start Hour | QComboBox (00–23) | 0–23 | 00 |
| Stop Hour | QComboBox (00–23) | 0–23 | 08 |
| Parallel workers | QSpinBox | 1–64 | auto (CPU/GPU/RAM) |
| Detector batch size | QSpinBox | 1–256 | auto (CPU/GPU/RAM) |
| DPI | QComboBox (50, 64, 96, 128, 150, 200, 300, 400, 500, 600, 1200) | fixed list | 96 |
| Output folder | QLineEdit + Browse… button | — | empty (default: `<first pdf folder>/output`) |
| Save logs to a file | QCheckBox | — | False |
| Log file | QLineEdit + Browse… button | — | empty (default: `<source>/pdfs-to-epub-<timestamp>.log`) |

- The dialog is 50% wider than the original (minimum width 630px).
- The Start/Stop Hour rows (labels + dropdowns) are shown only when "Run During
  Set Hours?" is checked (hidden when unchecked).
- The DPI row comes after the Detector batch size row and uses a dropdown of
  typical printed-text DPI values (50, 64, 96, 128, 150, 200, 300, 400, 500, 600,
  1200).
- The whole Log file row (label, text field, Browse… button) is shown only when
  "Save logs:" is checked; it is hidden when unchecked.
- The Output folder and Log file fields use a Browse… button (folder / file
  selector).
- Settings are persisted to `pdfs-to-epub-gui-settings.yaml` (next to the
  script) on save and on window close. On load, errors are ignored and invalid
  values are replaced with defaults (see §12).
- Note: the running hours setting is stored and validated but the GUI does **not**
  implement the time-based pause (the bash script's `wait_for_window` is
  enabled there). It is kept for parity.
- The GUI only supports whole-hour windows (Start/Stop Hour 00–23) — a
  deliberate ease-of-use exception; the CLI also uses whole-hour windows.

---

## 7. Drag & drop / file selectors

- **DroppableFrame**: accepts drops; on drop, extracts `file://` URLs, then
  `_add_paths(paths)`:
  - file with `.pdf` suffix (case-insensitive) → add
  - folder → recursive scan (`rglob("*")`), filter `.pdf` (case-insensitive),
    sorted by path
- **Add PDFs…**: `QFileDialog.getOpenFileNames` (multi-select)
- **Add Folder…**: `QFileDialog.getExistingDirectory` + recursive scan
- **Remove**: removes the currently selected file(s) from the list and the
  internal `pdfs` list (before "Clear List").
- **DEL key** (and Backspace): same as Remove — handled via `keyPressEvent` on
  the file list.
- **Clear List**: clears the list and resets progress bars.
- Dedup: PDFs are resolved to absolute paths and checked against the existing
  list before adding.
- The file list uses `ExtendedSelection` so multiple files can be selected.

---

## 8. Conversion worker (per PDF, serial)

```
for idx, pdf in enumerate(pdfs):
    if cancelled: log "Cancelled"; break
    rel = pdf.name
    emit file_started(rel, idx+1)
    base = pdf.stem
    out_dir = output_dir / base        # NOTE: the GUI flattens subfolders —
                                       # the CLI preserves <dirname of rel_path>
    md_file = out_dir / f"{base}.md"
    epub_file = pdf.parent / f"{base}.epub"     # EPUB next to source PDF

    if md_file exists:
        skipped += 1
        emit file_done(rel, True)
        make_epub(md_file, epub_file, rel)
        emit overall_progress(idx+1, total)
        continue

    out_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env[SURYA_INFERENCE_KEEP_ALIVE] = "true"
    env[SURYA_INFERENCE_PARALLEL] = settings.parallel
    env[DETECTOR_BATCH_SIZE] = settings.detector_batch_size
    env[SURYA_OCR_DPI] = env[SURYA_DETECTOR_DPI] = env[SURYA_LAYOUT_DPI] = settings.dpi
    env[OMP_NUM_THREADS] = env[MKL_NUM_THREADS] = env[OPENBLAS_NUM_THREADS] = cpu_cores (if unset)

    run: marker_single <pdf> --strip_existing_ocr --output_dir <output_dir>
         (capture stdout/stderr, timeout 3600s, tolerate failure)

    if md_file exists:
        converted += 1
        emit file_done(rel, True)
        emit markdown_created(md_file)
        inject_metadata(pdf, md_file)
        make_epub(md_file, epub_file, rel)
    else:
        failed += 1
        emit file_done(rel, False)

    emit overall_progress(idx+1, total)

emit finished(converted, skipped, failed)
```

`_inject_metadata` and `_make_epub` are the same as DESIGN-COMMON.md §7–8.

---

## 9. UI details

- **Header**: title (20pt bold), ⚙ Settings button, ? help button (shows a
  help dialog).
- **Hardware info bar**: CPU cores, RAM (MB), GPU name + VRAM (MB).
- **Drop zone**: dashed border, centered label, accepts drops.
- **Button row**: Add PDFs…, Add Folder…, Remove, Clear List, ▶ Convert (green),
  Cancel (disabled until conversion starts), Hide Log / Show Log.
- **File list**: QListWidget, max height 160px, 11px font, ExtendedSelection,
  DEL key support.
- **Overall progress bar**: `%p% (%v / %m)` format, max = number of PDFs.
- **Current-file label + bar**: shows `[idx] filename`, bar 0→100.
- **Log console**: QTextEdit, read-only, monospace 9pt, dark background
  `#1e1e1e`, auto-scrolls to bottom on each line. Hidden by default; the button
  shows "Show Log" and clicking it reveals the Log group box (and restores the
  window height). Clicking again hides it (button shows "Hide Log").
- **Status bar**: "Idle" / "Converting…" / "Done — N converted, N skipped, N failed".
- **Summary dialog**: modal dialog with converted/skipped/failed, the prompt
  "Keep intermediary markdown files?", and YES/NO buttons. YES keeps the
  intermediary markdown files; NO deletes the markdown folders generated this
  run (the whole `<output>/<base>/` folder: `.md`, images, `meta.json`, etc.).
- **Log saving**: when "Save logs to a file" is checked, every log line is
  appended to the log file. The file name is timestamped (`YYYY-MM-DD-HHMM.log`):
  the default is `<first pdf folder>/pdfs-to-epub-<timestamp>.log`; a
  user-specified file gets the timestamp inserted before the extension
  (e.g. `mylog.log` → `mylog-2026-12-22-1755.log`).

### Dark theme

The app applies a dark stylesheet in `main()` (dark background `#2b2b2b`, light
text `#e8e8e8`, dark log console, green accents `#2ea02e`, dark list/combo/spinbox
backgrounds, dark scrollbars). This matches dark GTK themes. Inline styles on
labels/buttons use light-on-dark colors.

---

## 10. Output layout

Same as DESIGN-COMMON.md §10. The GUI puts EPUBs next to the source PDF by
default (no explicit output folder) and never shows Markdown files to the user.

---

## 11. Error handling

Same as DESIGN-COMMON.md §11, plus:

- No PDFs added → warning dialog, conversion not started.
- Conversion already running → Convert button disabled.

---

## 12. Settings persistence

Settings are saved to `pdfs-to-epub-gui-settings.yaml` (next to the script) and
loaded on startup.

- **Save**: on settings change (`_open_settings`) and on window close
  (`closeEvent`). Errors are ignored.
- **Load**: `load_settings()` reads the YAML; any error (missing file, bad
  YAML, wrong types) is ignored and defaults are used.
- **Validation** (`_validate_settings()`): every value is checked —
  `running_hours_enabled` coerced to bool; `start_hour`/`stop_hour` must be
  0–23 (default 0/8); `parallel` 1–64; `dpi` 50–1200; `detector_batch_size`
  1–256; `save_logs` coerced to bool; `output_dir`/`log_file` coerced to
  strings. Invalid values fall back to defaults.

---

## 13. Environment variables

Same as DESIGN-COMMON.md §9.

---

## 14. Dependencies

Same as DESIGN-COMMON.md §12, plus **PySide6** (GUI).
