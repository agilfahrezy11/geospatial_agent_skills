---
name: luma-stack-contracts
description: Cross-repo contract guard for Luma Geospatial Engine (luma_ge) changes affecting luma-be and luma-fe. Use whenever editing, refactoring, or adding features to src/luma_ge/ (function signatures, return types, dict keys, DataFrame columns, Earth Engine band names, default schemes, or predictor configs), or when reviewing whether a luma-stack change breaks backend endpoints or frontend UI/types.
---

# Luma Stack Cross-Repo Contract Guard

`luma-be` installs `luma_ge` directly from `luma-stack` (`requirements.txt`: `luma_ge @ git+https://github.com/epistem-io/luma-stack.git`) and exposes it over Flask JSON and NDJSON-streaming endpoints consumed by `luma-fe`. Any silent change to a `luma_ge` signature, return shape, band name, column name, or registry breaks `luma-be` or `luma-fe` at runtime.

## Workflow

Execute these steps whenever modifying `src/luma_ge/` or assessing a `luma-stack` change:

### 1. Identify the changed `luma_ge` surface
Pinpoint every public symbol, parameter, return value, Earth Engine band/property name, DataFrame column, or config dictionary touched by the change.

### 2. Trace consumers in `luma-be` and `luma-fe`
Read [`references/contracts.md`](references/contracts.md) for the exact `luma_ge` → `luma-be` → `luma-fe` contract map and known invariants.

If sibling repositories exist on disk (`..\luma-be` and `..\luma-fe`), inspect the mapped consumer files directly so verification reflects live code rather than static assumptions:
- Search `..\luma-be\application` for the modified `luma_ge` module or method name.
- Acquisition calls (`get_optical_data`, `get_s2_optical_data`, `get_thermal_bands`, `get_temporal_composite`) are wrapped in `..\luma-be\application\logic\luma\composite.py`; start there, then check the `image_mosaic.py` / `lulc_map.py` call sites.
- Follow any affected Flask route in `..\luma-be\application\apis\` and logic module in `..\luma-be\application\logic\` to its `luma-fe` caller via `..\luma-fe\src\constants.ts` and `..\luma-fe\src\types\types.d.ts`.

### 3. Classify breaking vs. non-breaking impact
- **Non-breaking** (safe for `luma-stack` alone):
  - Internal implementation or performance changes that preserve exact parameter names/defaults, return type, dict keys, DataFrame columns, and EE band names.
  - Adding new optional keyword arguments with backwards-compatible defaults.
  - Adding extra dict keys when `luma-be` reads by key (not tuple unpacking or exact equality).
- **Breaking** (requires a backwards-compatibility shim OR coordinated PRs in `luma-be` / `luma-fe`):
  - Changing a return type (e.g., `ee.Image` ↔ `dict`, tuple arity, DataFrame ↔ dict).
  - Renaming or removing dict keys, DataFrame columns, or EE band/property names (`RED`, `GREEN`, `BLUE`, `NIR`, `SWIR1`, `SWIR2`, `THERMAL`, `classification`, `remapped`, `CLOUD_COVER_LAND`, `CLOUDY_PIXEL_PERCENTAGE`, `system:index`, `system:time_start`).
  - Changing value scales or indexing assumptions (e.g., `evaluate_model` vs. `thematic_accuracy` `overall_accuracy` 0–1 vs. 0–100; `errorMatrix` arrays indexed by `0..max class_id`; `Class*_ID` string vs. int).
  - Altering default scheme names (`RESTORE+ Project`), scheme dict keys (`ID`, `Class Name`, `Color Code`), sensor keys (`L1_RAW`..`L9_SR`), or `predictor_config` keys.

### 4. Apply compatibility strategy & report downstream impact
1. **Prefer backwards compatibility in `luma_ge`** unless a breaking API change is explicitly requested:
   - Keep legacy default behavior for existing arguments (new behavior opt-in via optional kwargs).
   - Provide adapter/alias fields or preserve expected band/column names.
2. **If a breaking contract change is intentional** (or you detect existing drift between `luma-stack` and `luma-be`):
   - Call out the exact mismatch clearly before finishing.
   - List the exact files and lines in `luma-be` and `luma-fe` that must be updated together (route/logic, `worker_export.py`, `types.d.ts`, React components/contexts).
3. **Run `luma-stack` tests** relevant to the modified module after your final edit.

**Completion criterion:** Every modified `luma_ge` symbol is traced through `luma-be` to `luma-fe` (or confirmed unused downstream), with breaking risks either mitigated in `luma_ge` or documented with exact downstream edits.
