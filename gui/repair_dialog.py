"""RepairDialog: the options dialog for the GUI repair surface (roadmap 84).

The GUI counterpart of the CLI repair modes (--fix-markdown / --fix-epub /
--undo): a path picker, a mode selector, and the backup/dry-run/rebuild
options the CLI carries. Transient per-run state following the item-42/62
precedent — NOT a settings.yml key: a fresh dialog with defaults each open,
values read once at worker construction (app.py's _start_repair).

The dialog never touches the filesystem beyond the Browse picker — target
resolution belongs to the runners (repair.run_fix_markdown / run_fix_epub /
run_undo raise ValueError on a bad target; the worker logs it), and the app
validates the path before launching.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from pdfs_to_epub.validation import PARALLEL_MAX  # the --jobs bound the spinbox enforces


class RepairDialog(QDialog):
    """Options dialog for one repair pass (roadmap 84).

    Controls: a path field + Browse (folder picker — the runners also accept
    a single file, which typing works for), a Markdown/EPUB/undo mode
    selector, the Markdown-mode modifier (plain-Markdown repair — roadmap
    147, the CLI's --plain-markdown), the EPUB-mode modifiers (rebuild from
    source Markdown, skip the epubcheck probes, per-file parallelism — the
    CLI's --rebuild / --no-epubcheck / --jobs), backup options (write
    backups with an extension, mirroring --backup / --no-backup), and a
    dry-run checkbox (the CLI's --dry-run). The mode-specific controls
    disable outside their mode — the EPUB-only ones disable under Markdown
    and undo modes, the plain-Markdown one under EPUB and undo modes (the
    CLI ignores --rebuild/--no-epubcheck under --fix-markdown and
    --plain-markdown rides --fix-markdown only; --fix-markdown stays serial
    under any --jobs; the CLI errors on --no-epubcheck without --fix-epub, a
    combination this surface simply cannot express).
    """

    # Combo index -> internal mode name (the worker dispatches on it).
    # "undo" (roadmap 103) restores backups instead of repairing — it uses
    # the backup extension + dry-run options only (the EPUB modifiers
    # disable with the other non-EPUB modes via _on_mode_changed).
    MODES = ("markdown", "epub", "undo")

    def __init__(self, parent=None, default_path: str = "") -> None:
        """Build the dialog; ``default_path`` prefills the path field (the
        app passes the resolved output folder when one exists)."""
        super().__init__(parent)
        self.setObjectName("repairDialog")
        self.setWindowTitle("Repair")
        root = QVBoxLayout(self)

        # Path row — the repair target: a folder walked for the mode's files
        # (or a single file typed here; Browse picks a folder).
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Repair path:"))
        self.edt_path = QLineEdit()
        self.edt_path.setObjectName("repairPathEdit")
        self.edt_path.setToolTip(
            "A folder to walk for Markdown/EPUB files, or a single file — "
            "the repair target tree")
        if default_path:
            self.edt_path.setText(default_path)
        path_row.addWidget(self.edt_path, stretch=1)
        self.btn_browse = QPushButton("Browse…")
        self.btn_browse.setObjectName("repairBrowseButton")
        self.btn_browse.clicked.connect(self._browse)
        path_row.addWidget(self.btn_browse)
        root.addLayout(path_row)

        # Mode row — the CLI's --fix-markdown / --fix-epub / --undo selector.
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Mode:"))
        self.cmb_mode = QComboBox()
        self.cmb_mode.setObjectName("repairModeCombo")
        self.cmb_mode.addItems(["Markdown repair", "EPUB repair", "Undo repairs"])
        self.cmb_mode.setToolTip(
            "What to repair — Markdown files, built EPUBs, or undo a completed "
            "repair pass by restoring its backups "
            "(the CLI's --fix-markdown / --fix-epub / --undo)")
        mode_row.addWidget(self.cmb_mode)
        mode_row.addStretch()
        root.addLayout(mode_row)

        # Markdown-mode modifier — plain-Markdown repair (roadmap 147, the
        # CLI's --plain-markdown): enables only under Markdown mode (the CLI
        # applies the flag with --fix-markdown only; _on_mode_changed gates
        # it), default off. Transient per-run state like every dialog knob.
        self.chk_plain_markdown = QCheckBox(
            "Plain Markdown repair — keep hand-written emphasis raw")
        self.chk_plain_markdown.setObjectName("repairPlainMarkdownCheck")
        self.chk_plain_markdown.setToolTip(
            "The CLI's --plain-markdown modifier — treat the Markdown as "
            "hand-written: skip the emphasis-escape pass so asterisk and "
            "underscore runs stay raw instead of being escaped (Markdown "
            "repair mode only — the CLI applies it with --fix-markdown only)")
        root.addWidget(self.chk_plain_markdown)

        # EPUB-mode modifiers — rebuilt only when EPUB mode is selected
        # (_on_mode_changed); the labels disable with their controls.
        self.chk_rebuild = QCheckBox(
            "Rebuild from source Markdown when one exists beside the EPUB")
        self.chk_rebuild.setObjectName("repairRebuildCheck")
        self.chk_rebuild.setToolTip(
            "The CLI's --rebuild modifier — each EPUB with a source <stem>.md "
            "beside it is re-derived through pandoc instead of patched in place")
        root.addWidget(self.chk_rebuild)

        self.chk_skip_epubcheck = QCheckBox("Skip epubcheck probes")
        self.chk_skip_epubcheck.setObjectName("repairSkipEpubcheckCheck")
        self.chk_skip_epubcheck.setToolTip(
            "The CLI's --no-epubcheck — faster, but no before/after counts, "
            "no worse-than-before guard, and changed files stay triage-undecidable")
        root.addWidget(self.chk_skip_epubcheck)

        jobs_row = QHBoxLayout()
        jobs_row.addWidget(QLabel("Parallel workers:"))
        self.spn_jobs = QSpinBox()
        self.spn_jobs.setObjectName("repairJobsSpin")
        self.spn_jobs.setRange(1, PARALLEL_MAX)  # the CLI's --jobs bound
        self.spn_jobs.setValue(1)
        self.spn_jobs.setToolTip(
            "The CLI's --jobs — per-file repair threads (EPUB repair only; "
            "Markdown repair stays serial under any value)")
        jobs_row.addWidget(self.spn_jobs)
        jobs_row.addStretch()
        root.addLayout(jobs_row)

        # Backup row — mirrors the CLI's --backup / --no-backup pair.
        backup_row = QHBoxLayout()
        self.chk_backup = QCheckBox("Write backups")
        self.chk_backup.setChecked(True)  # backup default-on, the CLI's rule
        self.chk_backup.setObjectName("repairBackupCheck")
        self.chk_backup.setToolTip(
            "Write a backup of each file before repairing it (the CLI's "
            "--backup / --no-backup)")
        backup_row.addWidget(self.chk_backup)
        backup_row.addWidget(QLabel("extension:"))
        self.edt_backup_ext = QLineEdit()
        self.edt_backup_ext.setObjectName("repairBackupExtEdit")
        self.edt_backup_ext.setPlaceholderText(".bak (default)")
        self.edt_backup_ext.setToolTip(
            "The backup takes this extension instead of the original's "
            "(empty = .bak default; an existing backup wins — a later run "
            "never overwrites the true original)")
        backup_row.addWidget(self.edt_backup_ext, stretch=1)
        root.addLayout(backup_row)

        # Dry run — the CLI's --dry-run: compute the repairs, write nothing.
        self.chk_dry_run = QCheckBox("Dry run — compute the repairs, write nothing")
        self.chk_dry_run.setObjectName("repairDryRunCheck")
        self.chk_dry_run.setToolTip(
            "Nothing is written; the table shows would-change/clean per file")
        root.addWidget(self.chk_dry_run)

        # Run/Cancel row.
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.btn_run = QPushButton("Run Repair")
        self.btn_run.setObjectName("repairRunButton")
        self.btn_run.setDefault(True)
        self.btn_run.clicked.connect(self.accept)
        btn_row.addWidget(self.btn_run)
        self.btn_close = QPushButton("Cancel")
        self.btn_close.setObjectName("repairCloseButton")
        self.btn_close.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_close)
        root.addLayout(btn_row)

        # Mode changes wire the mode-specific enable/disable AFTER every
        # control exists (the handler touches them all); the initial call sets
        # the default state — Markdown mode, EPUB-only controls disabled,
        # the plain-Markdown modifier enabled.
        self.cmb_mode.currentIndexChanged.connect(self._on_mode_changed)
        self._on_mode_changed()

    # ── Accessors (read once at worker construction — app.py) ──

    def mode(self) -> str:
        """The selected repair mode — "markdown", "epub", or "undo"."""
        return self.MODES[self.cmb_mode.currentIndex()]

    def path(self) -> str:
        """The repair target path as typed (stripped; "" = not set)."""
        return self.edt_path.text().strip()

    def backup_ext(self) -> str | None:
        """The backup extension for the pass — mirrors the CLI's --backup rule.

        None when the backup checkbox is off (--no-backup); otherwise the
        field's value stripped of dots, falling back to the shared default
        (repair.BACKUP_EXT_DEFAULT) when empty (the CLI's blank --backup
        value) — the same mapping cli._backup_ext applies.
        """
        if not self.chk_backup.isChecked():
            return None
        from pdfs_to_epub.repair import BACKUP_EXT_DEFAULT
        return self.edt_backup_ext.text().strip().lstrip(".") or BACKUP_EXT_DEFAULT

    def dry_run(self) -> bool:
        """Whether the pass is plan-only (writes nothing)."""
        return self.chk_dry_run.isChecked()

    def plain_markdown(self) -> bool:
        """Whether the Markdown repair treats the tree as hand-written
        (roadmap 147 — the CLI's --plain-markdown; Markdown mode only)."""
        return self.chk_plain_markdown.isChecked()

    def rebuild(self) -> bool:
        """Whether EPUB repair rebuilds from source Markdown (--rebuild)."""
        return self.chk_rebuild.isChecked()

    def jobs(self) -> int:
        """The per-file parallelism bound for EPUB repair (--jobs)."""
        return self.spn_jobs.value()

    def epubcheck(self) -> bool:
        """Whether the epubcheck probes run (False under --no-epubcheck)."""
        return not self.chk_skip_epubcheck.isChecked()

    # ── Internal handlers ──

    def _browse(self) -> None:
        """Pick a repair folder — the runners also accept a single file,
        which typing into the path field works for."""
        folder = QFileDialog.getExistingDirectory(
            self, "Choose repair folder", self.edt_path.text() or "")
        if folder:
            self.edt_path.setText(folder)

    def _on_mode_changed(self) -> None:
        """Enable the mode-specific modifiers only in their mode — the
        EPUB-only ones (--rebuild/--no-epubcheck/--jobs) enable under EPUB
        mode only (the CLI ignores them under --fix-markdown and --jobs only
        bounds the EPUB repair pool — --fix-markdown stays serial under any
        value); the plain-Markdown one (roadmap 147 — the CLI's
        --plain-markdown) enables under Markdown mode only (the CLI applies
        it with --fix-markdown only)."""
        index = self.cmb_mode.currentIndex()
        epub = index == 1
        for w in (self.chk_rebuild, self.chk_skip_epubcheck, self.spn_jobs):
            w.setEnabled(epub)
        # Markdown-mode modifier (roadmap 147) — the inverse gate.
        self.chk_plain_markdown.setEnabled(index == 0)