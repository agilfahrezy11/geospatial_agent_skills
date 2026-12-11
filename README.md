# Geospatial Agent Skills & Plugins

A collection of modular AI coding agent skills packaged as **Google Antigravity** plugins and compatible with the open `SKILL.md` (`npx skills`) ecosystem. This repository contain skills for Google Earth Engine (GEE) coding, and Land Use Mapping for All (Luma) development.

## Included Plugins & Skills

### 1. `gee-guidelines` — Google Earth Engine Guidelines
Reusable coding standards, execution-model rules, and API optimization patterns for Google Earth Engine (GEE).

| Skill | Description |
| :--- | :--- |
| **`gee-javascript-guidelines`** | Coding best practices, strict ES5 rules, and Code Editor constraints (`ee`, `Map`, `Export`, `ui`, `require('users/...')`) for GEE JavaScript scripts and modules. |
| **`gee-python-guidelines`** | GEE Python API (`ee`) rules covering lazy proxy DAG vs. boundary calls, EECU & `.getInfo()` optimization, lazy initialization, and integration with `geemap`, `pandas`, `geopandas`, and `scikit-learn`. |

### 2. `luma-dev` — Luma Development Kit
Workflow and cross-repository maintenance skills for the Luma Geospatial Engine ecosystem (`luma-stack`, `luma-be`, `luma-fe`, and `luma-dr`).

| Skill | Description |
| :--- | :--- |
| **`luma-dr-sync`** | Synchronizes Quarto Development Reference (`.qmd`) chapters, `_quarto.yml`, and BibTeX citations in `luma-dr` with `src/luma_ge/` Python changes in `luma-stack`. Includes AST diff and symbol verification scripts. |
| **`luma-stack-contracts`** | Cross-repository contract guard ensuring changes in `luma-stack` (`src/luma_ge/`) preserve expected signatures, return types, dictionary keys, DataFrame columns, and EE band names consumed by `luma-be` and `luma-fe`. |

---

## Repository Structure

```text
agent_skills/
├── .agents/
│   └── plugins.json                            # Workspace plugin discovery manifest
├── plugins/
│   ├── gee-guidelines/
│   │   ├── plugin.json                         # Antigravity plugin manifest
│   │   └── skills/
│   │       ├── gee-javascript-guidelines/
│   │       │   ├── SKILL.md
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
│               └── references/
├── .gitignore
├── LICENSE
└── README.md
```

---

## Installation

### Option A: Google Antigravity Plugin (CLI or Manual)

Clone this repository and install whichever plugin bundle you need:

```bash
git clone https://github.com/<owner>/agent_skills.git
cd agent_skills

# Install Google Earth Engine skills
agy plugin install ./plugins/gee-guidelines

# Install Luma development skills
agy plugin install ./plugins/luma-dev
```

**Without the `agy` CLI (manual copy):**
- **Global (all workspaces):** Copy `plugins/gee-guidelines` (and/or `plugins/luma-dev`) into `~/.gemini/config/plugins/`.
- **Project-scoped:** Copy the plugin directory into `<your-project>/.agents/plugins/`.

### Option B: `skills` CLI (`npx skills`)

Install individual skills or all skills directly from GitHub into your agent's skill directory:

```bash
# List available skills in this repository
npx skills add <owner>/agent_skills --list

# Install a single skill (e.g. GEE Python guidelines)
npx skills add <owner>/agent_skills --skill gee-python-guidelines

# Install all skills
npx skills add <owner>/agent_skills --all
```

---

## Configuration & Repository Path Resolution (`luma-dev`)

The `gee-guidelines` plugin has zero external runtime dependencies and works out of the box on any machine.

For **`luma-dev`** (`luma-dr-sync` and `luma-stack-contracts`), no manual edits to installed skill files are required. Both skills auto-resolve local checkouts in this order:

1. **Explicit paths in your prompt** (e.g., *"Sync `luma-dr` at `/path/to/luma-dr` from `luma-stack` at `/path/to/luma-stack`"*).
2. **Environment variables**: `LUMA_STACK_PATH`, `LUMA_DR_PATH`, `LUMA_BE_PATH`, `LUMA_FE_PATH`.
3. **Active workspace** (checks for `src/luma_ge/` or `_quarto.yml`).
4. **Sibling directories** (`../luma-stack`, `../luma-dr`, `../luma-be`, `../luma-fe` alongside your active workspace).

> **Confirmation & Nudge Behavior:** Whenever repository paths are not explicitly provided in your prompt, the agent will display any auto-detected paths (and their active Git branches) and ask you to **confirm or define your repository paths** before applying edits or cross-repo recommendations—so it never silently reads or modifies the wrong checkout.

### Recommended Setup & CLI Overrides

- **Zero-config layout:** Clone `luma-stack`, `luma-dr`, `luma-be`, and `luma-fe` under the same parent directory, or export `LUMA_STACK_PATH`, `LUMA_DR_PATH`, `LUMA_BE_PATH`, and `LUMA_FE_PATH` in your shell profile.
- **`luma-dr-sync` helper scripts** (require **Python 3.10+** and **`git`** on `PATH`):
  ```bash
  # Summarize luma-stack changes against main (auto-resolves or accepts --repo)
  python <path-to-skill>/scripts/luma_stack_diff.py --repo /path/to/luma-stack

  # Verify symbols, @sec- anchors, and BibTeX keys in luma-dr
  python <path-to-skill>/scripts/verify_dr_symbols.py --dr-root /path/to/luma-dr --luma-stack /path/to/luma-stack --changed
  ```
- **Static fallback (`luma-stack-contracts`):** If `luma-be` and `luma-fe` are not checked out locally, `luma-stack-contracts` still audits changes statically via `references/contracts.md` and will nudge you to share local checkout paths if you want live code verification.

---

## License

Released under the [MIT License](LICENSE).
