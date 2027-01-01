# Conda env setup — `pdfs-to-epub`

This guide sets up a self-contained [conda](https://docs.conda.io) env called `pdfs-to-epub` with the
default OCR backend (`[surya](https://github.com/datalab-to/surya)`) working in one environment. It exists so you
don't need a separate `.venv` and a separate `surya` conda env — one env holds it.

> The project launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) prefer this env when it exists — it is resolved by scanning the usual conda bases and used for the default backend (surya included). A working `.venv` is a last resort in `launch-gui.sh` only; there is no legacy `surya`-env fallback — if the `pdfs-to-epub` env is missing, the launchers create and populate it automatically (`scripts/lib/env.sh` auto-fix).

## macOS

On macOS the `pdfs-to-epub` env is the working env (`~/miniconda3/envs/pdfs-to-epub`, python 3.12, [PySide6](https://www.riverbankcomputing.com/software/pyside/) GUI) — the same env name used on Linux. `launch-gui.command` delegates to `launch-gui.sh`, which resolves the env via `scripts/lib/env.sh` (`CONDA_ENV=pdfs-to-epub`); there is no legacy `surya` env fallback. A local `.venv` may be broken (dangling symlink) — `launch-gui.sh` only uses a `.venv` that actually works, as a last resort. macOS-specific layout, traps and verification: [setup-macos.md](setup-macos.md).

## Fleet install matrix

This project's own machines, with the exact install command and verified
version per machine (checked 2026-12-29). The contract is
`environment.lock` — CI installs from the same lock, and distro packages
drift (B26 lesson): check versions against the lock before a run. Roles:
Mac mini = production box (MLX), M1 Pro machine = QA box, CUDA laptop = GPU box, dev box =
repo/CI/monitoring.

| Tool | Mac mini — production (macOS arm64) | M1 Pro machine — QA (macOS) | CUDA laptop — GPU (CachyOS) | dev box (CachyOS) |
|------|-----------------------------------|--------------------|---------------------|-------------------|
| pandoc | `brew install pandoc` → 3.15 ✓ lock | `brew install pandoc` → 3.15 ✓ lock | static binary → `~/.local/bin` 3.15 ✓ lock (PATH via `~/.profile`) | static binary → `~/.local/bin` 3.15 ✓ lock |
| epubcheck | `brew install epubcheck` → 5.4.0 ✓ lock | `brew install epubcheck` → 5.4.0 ✓ lock | `sudo pacman -S epubcheck` → 5.4.0 ✓ lock | `sudo pacman -S epubcheck` → 5.4.0 ✓ lock |
| conda | `brew install --cask miniconda`; env python 3.12 | `~/miniconda3`; `pdfs-to-epub` env present | `~/miniconda3` (not on the non-interactive PATH) + repo `.venv` | none on PATH — repo `.venv` (python 3.14) |
| llama.cpp | brew Metal build (inside the conda env) | brew Metal build | ROCm build (conda env) | not needed (no conversions) |
| ia | pipx → 5.13.0 ✓ | pipx → 5.13.0 ✓ (old 5.0.5 removed) | `python3 -m venv` + symlink → 5.13.0 ✓ | pipx → 5.13.0 ✓ |

Notes:

- The Linux machines run **CachyOS (Arch-based)** — `pacman`, not apt.
  linuxbrew is installed on both but is **not on the default (non-interactive)
  PATH**: use `/home/linuxbrew/.linuxbrew/bin/brew` or add
  `/home/linuxbrew/.linuxbrew/bin` to PATH. On the Macs brew lives at
  `/opt/homebrew`.
- **CUDA-laptop pandoc drift — resolved (2026-12-29):** static 3.15 binary in
  `~/.local/bin`, and login shells pick it up via a guarded PATH block added
  to `~/.profile` (the `.bashrc` PATH block covers interactive sessions only
  — `.bash_profile` sources `.profile`, not `.bashrc`). The pacman 3.11 at
  `/usr/bin` stays in place; a bare non-interactive `ssh <alias> 'cmd'` still
  resolves it unless the binary is installed system-wide
  (`sudo install -m755 ~/.local/bin/pandoc /usr/local/bin/pandoc` — one
  command, optional). The CUDA laptop's checkout is pulled to current main.
- **`ia` upload auth — keep the `[s3] secret` in sync across the fleet.**
  IA-S3 authenticates uploads with `Authorization: LOW access:secret`
  (simple mode — the server validates the secret against the current key).
  A stale secret breaks `ia upload` with `SignatureDoesNotMatch`, while
  `ia list` on public items keeps working — reads do not validate the key —
  so the failure looks credential-independent. On 2026-12-29 the Mac mini,
  M1 Pro machine, and M1 machine carried a stale secret; all three were updated and
  verified per host with a test upload + delete. If this recurs,
  regenerate the keys at archive.org/account/s3.php and sync
  `~/.config/ia.ini` on every host.
  Install methods: pipx where available (Mac mini, M1 Pro machine, M1 machine, dev box); the CUDA laptop has
  no system pip and an externally-managed python (PEP 668) — use
  `python3 -m venv ~/.venvs/ia` + `~/.venvs/ia/bin/pip install
  internetarchive`, then symlink `ia` into `~/.local/bin`.
- ✓ lock = the version matches `environment.lock`; the lock's canonical home
  and update procedure live in [../dev/maintenance.md](../dev/maintenance.md).

## 1. Create the env

```bash
conda create -y -n pdfs-to-epub python=3.12
```

## 2. Backend deps

```bash
conda run -n pdfs-to-epub pip install surya-ocr pypdfium2 PySide6 PyYAML
```

## 3. Verify availability

```bash
conda run -n pdfs-to-epub python -c "
import sys; sys.path.insert(0, '.')
from pdfs_to_epub.ocr import get_backend
print('surya', get_backend('surya').is_available())
"
```

Expect `True`. Also check the surya CLI resolves:

```bash
conda run -n pdfs-to-epub surya_ocr --help >/dev/null && echo surya_ocr ok
```

(`surya_ocr` is the CLI from `surya-ocr`; its import name is `surya`, not `surya_ocr`.)

## 4a. Shell activation (interactive shells)

`conda init` writes the activation hook to `~/.bash_profile`, but interactive
terminals read `~/.bashrc` — a fresh `conda init` leaves `conda activate` broken in
interactive shells. Keep the hook block in `~/.bashrc` (`.bash_profile` may source
`.bashrc`). Verified on macOS (brew-cask [miniconda](https://docs.conda.io/en/latest/miniconda.html)): interactive bash activates the `pdfs-to-epub` env.

## 4. Run

```bash
conda activate pdfs-to-epub
pdfs-to-epub /path/to/pdfs
```

or explicitly:

```bash
conda run -n pdfs-to-epub python -m pdfs_to_epub.cli /path/to/pdfs
```

## GPU acceleration (llamacpp backend)

surya drives `llama-server`; whether it uses the GPU is decided by the ggml
backend lib that ships with the [llama.cpp](https://github.com/ggml-org/llama.cpp) build — not by surya, and not by
the conda env. Verified working combos:

- **macOS (Apple Silicon):** [Homebrew](https://brew.sh) llama.cpp — loads `libggml-metal.so`
  (Metal, no Neural Engine path in this stack). `brew install llama.cpp`.
- **NVIDIA (Linux):** `ggml-cuda` + `llama-cpp` (e.g. pacman/apt).
- **AMD [ROCm](https://rocm.docs.amd.com) (Linux):** `ggml-hip` + `llama-cpp`.

`./setup.sh` prints an advisory GPU line per host (`GPU: ROCm/HIP (<path>)`);
it never hard-fails on GPU state. To check manually:

```bash
source scripts/lib/env.sh && env_check_gpu
```

If it reports "CPU-only" / only `libggml-cpu-*` libs, the fix is the distro
package (or brew on macOS), plus:

- remove any broken hand-installed binary that shadows the system one
  (e.g. `/usr/local/bin/llama-server` — delete it once the distro package is
  installed; `which llama-server` must resolve to the system binary),
- kill any stale `llama-server` (`pkill -f '/usr/bin/llama-server'` or
  `pkill -f '/usr/local/bin/llama-server'`) — a running server keeps the old
  CPU libs loaded and serves later requests from the stale backend.

Runtime symptoms of a CPU fallback: `maps` show only `libggml-cpu-*`, GPU
memory stays at baseline, and tok/s is 5-10x slower. Runtime symptoms of a
broken launch: `llama-server --version` fails with `libllama-server-impl.so:
cannot open shared object file` — that is the missing distro package.

## Troubleshooting — inference backend setups

The OCR backend is chosen at runtime by surya. Failures fall into a few buckets:

- **[vllm](https://github.com/vllm-project/vllm) (docker) backend dies within ~2 minutes.** Symptoms: `vllm server failed
  to become healthy ... within 600.0s`, and `docker ps -a` shows no `surya-vllm-*`
  container anymore (it exited and was removed, logs lost). Check `docker ps -a`
  and `docker logs <container>` first; if the image just won't start on your
  host, don't keep retrying the foreground run — switch to the llamacpp backend:

  ```bash
  SURYA_INFERENCE_BACKEND=llamacpp python -m pdfs_to_epub.cli <pdf> <out>
  ```

  This is not fixable from the launcher; it is a container/host issue.

- **llama.cpp runs but is orders of magnitude slower.** `llama-server` loaded only
  CPU ggml backends (`libggml-cpu-*.so`) — the server still starts and answers,
  just slowly. Check what it actually loaded:

  ```bash
  cat /proc/<pid>/maps | grep ggml | awk '{print $6}' | sort -u
  ```

  On NVIDIA, install the CUDA backend (e.g. `ggml-cuda` + `cuda` + `nccl`) and the
  server must be started *after* the install. A server started before the
  install keeps the old CPU libs — kill it (`pkill -f llama-server`) and let
  surya_ocr respawn it.

- **The whole conversion feels like it's hanging.** One shared `llama-server`
  (spawned by `--keep_server` or by a previous run) serves every surya_ocr
  process; it holds the GPU/old backend and every new call queues onto it. Kill it
  and re-run. Concurrent conversions through the same server also stack on top of
  each other — one conversion at a time.

- **GPU memory full / model won't load.** Another process holds most of the card
  (check `nvidia-smi`). The surya 2.5 model's measured peak is ~4.3 GB (Q8) /
  ~4.8 GB (bf16) — leave 5–6 GB free (surya.md §2, the canonical home for
  GPU/VRAM tuning). Stop the other model first. Availability checks (`--check`, `get_backend().is_available()`)
  pass regardless — they don't verify VRAM.

- **A killed/aborted conversion leaves `.run.lock` / `.progress.lock` in the output
  dir.** Read `.run.lock` — it carries `{"pid", "started_at"}`; `kill -0 <pid>`
  alive means the signal was ignored (escalate to `kill -TERM`), dead means the
  record is stale and a rerun works. Details: troubleshooting.md §killed-run.

- **`results.json` not found / wrong path.** The CLI passes `--output_dir` to
  `surya_ocr`, which writes `<output_dir>/<stem>/results.json`. If you invoke
  `surya_ocr` by hand without `--output_dir`, it writes `results/surya/<stem>/`
  under the CWD — that is not what the CLI looks for. Use `--output_dir` yourself.

## Troubleshooting — tests & GUI

- **GUI tests fail with `fixture 'qtbot' not found`.** `pytest-qt` is not installed
  in the env. `pip install pytest-qt` inside the conda env, then run with
  `QT_QPA_PLATFORM=offscreen` (the `gui` marker needs no display).
- **GUI tests hang / crash on a machine with no display.** Set
  `QT_QPA_PLATFORM=offscreen`; the suite is written for offscreen.
- **macOS system-path refusals misbehave** (e.g. `/etc/...` not refused, or
  a "locked by another instance" error instead of a clean "refusing system
  path"). macOS resolves `/etc`, `/usr`, `/var`, etc. to `/private/*` — the
  repo already resolves system roots and inbound paths per call. If output
  still resolves oddly, check `_is_system` / `_system_dirs()` in
  `pdfs_to_epub/pipeline.py`.
- **Fresh checkout has no `samples/`.** `samples/` is gitignored and local-only.
  Copy a PDF in (e.g. `ONKYO_A-9030_datasheet_EN.pdf`) before trying a real
  conversion — tests do not need it, real conversions do.
  - For a larger, realistic scan (the kind of old magazine that fills a real
    archive — and the workload behind docs/user/benchmarking.md §13), the
    recommended item is *Science and Invention*, August 1920: 116 pages,
    300-dpi colour scan, public domain —
    [archive.org item page](https://archive.org/details/science-and-invention-1920-08).
  - **With the [Internet Archive](https://archive.org) CLI (`ia`)** — command verified on fleet
    versions 5.0.5 and 5.13.0; `--destdir` needs 5.13+, so the portable form
    is: `cd samples/ && ia download science-and-invention-1920-08
    Science_and_Invention_1920-08.pdf` (`--dry-run` previews the URL).
  - **Without `ia`:** `curl -L -o
    samples/Science_and_Invention_1920-08.pdf
    https://archive.org/download/science-and-invention-1920-08/Science_and_Invention_1920-08.pdf`
    (432 MB — the item's full 567 MB collection is not needed).
- **`env_resolve_python` returns an empty `ENV_PY`.** It reads `CONDA_BASE`, which
  only `env_find_conda` sets — call `env_find_conda` first, or use the launcher
  entry point `env_ensure check` (exit 0 = healthy; `scripts/ensure-env.sh --check`
  is the same thing).
- **`[pytest](https://docs.pytest.org/)` runs red on macOS for 8 platform-assertion tests.** Pre-existing
  Linux-host assumptions (e.g. `test_detect_platform_linux_is_host_fact`,
  bare-`python3` subprocess calls in `test_version`). Fixed in 2026-12-27
  (`e3f2e26`) — pull.
- **Crop-tolerance failure (`test_extract_block_images_writes_real_png`).** The
  expected crop is the 0.8-width bbox plus ~2%-per-side padding and the render
  scale factor; an overly tight "+40px" window fails deterministically on Linux.
  Widened in `096e9b7` — pull.

## Known limits / gotchas

- GPU must be free: real inference needs several GB VRAM of llama.cpp (ROCm build); torch is not installed in this env — surya runs through llama-server, not via torch. Another process holding most of the card → `HIP out of memory ... 0 bytes free`. Check `/opt/rocm/bin/amd-smi`. Availability checks pass but runs fail.
- Surya's `-9` SIGKILL (a llama-server context/slot issue) is a known separate problem — this env does not fix it.

## Launcher behavior

The launchers (`launch-gui.sh`, `launch-gui.command`, `pdfs-to-epub.sh`) resolve
the `pdfs-to-epub` conda env via `scripts/lib/env.sh`: they scan the usual conda
bases for `conda.sh`, then use `$CONDA_BASE/envs/pdfs-to-epub/bin/python3`. If the
env is missing, the launcher creates it and installs the required packages
(auto-fix) — no manual config or activation needed. `launch-gui.sh` additionally
accepts a working local `.venv` as a last resort. `pdfs-to-epub.sh --gui` is the
unified GUI entry point: the shim delegates to `launch-gui.sh` before its own env
scan (launch-gui.sh resolves the env itself), so the GUI path is unaffected by
the shim's CLI env logic. The Windows launcher
(`launch-gui.bat`, experimental) tries the `pdfs-to-epub` env first and the legacy
`surya` env second; on Linux/macOS there is no `surya`-env fallback.
