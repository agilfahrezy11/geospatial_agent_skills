# Geospatial Agent Skills & Plugins

A collection of AI coding agent skills packaged as **Google Antigravity** plugins and compatible with the open `SKILL.md` (`npx skills`) ecosystem. This repository contains skills for **Google Earth Engine (GEE)** coding best practices and **Land Use Mapping for All (Luma)** Geospatial Engine development .

> **Which plugin should I install?**
> - **General GEE users:** Install **`gee-guidelines`** — standalone, works for any Google Earth Engine JavaScript or Python project.
> - **Luma (`epistem-io`) contributors & maintainers:** Also install **`luma-dev`** — tailored specifically to the `epistem-io` Luma project (`luma-stack`, `luma-be`, `luma-fe`, and `luma-dr`).

---

## Included Plugins & Skills

### 1. `gee-guidelines: `Google Earth Engine Guidelines
Reusable coding standards, execution-model rules, and API optimization patterns for Google Earth Engine (GEE) API. Available for both Javascript (js) and Python.

| Skill | Description |
| :--- | :--- |
| **`gee-javascript-guidelines`** | Coding best practices, strict ES5 syntax rules, and Code Editor constraints (`ee`, `Map`, `Export`, `ui`, `require('users/...')`) for GEE JavaScript scripts and modules. |
| **`gee-python-guidelines`** | GEE Python API (`ee`) rules covering lazy proxy DAG vs. boundary calls, EECU & `.getInfo()` optimization, lazy initialization, and integration with `geemap`, `pandas`, `geopandas`, and `scikit-learn`. |

### 2. `luma-dev`: Luma Development Companion
Workflow and cross-repository maintenance skills for contributors to the `epistem-io` Luma ecosystem. Including contract between Luma-GE - Luma Backend - Luma Frontend (`luma-stack`, `luma-be`, `luma-fe`), as well as Luma-GE - Luma Development Reference guidebook (`luma-dr`).

| Skill | Description |
| :--- | :--- |
| **`luma-dr-sync`** | Synchronizes Quarto Development Reference (`.qmd`) chapters, `_quarto.yml`, and BibTeX citations in `luma-dr` with `src/luma_ge/` Python changes in `luma-stack`. Includes AST diff and symbol verification scripts. |
| **`luma-stack-contracts`** | Cross-repository contract guard ensuring changes in `luma-stack` (`src/luma_ge/`) preserve expected signatures, return types, dictionary keys, DataFrame columns, `predictor_catalog` metadata, `RFE_CV`, and EE band/property names consumed by `luma-be` and `luma-fe`. |

---

## Prerequisites

- **To install:**
  - *Antigravity CLI:* `git` and `agy` CLI installed (or just `git` / a ZIP download for manual copy).
  - *`skills` CLI:* Node.js (for `npx`).
- **To run skills:**
  - `gee-guidelines`: None (pure agent instructions; `gee-javascript-guidelines` produces Code Editor-ready ES5 JavaScript and never runs locally in Node.js).
  - `luma-stack-contracts`: None for static audits; local `luma-be` / `luma-fe` checkouts for live consumer verification.
  - `luma-dr-sync`: **Python 3.10+** and **`git`** on `PATH` for helper scripts; **Quarto** (`quarto render`) to build/verify `.qmd` chapters.

---

## Installation

### Option A: Google Antigravity Plugin (CLI or Manual)

Clone this repository and install whichever plugin bundle you need:

```bash
git clone https://github.com/agilfahrezy11/geospatial_agent_skills.git
cd geospatial_agent_skills

# Install Google Earth Engine skills (for any GEE user)
agy plugin install ./plugins/gee-guidelines

# Install Luma development skills (for epistem-io Luma contributors)
agy plugin install ./plugins/luma-dev
```

**Without the `agy` CLI (manual copy):**

- **macOS / Linux:**
  - *Global (all workspaces):* Copy `plugins/gee-guidelines` (and/or `plugins/luma-dev`) into `~/.gemini/config/plugins/`.
  - *Project-scoped:* Copy into `<your-project>/.agents/plugins/`.
- **Windows (PowerShell):**
  - *Global (all workspaces):*
    ```powershell
    Copy-Item -Recurse ".\plugins\gee-guidelines" "$env:USERPROFILE\.gemini\config\plugins\gee-guidelines"
    ```
  - *Project-scoped:* Copy into `<your-project>\.agents\plugins\`.

### Option B: `skills` CLI (`npx skills`)

Install individual skills or all skills directly from GitHub into your agent's skill directory (works across Antigravity, Cursor, Codex, Gemini CLI, Claude Code, and other `SKILL.md`-compatible agents):

```bash
# List available skills in this repository
npx skills add agilfahrezy11/geospatial_agent_skills --list

# Install a single skill (e.g., GEE Python guidelines)
npx skills add agilfahrezy11/geospatial_agent_skills --skill gee-python-guidelines

