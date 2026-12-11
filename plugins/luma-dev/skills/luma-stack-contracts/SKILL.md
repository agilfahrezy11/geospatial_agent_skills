---
name: luma-stack-contracts
description: Cross-repo contract guard for Luma Geospatial Engine (luma_ge) changes affecting luma-be and luma-fe. Use whenever editing, refactoring, or adding features to src/luma_ge/ (function signatures, return types, dict keys, DataFrame columns, Earth Engine band/property names, default schemes, predictor_catalog metadata, RFE_CV, or separability comparisons), or when reviewing whether a luma-stack change breaks backend endpoints, report generation, or frontend UI/types.
---

# Luma Stack Cross-Repo Contract Guard

`luma-be` installs `luma_ge` from a pinned `luma-stack` commit (`requirements.txt`: `luma_ge @ git+https://github.com/epistem-io/luma-stack.git@<sha>`) and exposes it over Flask JSON, NDJSON-streaming, and PDF-report endpoints consumed by `luma-fe`. Any silent change to a `luma_ge` signature, return shape, band/property name, DataFrame column, `predictor_catalog` schema, or registry breaks `luma-be` or `luma-fe` once `luma-be` bumps its pinned commit.

## Workflow

Execute these steps whenever modifying `src/luma_ge/` or assessing a `luma-stack` change:

### 1. Identify the changed `luma_ge` surface
Pinpoint every public symbol, parameter, return value, Earth Engine band/property name, DataFrame column, `predictor_catalog` field, or config dictionary touched by the change.

### 2. Resolve & confirm `luma-be` / `luma-fe` paths, then trace consumers
Read [`references/contracts.md`](references/contracts.md) for the exact `luma_ge` → `luma-be` → `luma-fe` contract map and known invariants.

Resolve downstream repository paths in priority order: (1) explicit paths provided by the user, (2) `LUMA_BE_PATH` and `LUMA_FE_PATH` environment variables, (3) active workspace folders, or (4) sibling directories `../luma-be` and `../luma-fe` relative to `luma-stack`:
- **Confirm & nudge**:
  - When `luma-be` / `luma-fe` checkouts are auto-resolved (not explicitly specified by the user), report the detected paths (and their active branch/HEAD) to the user and nudge them to confirm those paths—or specify custom checkout paths / set `LUMA_BE_PATH` & `LUMA_FE_PATH`—especially before proposing or applying coordinated multi-repo changes.
  - When `luma-be` or `luma-fe` cannot be found on disk, rely on [`references/contracts.md`](references/contracts.md) for static contract verification **and nudge the user** to share their local `luma-be` / `luma-fe` paths (or set `LUMA_BE_PATH` / `LUMA_FE_PATH`) if they want live consumer verification against their latest local pull.
- When local checkouts are available, inspect the mapped consumer files directly so verification reflects live code rather than static assumptions:
  - Search `<luma-be>/application` and `<luma-be>/worker_export.py` for the modified `luma_ge` module or method name.
  - Acquisition calls (`get_optical_data`, `get_s2_optical_data`, `apply_s2_scale_factors`, `get_thermal_bands`, `get_temporal_composite`) are wrapped in `<luma-be>/application/logic/luma/composite.py`; check there first, plus `image_mosaic.py`, `lulc_map.py`, and `report/service.py` (`scene_list`).
  - Predictor discovery, stacking, preview, download, and RFE optimization flow through `<luma-be>/application/logic/luma/predictor.py`, `predictor_rules.py`, `predictor_vis.py`, `predictor_optimizer.py`, `engine_compat.py`, and `report/context.py`.
  - Follow any affected Flask route in `<luma-be>/application/apis/` and logic module in `<luma-be>/application/logic/` to its `luma-fe` caller via `<luma-fe>/src/constants.ts`, `<luma-fe>/src/lib/predictorsApi.ts`, and `<luma-fe>/src/types/types.d.ts` (note UI feature switches `FEATURE_PREDICTOR_OPTIMIZER` and `FEATURE_REPORT_DOWNLOAD` in `constants.ts`—backend endpoints remain live even while UI switches are `false`).

