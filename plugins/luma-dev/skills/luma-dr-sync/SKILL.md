---
name: luma-dr-sync
description: Update or write Luma Development Reference (.qmd) chapters in luma-dr from code changes in the Luma Geospatial Engine repository (luma-stack). Trigger whenever the user asks to sync, update, draft, or audit luma-dr documentation from a luma-stack branch diff against main, specific commits or modules, uncommitted luma-stack changes, or wants to add a new Development Reference chapter, _quarto.yml entry, or references.bib citation for new luma_ge features.
---

# Luma Development Reference Sync

Synchronize `luma-dr` Quarto chapters with changes in `luma-stack` (`src/luma_ge/`), keeping function paths, parameters, error conditions, chapters, and citations faithful to live Python code.

Default diff scope: `main...HEAD` on the active `luma-stack` branch (use `--working-tree` for uncommitted edits only, `--include-working-tree` for committed + uncommitted edits vs `main`, or `--module <name>` to focus on specific `luma_ge` modules).

## Workflow

### 0. Auto-resolve `luma-stack` & `luma-dr` paths and confirm with the user

1. Resolve both repository paths in priority order:
   1. Explicit paths provided by the user in the prompt
   2. Environment variables `LUMA_STACK_PATH` and `LUMA_DR_PATH`
   3. Active workspace root(s) (check for `src/luma_ge/` and `_quarto.yml`)
   4. Sibling directories `../luma-stack` and `../luma-dr` relative to the active workspace
2. **Confirm & nudge before editing**:
   - If the user did **not** explicitly state the repository paths in their request, display the auto-resolved `luma-stack` and `luma-dr` paths (along with their current git branches) and **ask the user to confirm them**—nudging them to specify custom paths if their checkouts live elsewhere (or set `LUMA_STACK_PATH` / `LUMA_DR_PATH` for future sessions) before making edits in `luma-dr`.
   - If either repository cannot be auto-detected, ask the user to provide its local path directly.
3. Once confirmed, pass the resolved paths explicitly (`--repo "<luma-stack>"` and `--dr-root "<luma-dr>" --luma-stack "<luma-stack>"`) to the helper scripts below, resolving `<skill_dir>` to the directory containing this `SKILL.md`.

### 1. Extract `luma-stack` changes and map target chapters

1. Run the diff summarizer ([`scripts/luma_stack_diff.py`](scripts/luma_stack_diff.py)) to inspect changed `src/luma_ge/*.py` symbols and their mapped chapters:
   ```bash
   python "<skill_dir>/scripts/luma_stack_diff.py" --repo "<luma-stack>"
   ```
   (Add `--module <name>` on large branches to avoid output truncation, or `--working-tree` / `--include-working-tree` / `--base <ref> --target <ref>` as needed.)
2. Read [`references/repo-map.md`](references/repo-map.md) for the full `luma_ge` → `.qmd` mapping, `_quarto.yml` layout, and `interface_*.qmd` scope boundary.
3. Read the changed functions, classes, docstrings, raised exceptions, and relevant tests/notebooks in `luma-stack` directly for every modified or added symbol. Accurate prose depends on reading actual parameter defaults, validation guards, and return behavior rather than guessing from names alone.

**Completion criterion**: Every changed file and symbol in `luma-stack/src/luma_ge/` is inspected and mapped to an existing `.qmd` chapter, `references.bib`, or a new chapter + `_quarto.yml` update.

### 2. Inspect target `.qmd` files and style conventions

1. Read [`references/qmd-style-guide.md`](references/qmd-style-guide.md) for exact chapter structure, `# Input` table layout, `callout-tip` (`Related Function`), `callout-important` (`Error Handling Notification`), and BibTeX key rules.
2. Read the affected sections of each target `.qmd` file (and `_quarto.yml` if adding/activating a chapter, or `references.bib` if introducing a new method/dataset).
3. When a `luma-stack` change spans multiple pipeline stages (e.g., `multitemporal.py` alongside `data_acquisition.py`, `predictor.py`, `classification.py`, `accuracy.py`) or activates an unlinked module (`post_classification.py`), decide whether it belongs as new sections in existing chapters, a dedicated new chapter in `_quarto.yml`, or both — ask the user briefly if the chapter placement is ambiguous.

**Completion criterion**: Exact edit locations, section anchors (`{#sec-...}`), and whether `_quarto.yml` or `references.bib` require updates are confirmed.

### 3. Write or update Development Reference content

1. Update or author the target `.qmd` chapters following [`references/qmd-style-guide.md`](references/qmd-style-guide.md):
   - Keep `# Module Overview`, `# Input`, `# Output`, and `# Process` synchronized with the code change (new parameters/inputs, changed defaults, new outputs, new steps/sub-steps).
   - Write exact backticked `module.ClassName.method()` or `module.function()` entries inside `::: callout-tip` (`## Related Function` / `## Related Functions`) blocks, matching `src/luma_ge/<module>.py`.
   - Document validation failures and raised exceptions in `::: callout-important` (`## Error Handling Notification`) blocks, and hard-coded caveats in `::: callout-caution` (`## Feature Note`).
   - Add BibTeX entries to `references.bib` and cite them with `@key` whenever new published methods, indices, or external datasets are introduced (ensuring citing chapters end with `# References {.unnumbered}`).
   - If creating a new chapter or promoting `08_.qmd`, add/update its entry under `Luma Geospatial Engine` in `_quarto.yml` with a unique `{#sec-module-N}` anchor.
   - Leave `interface_*.qmd` chapters untouched unless the user explicitly asks to update UI documentation.

**Completion criterion**: Every mapped change from Step 1 is reflected across overview, inputs/outputs, process steps, callouts, `_quarto.yml` (if structural), and `references.bib` (if citing new sources).

### 4. Verify symbols, citations, and Quarto build

1. Run the symbol and reference checker ([`scripts/verify_dr_symbols.py`](scripts/verify_dr_symbols.py)) against all edited or created `.qmd` files:
   ```bash
   python "<skill_dir>/scripts/verify_dr_symbols.py" --dr-root "<luma-dr>" --luma-stack "<luma-stack>" --changed
   ```
   (Or pass explicit `.qmd` paths.) Resolve every reported error in the sections you wrote or modified; leave pre-existing errors in untouched sections unchanged unless the user asks for a full-file audit, and report any pre-existing issues separately if the script exits non-zero because of them.
2. Render the modified `.qmd` chapter(s) (or full book if `_quarto.yml` changed) with Quarto inside `<luma-dr>` to confirm clean HTML generation:
   ```bash
   quarto render <file.qmd>
   ```
3. Check `git status` in `luma-dr` before finishing so generated `_book/` or `.html` artifacts are handled intentionally according to the user's preference.

**Completion criterion**: `verify_dr_symbols.py` reports zero errors in edited/new content, `quarto render` exits 0, and `git status` shows only intended documentation edits.