# Install all skills
npx skills add agilfahrezy11/geospatial_agent_skills --all
```

### Updating

- **Antigravity CLI:** Run `git pull` inside your cloned `geospatial_agent_skills` folder, then re-run `agy plugin install ./plugins/<plugin-name>`.
- **`skills` CLI:** Re-run the `npx skills add agilfahrezy11/geospatial_agent_skills ...` command to fetch the latest version.

---

## How to Use

Once installed, skills activate **automatically** when your prompt matches their domain—you do not need to invoke them by file path. Example prompts:

- *"Write a cloud-masked Sentinel-2 composite script for the GEE Code Editor using Cloud Score+."* (`gee-javascript-guidelines`)
- *"Refactor this Earth Engine Python script to eliminate `.getInfo()` calls inside loops and cut EECU usage."* (`gee-python-guidelines`)
- *"Check whether my current `luma-stack` changes break any `luma-be` endpoints or `luma-fe` types."* (`luma-stack-contracts`)
- *"Sync the `luma-dr` Quarto chapters with the latest changes on this `luma-stack` branch."* (`luma-dr-sync`)

---

## Configuration & Repository Path Resolution (`luma-dev`)

The `gee-guidelines` plugin requires no configuration.

For **`luma-dev`** (`luma-dr-sync` and `luma-stack-contracts`), **never manually edit installed skill files**—future updates will overwrite those edits. Instead, both skills auto-resolve local checkouts in this order:

1. **Explicit paths in your prompt** (e.g., *"Sync `luma-dr` at `D:/repos/luma-dr` from `luma-stack` at `D:/repos/luma-stack`"*).
2. **Environment variables:** `LUMA_STACK_PATH`, `LUMA_DR_PATH`, `LUMA_BE_PATH`, `LUMA_FE_PATH`.
3. **Active workspace** (checks for `src/luma_ge/` or `_quarto.yml`).
4. **Sibling directories** (`../luma-stack`, `../luma-dr`, `../luma-be`, `../luma-fe` alongside your active workspace).

> **Confirmation & Nudge Behavior:** Whenever repository paths are not explicitly provided in your prompt, the agent displays any auto-detected paths (and their active Git branches) and asks you to **confirm or define your repository paths** before applying edits or cross-repo recommendations—so it never silently reads or modifies the wrong checkout.

### Setting Environment Variables (Optional)

If your checkouts are **not** sibling folders under the same parent directory, set the environment variables in your shell profile:

- **macOS / Linux (`~/.zshrc` or `~/.bashrc`):**
  ```bash
  export LUMA_STACK_PATH="/path/to/luma-stack"
  export LUMA_DR_PATH="/path/to/luma-dr"
  export LUMA_BE_PATH="/path/to/luma-be"
  export LUMA_FE_PATH="/path/to/luma-fe"
  ```
- **Windows (PowerShell `$PROFILE`):**
  ```powershell
  $env:LUMA_STACK_PATH = "C:\path\to\luma-stack"
  $env:LUMA_DR_PATH    = "C:\path\to\luma-dr"
  $env:LUMA_BE_PATH    = "C:\path\to\luma-be"
  $env:LUMA_FE_PATH    = "C:\path\to\luma-fe"
  ```

### Running `luma-dr-sync` Helper Scripts Directly

The agent calls these automatically, or you can run them directly from the installed skill folder:

```bash
# Summarize luma-stack changes against main (auto-resolves or accepts --repo)
python <path-to-skill>/scripts/luma_stack_diff.py --repo /path/to/luma-stack

# Verify symbols, @sec- anchors, and BibTeX keys in luma-dr
python <path-to-skill>/scripts/verify_dr_symbols.py --dr-root /path/to/luma-dr --luma-stack /path/to/luma-stack --changed
```

*(If `luma-be` and `luma-fe` are not checked out locally, `luma-stack-contracts` still audits changes statically via `references/contracts.md` and will nudge you to provide local paths if you want live code verification.)*

---

## Repository Structure

```text
geospatial_agent_skills/
├── .agents/
│   └── plugins.json                            # Workspace plugin discovery manifest
├── plugins/
│   ├── gee-guidelines/
│   │   ├── plugin.json                         # Antigravity plugin manifest
│   │   └── skills/
│   │       ├── gee-javascript-guidelines/
│   │       │   ├── SKILL.md
│   │       │   ├── evals/
│   │       │   └── references/
│   │       └── gee-python-guidelines/
│   │           ├── SKILL.md
│   │           └── references/
│   └── luma-dev/
│       ├── plugin.json                         # Antigravity plugin manifest
│       └── skills/
│           ├── luma-dr-sync/
│           │   ├── SKILL.md
│           │   ├── references/
│           │   └── scripts/
│           └── luma-stack-contracts/
│               ├── SKILL.md
│               ├── evals/
│               └── references/
├── .gitignore
├── LICENSE
└── README.md
```

---

## License

Released under the [MIT License](LICENSE).