### 3. Classify breaking vs. non-breaking impact
- **Non-breaking** (safe for `luma-stack` alone):
  - Internal implementation or performance changes that preserve exact parameter names/defaults, return type, dict keys, DataFrame columns, and EE band/property names.
  - Adding new optional keyword arguments with backwards-compatible defaults.
  - Adding extra dict keys when `luma-be` reads by key (not tuple unpacking or exact equality), or adding a new `spectral`/`terrain`/`distance` entry in `predictor_catalog` that conforms to existing `type`, `category`, and `required_bands` conventions.
- **Breaking** (requires a backwards-compatibility shim OR coordinated PRs in `luma-be` / `luma-fe` + a `requirements.txt` SHA bump):
  - Changing a return type (e.g., `ee.Image` ↔ `dict`, tuple arity, DataFrame ↔ dict) or removing/renaming `result['predictors']` keys (`'original_bands'`, `'spectral'`, etc.) in `PredictorCalculation.compute_predictors`.
  - Renaming or removing dict keys, DataFrame columns (including `get_separability_df` `TD_Distance`/`Class*_ID` or `compare_predictor_sets` `Predictor_Set`/`Overall_Silhouette` columns), or EE band/property names (`RED`, `GREEN`, `BLUE`, `NIR`, `SWIR1`, `SWIR2`, `THERMAL`, `S1_VV`, `S1_VH`, `S1_VV_VH`, `PALSAR_HH`, `PALSAR_HV`, `PALSAR_HH_HV`, `elevation`, `slope`, `aspect`, `landform`, `dist_roads`, `dist_coast`, `dist_settlement`, `classification`, `remapped`, `CLOUD_COVER_LAND`, `CLOUDY_PIXEL_PERCENTAGE`, `WRS_PATH`, `WRS_ROW`, `MGRS_TILE`, `system:index`, `system:time_start`).
  - Changing `predictor_catalog` schema keys (`type`, `category`, `long_name`, `description`, `required_bands`), radar catalog names (`'VV'`, `'VH'`, `'VV-VH Ratio'`, `'HH'`, `'HV'`, `'HV-HH Ratio'`), or `RFE_CV` methods/callback signature (`progress_callback(completed, total, phase)`, `get_ranking()`, `get_support()`, `feature_importances_`).
  - Changing value scales or indexing assumptions (e.g., `evaluate_model` vs. `thematic_accuracy` `overall_accuracy` 0–1 vs. 0–100; `errorMatrix` arrays indexed by `0..max class_id`; `Class*_ID` string vs. int).
  - Altering default scheme names (`RESTORE+ Project`), scheme dict keys (`ID`, `Class Name`, `Color Code`), or sensor keys (`L1_RAW`..`L9_SR`, `S2_SR`).

### 4. Apply compatibility strategy & report downstream impact
1. **Prefer backwards compatibility in `luma_ge`** unless a breaking API change is explicitly requested:
   - Keep legacy default behavior for existing arguments (new behavior opt-in via optional kwargs).
   - Provide adapter/alias fields or preserve expected band/column/property names.
2. **If a breaking contract change is intentional** (or you detect existing drift between `luma-stack` and `luma-be`):
   - Call out the exact mismatch clearly before finishing.
   - List the exact files and lines in `luma-be` (routes/logic, `predictor_rules.py`, `report/`, `worker_export.py`, `requirements.txt` SHA) and `luma-fe` (`constants.ts`, `predictorsApi.ts`, `types.d.ts`, React components/contexts) that must be updated together.
3. **Run `luma-stack` tests** relevant to the modified module after your final edit.

**Completion criterion:** Every modified `luma_ge` symbol is traced through `luma-be` to `luma-fe` (or confirmed unused downstream), with breaking risks either mitigated in `luma_ge` or documented with exact downstream edits.
