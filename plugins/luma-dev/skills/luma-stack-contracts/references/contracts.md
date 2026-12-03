# Luma Cross-Repo Contracts (`luma-stack` → `luma-be` → `luma-fe`)

## Table of Contents
1. [Repository Topology](#1-repository-topology)
2. [Module-by-Module Contract Matrix](#2-module-by-module-contract-matrix)
3. [Streaming & Async Export Contracts](#3-streaming--async-export-contracts)
4. [Known Coupling Gotchas & Active Drift](#4-known-coupling-gotchas--active-drift)

---

## 1. Repository Topology

- **`luma-stack` (`luma_ge`)**: Core Python geospatial/GEE package (`src/luma_ge/`). Installed in `luma-be/requirements.txt` as `luma_ge @ git+https://github.com/epistem-io/luma-stack.git`.
- **`luma-be`**: Flask 3 + SQLAlchemy + PostGIS REST API (`application/`) plus standalone Pub/Sub GeoTIFF export worker (`worker_export.py`). Imports `luma_ge` in `application/__init__.py`, `application/logic/geos/aoi.py`, and `application/logic/luma/*.py`.
- **`luma-fe`**: Next.js 16 + React 19 + OpenLayers 10 app (`src/`). Calls `luma-be` endpoints defined in `src/constants.ts` and typed in `src/types/types.d.ts`.

---

## 2. Module-by-Module Contract Matrix

### Module 0: Initialization (`luma_ge/__init__.py`, `ee_config.py`)
- **`luma_ge` export**: `auto_initialize() -> bool`
- **`luma-be` caller**: `application/__init__.py` (exits process on `False` or exception; imported by both Flask app and `worker_export.py`).
- **Contract invariant**: Must remain importable at package root and return truthy `True` when `GOOGLE_APPLICATION_CREDENTIALS` / service account JSON is configured.

### Input Utilities (`luma_ge/input_utils.py`)
- **`shapefile_validator(verbose=True).validate_and_fix_geometry(gdf)`**:
  - Called in `luma-be/application/logic/geos/aoi.py` (`process_zip_and_get_polygon`).
  - **Expects**: Returns cleaned `GeoDataFrame` or `None` on failure. Caller then drops Z coordinates, dissolves, and returns GeoJSON.
- **`EE_converter(verbose=True).convert_roi_gdf(gdf)`**:
  - Called in `luma-be/application/logic/luma/lulc_map.py`, `separability.py`, `thematic.py`.
  - **Expects**: Accepts `GeoDataFrame` with `class_id` (and optionally `class_name`, `class_color`) + `geometry` (Point/MultiPoint/Polygon/MultiPolygon in EPSG:4326) and returns `ee.FeatureCollection` preserving all non-geometry columns as feature properties.

### Data Acquisition & Mosaic (`luma_ge/data_acquisition.py`)
- **`Reflectance_Data.get_optical_data(aoi=..., start_date=..., end_date=..., optical_data=..., cloud_cover=..., verbose=False, compute_detailed_stats=False)`**:
  - Called in `luma-be/application/logic/luma/composite.py`, `image_mosaic.py`, `lulc_map.py`.
  - **Expects**:
    - Supported `optical_data` keys: `L1_RAW`, `L2_RAW`, `L3_RAW`, `L4_SR`, `L5_SR`, `L7_SR`, `L8_SR`, `L9_SR`, **`S2_SR`** (validated in `luma-be/application/apis/luma/routes.py` and `luma-fe/src/constants.ts` `SATELLITE_OPTIONS_ARRAY`). `S2_SR` is **not** served by `get_optical_data`: `luma-be` routes it to `Reflectance_Data.get_s2_optical_data(aoi, start_date, end_date, cloud_cover, verbose, compute_detailed_stats)` and then `collection.map(reflectance.apply_s2_scale_factors)` (raw DN 0–10000 → 0–1).
    - **`luma-be` chokepoint**: `luma-be/application/logic/luma/composite.py` now owns every `luma_ge` acquisition call through helpers `get_optical_collection`, `get_thermal_collection`, `median_composite`, `cloud_property`, `is_sentinel2`, and constants `SENTINEL2_SENSORS`, `NO_THERMAL_SENSORS`. `image_mosaic.py` and `lulc_map.py` import these helpers instead of calling `luma_ge` directly (verify other callers with a search rather than assuming).
    - Returns `(ee.ImageCollection, dict)`.
    - Images in `collection` must have renamed standardized bands **`RED`, `GREEN`, `BLUE`, `NIR`, `SWIR1`, `SWIR2`** (hardcoded in `image_mosaic.py` `BAND_COMBINATIONS`, for both Landsat and Sentinel-2) and scene properties **`system:index`**, **`system:time_start`**, plus the sensor's cloud property: **`CLOUD_COVER_LAND`** for Landsat, **`CLOUDY_PIXEL_PERCENTAGE`** for `S2_SR` (read by `_generate_fast` via `aggregate_array(cloud_property(optical_data))` in `image_mosaic.py`).
- **`Reflectance_Data.get_thermal_bands(aoi=..., start_date=..., end_date=..., thermal_data=..., cloud_cover=..., verbose=False, compute_detailed_stats=False)`**:
  - Called (via `composite.get_thermal_collection`) only when `optical_data not in NO_THERMAL_SENSORS` (`L1_RAW`, `L2_RAW`, `L3_RAW`, `S2_SR`) with `thermal_data = optical_data.replace('_SR', '_TOA')`.
  - **Expects**: Returns `(ee.ImageCollection, dict)` with single band `'THERMAL'` (visualized with `min: 286, max: 300`).
- **`Reflectance_Stats.get_collection_statistics(collection, compute_stats=True, print_report=...)`**:
  - Called in `composite.py`, `image_mosaic.py` (when `MOSAIC_FAST_PATH=0`), and `lulc_map.py`.
  - **Expects keys**: `'total_images'` (or `'num_images'`), `'Scene_ids'`, `'individual_dates'`, `'cloud_cover': {'values': [...]}`.
  - `image_mosaic.py` passes the optional kwarg `cloud_property='CLOUDY_PIXEL_PERCENTAGE'` **only for `S2_SR`** (Landsat uses the default `'CLOUD_COVER_LAND'`). Keep this keyword name and default.
- **`final_Image.get_temporal_composite(collection, aoi, reducer='median', verbose=False)`**:
  - Called only through `luma-be/application/logic/luma/composite.py::median_composite`, which does `result['image'] if isinstance(result, dict) else result`; `composite.py`, `image_mosaic.py`, `lulc_map.py` then call `.addBands(thermal_median).toFloat()` on the unwrapped `ee.Image`.
  - **Resolved drift (was a break)**: `luma-stack` returns `{'image', 'metadata', 'coverage'}`; `luma-be` now unwraps it. `luma_ge` may add dict keys or (via `return_image_only=True`) return an `ee.Image`, but must keep `'image'` as the key. See [Section 4](#4-known-coupling-gotchas--active-drift).
- **Frontend mosaic coupling (`luma-fe/src/contexts/mapContext.tsx`)**:
  - Filters `results.layers` by exact layer names in `INCLUDED_MOSAIC`:
    - `'Composite - True Color (RGB)'` (default visible)
    - `'Composite - False Color Infrared (NIR/Red/Green)'`
    - `'Composite - Land/Water (NIR/SWIR1/RED)'`
  - Reads `results.statistics` (`min`, `max`, `mean`), `results.summary[]` (`scene_id`, `tanggal_perekaman`, `tutupan_awan`), and `results.download_url` (`null` triggers lazy fetch via `GET /api/v1/luma/image-mosaic/download-url`; `""` shows download-unavailable toast).

### Classification Scheme (`luma_ge/classification_scheme.py`)
- **`LULC_Scheme_Manager.get_default_schemes()`**:
  - Called in `luma-be/application/logic/luma/lulc_classes.py` (`get_default_classes_list`).
  - **Expects**: Dict whose first key maps to list of dicts containing `'ID'`, `'Class Name'`, `'Color Code'`. Must stay aligned with `DEFAULT_LUC` in `luma-fe/src/constants.ts` and `data_training_indonesia_lulc` PostGIS table (`kelas` column).
- **Prebuilt scheme usage in `luma-be/application/logic/luma/lulc_map.py`**:
  - `manager = LULC_Scheme_Manager()`
  - `manager.load_default_scheme('RESTORE+ Project')`
  - `manager.get_dataframe()` → passed as `classification_df` (must contain `'ID'` column)
  - `manager.store_classes_of_interest(scheme_name='RESTORE+ Project', classes_of_interest=[int...])`
  - `manager.classes` → passed to `Generate_LULC.classify_from_prebuilt`

### Predictors (`luma_ge/predictor.py`)
- **`PredictorCalculation.compute_predictors(composite=..., aoi=..., predictor_config=..., collection=...)`**:
  - Called in `lulc_map.py` and `thematic.py` when `luma.use_predictor` is truthy.
  - **Expects input `predictor_config`** (built by `luma-be/application/logic/luma/predictor.py` from `luma-fe/src/app/[locale]/components/lulcPredictors.ts`):
    ```python
    {
      "individual_predictors": {
        "elevation": bool,
        "slope": bool,
        "aspect": bool,
        "spectral_indices": list[str]
      },
      "terrain": bool,
      "spectral_indices": list[str],
      "index_coefficients": {}
    }
    ```
  - **Allowed predictor IDs** are defined in `luma-be/application/logic/luma/predictor.py` as `TERRAIN_PREDICTORS = [ELEVATION, SLOPE, ASPECT]` and `SPECTRAL_PREDICTORS = [NDVI, EVI, SAVI, MSAVI, OSAVI, ARVI, GBNDVI, GNDVI, MNDWI, NDMI, AWEInsh, NDBI, DBSI, MBI]`, with `CONFLICTING_PREDICTORS = [("EVI", "SAVI")]` (selecting both raises `ERR_VALIDATION`). Any ID in `spectral_indices` is forwarded to `luma_ge`'s `SpectralCalculator`, so every allowlisted ID must exist there. `luma-fe` mirrors the list in `LULC_PREDICTOR_GROUPS` (`vegetation`, `waterHumidity`, `landBuiltUp`, `terrain`) with `conflictsWith` (`EVI`↔`SAVI`) and `predictorConflict` i18n. Adding a predictor means updating all three repos' lists (+ `messages/en.json`/`id.json` only for new groups).
  - **Expects return key**: `result['stacked_predictors']` (`ee.Image` containing original composite bands + computed predictor bands).
  - **Note**: `worker_export.py` also parses `luma.predictor_config['individual_predictors']` to build GeoTIFF metadata tags.

### Sample Quality / Separability (`luma_ge/sample_data_quality.py`)
- **`sample_quality(training_data=roi_ee, image=image, class_property='class_id', region=aoi, class_name_property='class_name')`**
  - Called in `luma-be/application/logic/luma/separability.py` → `GET /api/v1/luma/training-data/separability` → `luma-fe` `fetchSampleQuality` (`SampleQualityCard.tsx`, `DataTrainingComponent.tsx`).
- **`extract_spectral_values(scale=scale, max_pixels_per_class=max_pixels_per_class)`**:
  - **Expects**: `pandas.DataFrame` containing `'class_id'` column (empty DataFrame if no pixels extracted).
  - **Bounds enforced by `luma-be` & `luma-fe`**: `scale` in `10..1000` (default session spatial resolution), `max_pixels_per_class` in `1000..10000` (default `5000`).
- **`get_separability_df(pixel_extract, method='TD')`**:
  - Consumed by `luma-be/application/logic/luma/separability_summary.py` (`build_summary`), which expects columns:
    - `'Class1_ID'`, `'Class1_Name'`, `'Class2_ID'`, `'Class2_Name'`, `'TD_Distance'`, `'Separability_Level'`
  - **Assumption**: `Class1_ID` / `Class2_ID` are stringified ints (`int(c)` must succeed in `separability_summary.py`).
  - `luma-fe` (`SampleQualityResult` in `types.d.ts`) consumes: `mean_td`, `overall` (`"good" | "med" | "poor"`), `pair_counts`, `classes_good`, `classes_total`, `classes_analyzed`, `classes_dropped`, `low_sample_classes`, `problem_pairs`.

### Classification, Feature Importance & Model Evaluation (`luma_ge/classification.py`)
- **`FeatureExtraction().stratified_split(roi=roi_ee, image=image, class_prop='class_id', pixel_size=..., train_ratio=...)`**:
  - Called in `lulc_map.py` and `thematic.py`. Returns `(train_data_split, testing_data_split)` (`ee.FeatureCollection` pair).
- **`Generate_LULC().hard_classification(training_data=..., class_property='class_id', image=image, ntrees=..., v_split=None, min_leaf=..., return_model=True|False)`**:
  - Called in `lulc_map.py` (`return_model=True`) and `thematic.py` (`return_model=False`).
  - **Expects**: Classified `ee.Image` has band named **`'classification'`** (selected explicitly in `lulc_map.py` composition calculation and `thematic.py` per-point sampling).
- **`Generate_LULC().classify_from_prebuilt(scheme_name='RESTORE+ Project', aoi=aoi, year=..., scheme_classes=manager.classes)`**:
  - Called in `lulc_map.py` visualization step as fallback / comparison layer.
  - **Expects keys**: `'final_map'` (`ee.Image`), `'vis_params'` (`dict`), `'scheme'` (`str`), `'year_used'` (`int`).
- **`Generate_LULC().reclassify_map_by_classes(classification_map=..., classification_df=scheme_df, selected_classes=selection)`**:
  - Called in `lulc_map.py`. Returns `(reclassified_map, _info)`. `lulc_map.py` masks out `999` and sets `prebuilt_vis['bands'] = ['remapped']`.
- **`Generate_LULC().get_feature_importance(trained_model, training_data=train_data_split, class_property='class_id')`**:
  - Called in `lulc_map.py`. `importance_df.to_dict('records')` is sent directly to `luma-fe`, which types it as `{ Band: string; Importance: number }[]` (`types.d.ts`).
- **`Generate_LULC().evaluate_model(trained_model=trained_model, test_data=testing_data_split, class_property='class_id')`**:
  - Called in `lulc_map.py`.
  - **Expects keys**: `'overall_accuracy'` (**0–1 float**, multiplied by `100` in `lulc_map.py`), `'kappa'`, `'f1_scores'`, `'recall'`, `'precision'`, `'gmean_per_class'`, `'overall_gmean'`, `'confusion_matrix'`, `'actual_class_ids'`, `'predicted_class_ids'`.
  - **Indexing assumption in `lulc_map.py`**: `recalls`, `precisions`, `f1_scores`, `gmean_per_class` are assumed to be indexed by `class_id` (`0..max_id`) when building `per_class`.

### Thematic Accuracy Assessment (`luma_ge/accuracy.py`)
- **`thematic_accuracy().run_accuracy_assessment(lcmap=lcmap, validation_data=validation_ee, class_property='class_id', scale=...)`**:
  - Called in `luma-be/application/logic/luma/thematic.py` (`assess`) → `POST /api/v1/luma/thematic-accuracy` → `luma-fe` `YourMapComponent.tsx` & `ThematicAccuracyDetailDialog.tsx`.
  - **Expects**:
    - `lcmap` has `'classification'` band.
    - Returns `(success: bool, results: dict)`. On failure, `results['error']`.
    - On success, `results` has keys: `'producer_accuracy'`, `'user_accuracy'`, `'f1_scores'` (all indexed by `class_id`), `'overall_accuracy'` (**0–1 float**, forwarded raw to `luma-fe`, which multiplies by `100`), `'overall_accuracy_ci'` (2-tuple), `'confidence_level'`, `'kappa'`, `'confusion_matrix'`, `'n_total'`, `'n_correct'`, `'scale'`.

---

## 3. Streaming & Async Export Contracts

- **`GET /api/v1/luma/lulc-map`** (`application/x-ndjson`) in `luma-be/application/logic/luma/lulc_map.py` streams lines `{process, data, w, a, next}` consumed by `luma-fe/src/app/[locale]/components/YourMapComponent.tsx`:
  - `'visualization'` → `data.layers` (`layers[0].url` rendered as OpenLayers XYZ `TileLayer` `zIndex: 15`)
  - `'calculate lulc composition'` → `data.lulc_composition[]` (`class_id`, `class_name`, `class_color`, `area_m2`, `proportion`)
  - `'feature importance'` → `data.feature_importance[]` (`Band`, `Importance`)
  - `'evaluate model quality'` → `data.model_quality` (`overall_accuracy` in 0–100, `kappa`, `average_f1_score`, `gmean_score`, `per_class`, `confusion_matrix`, `actual_class_ids`, `predicted_class_ids`)
  - Note: `luma-fe` checks `'get download url'` (legacy), while `luma-be` now emits `'process export'` + `'end'` and queues an async Pub/Sub job (`luma_export_job` with `ee.serializer.encode(export_image.toInt())`), decoded later in `worker_export.py` via `ee.deserializer.decode`.

---

## 4. Known Coupling Gotchas & Active Drift

1. **`final_Image.get_temporal_composite()` return type (drift resolved, keep it that way)**:
   - `luma-stack` returns `{'image': ee.Image, 'metadata': dict, 'coverage': ...}` by default.
   - `luma-be` unwraps it in `composite.py::median_composite`. Removing/renaming `'image'` would break `composite.py`, `image_mosaic.py` (both paths), and `lulc_map.py`.
   - `luma-be/requirements.txt` still installs `luma_ge` unpinned from git `main`, so any breaking change reaches `luma-be` on its next build.
2. **Accuracy percentage scale split**:
   - `lulc-map` (`evaluate_model`) multiplies `overall_accuracy` by `100` in `luma-be` before sending to `luma-fe`.
   - `thematic-accuracy` (`thematic_accuracy.run_accuracy_assessment`) sends `overall_accuracy` as `0..1` and `luma-fe` multiplies by `100` (`YourMapComponent.tsx`). Never change `overall_accuracy` units in `luma_ge` without checking both callers.
3. **Class ID indexing in confusion/accuracy arrays**:
   - Both `lulc_map.py` and `thematic.py` index `producer_accuracy`/`user_accuracy`/`recall`/`precision`/`f1_scores` directly by `class_id` (`0..max_id`), assuming Earth Engine `errorMatrix` returns dense 0-based class-ID-indexed arrays.
4. **Hardcoded band and cloud-property names (Landsat and Sentinel-2)**:
   - `image_mosaic.py` (`BAND_COMBINATIONS`) expects `RED`, `GREEN`, `BLUE`, `NIR`, `SWIR1`, `SWIR2` (and `THERMAL`, Landsat only) on both Landsat and `S2_SR` collections, plus `CLOUD_COVER_LAND` (Landsat) or `CLOUDY_PIXEL_PERCENTAGE` (`S2_SR`). Changing band aliases or cloud property names in `luma_ge` breaks `image_mosaic.py` and the band names used by `lulc_map.py`.
5. **Spatial resolution and sensor coupling**:
   - `luma-be` `routes.py` accepts `spatial_resolution` in `(10, 30, 100)` (500/1000 were removed) and rejects `10` unless `landsat_version == 'S2_SR'`. The value is stored in `luma.spatial_resolution` and used as `scale`/`pixel_size` in `lulc_map.py`, `thematic.py`, `separability.py`, and the export worker, so `luma_ge` functions taking `scale`/`pixel_size` must keep working at 10 m.
   - `luma-fe` mirrors this: `SATELLITE_OPTIONS_ARRAY` has `S2_SR` (`startYear: 2015`, `minSpatialResolution: 10`) and `getAvailableSatelliteOptionsByYearRange(start, end, spatialResolution)` hides sensors that cannot supply the chosen resolution (default minimum 30 m). Adding a sensor or resolution means updating `routes.py`, `composite.py` (`SENTINEL2_SENSORS`/`NO_THERMAL_SENSORS`/`cloud_property`), and `constants.ts` together.
6. **Training-class sync before upload (`luma-fe` → `luma-be`)**:
   - For the uploaded-classes flow, `DataTrainingComponent.tsx` first POSTs edited `classes` (`id`, `class`, `color`) to `LUC_UPDATE_URL`, then uploads the training file; `luma-be` matches and colours points against its own copy. The `id`/`class`/`color` keys are part of the contract.

---

## 5. Multitemporal & Post-Classification Contracts (`multitemporal_analysis_support`)

All single-period contracts in Sections 1?4 remain 100% backwards-compatible. The additions below expand `luma_ge` for $N \ge 2$ period Batch / Model Transfer workflows without modifying `src/luma_ge/predictor.py`.

### Package Root Exports (`luma_ge/__init__.py`)
- Lazily exported via `__getattr__` (preserving `is_ee_initialized() == False` on import):
  `BRDF_Correction`, `Topographic_Correction`, `PeriodConfig`, `MultitemporalAnalysis`, `compute_multitemporal_predictors`, `ConsistencyAnalyzer`, `compute_log_loss_from_arrays`.

### Imagery Correction & Multitemporal Acquisition (`imagery_correction.py`, `data_acquisition.py`)
- **`Topographic_Correction(dem=None, sun_zenith_threshold=75.0)`** & **`BRDF_Correction(bands=DEFAULT_OPTICAL_BANDS)`**: `correct_image(img)` and `correct_collection(col)` (preserves scene properties via `copyProperties`, dynamic `system:time_start` sun geometry).
- **`Reflectance_Data.get_hls_optical_data(...)`**: Supports `'HLS'`, `'HLS_L30'`, `'HLS_S30'` (>= `2013-04-01`), unified `Fmask` cloud/shadow masking, `0.0001` scaling, standardized `BLUE..SWIR2` bands.
- **`Reflectance_Data.apply_brdf_harmonization(collection, optical_data)`**: Roy et al. (2016) TM/ETM+ ? OLI coefficients on `L4_SR`/`L5_SR`/`L7_SR`.
- **`Reflectance_Data.get_multitemporal_optical_data(aoi, periods, ...)`**: Chronologically sorts $N \ge 2$ periods and returns `{'periods': {label: {...}}, 'period_order': [...]}`.
- **`final_Image.get_temporal_composite(..., return_image_only=False)`**: Default `False` preserves `dict` contract; `True` returns `ee.Image` directly.
- **`final_Image.get_multitemporal_composites(collections_by_period, aoi, reference_period='baseline', drop_aerosol=True, harmonize_sensors=True, histogram_match=True, ...)`**:
  - Always drops `'AEROSOL'` from `L8_SR`/`L9_SR` composites, scales raw `S2_SR` (`0-10000` -> `[0, 1]`), aliases MSS `NIR2 -> NIR`, computes ordered `common_bands`, and performs server-side piecewise-linear CDF `histogram_match()` onto `reference_period`.

### Training Validation, Separability & Feature Extraction (`sample_data.py`, `sample_data_quality.py`, `classification.py`)
- **`SyncTrainData.LoadMultitemporalTrainData(training_sources, landcover_df=..., period_order=..., reference_period='baseline', ...)`**:
  - 1 dataset (keyed to `reference_period`) -> `mode='model_transfer'`; $N$ datasets -> `mode='batch'`; partial counts raise `ValueError`. Supports Shapefiles, EE asset paths, `GeoDataFrame`, and `ee.FeatureCollection`.
  - No multitemporal splitting occurs in Module 3 (`SplitTrainData.SplitProcess` remains single-period only).
- **`sample_quality.run_multitemporal_separability(...)`**: Evaluates TD separability on `reference_period` only in `'model_transfer'`, or all periods in `'batch'`.
- **`FeatureExtraction.stratified_split(..., tile_scale=16)`** & **`FeatureExtraction.extract_multitemporal_samples(...)`**:
  - Executes `stratified_split` on `reference_period` only (`extraction_type='single'`) for 1 dataset, or across all periods (`extraction_type='batch'`) for $N$ datasets, returning `{'mode_used', 'extraction_type', 'sampled_splits', 'extracted_periods', 'skipped_periods'}`.

### Predictors, Soft Classification & Accuracy (`multitemporal.py`, `classification.py`, `accuracy.py`)
- **`compute_multitemporal_predictors(...)`** (`multitemporal.py`): Computes static terrain once per AOI, computes composite-based indices when `histogram_matched=True`, filters incompatible indices outside `common_bands` in Model Transfer, and aligns all periods' feature bands (`'common_feature_bands'`).
- **`Generate_LULC.soft_classification(..., mode='ovr'|'multiprobability', return_model=False, class_names=None)`**:
  - `mode='ovr'` remains the backwards-compatible default.
  - `mode='multiprobability'` uses `smileRandomForest(...).setOutputMode('MULTIPROBABILITY')` and returns `prob_<Sanitized_Class_Name>` bands when `class_names` / scheme DataFrame is supplied (or `prob_<id>` when `None`) + `'classification'` + `'confidence'`.
- **`Generate_LULC.classify_with_model(...)`** & **`Generate_LULC.classify_multitemporal(..., include_log_loss=False)`**: Returns `{'mode_used', 'classification_type', 'soft_mode', 'reference_period', 'period_order', 'maps', 'models', 'feature_importance', 'model_evaluation', 'class_ids', 'prob_bands'}`.
- **`Generate_LULC.compute_log_loss(...)`** & **`evaluate_model(..., include_log_loss=False)`**: Optional multi-class log loss (`'log_loss'`) alongside `overall_accuracy` (`0-1` scale unchanged).
- **`thematic_accuracy.run_multitemporal_assessment(...)`** & **`thematic_accuracy.compare_accuracy(raw_results, corrected_results)`**: Enforces `required_periods` and computes OA, Kappa, and per-class F1 deltas.

### Orchestrator & Post-Classification Consistency (`multitemporal.py`, `post_classification.py`)
- **`PeriodConfig`** & **`MultitemporalAnalysis`**: End-to-end stepwise orchestrator (`acquire_imagery`, `load_training_data`, `check_separability`, `compute_predictors`, `extract_features`, `run_classification`, `assess_accuracy`, `run_pipeline`).
- **`ConsistencyAnalyzer`** (`post_classification.py`): `validate_transition_matrix`, `cross_tabulate`, `correct_inconsistencies` (primary HMM/Viterbi with optional 3x3 spatial smoothing; secondary rule-based `reclassify` fallback), and `correct_multitemporal_sequence` ($N \ge 2$ anchored backward pass or joint Viterbi).

### Phase 8 Additions (Main Merge: `predictor_improvements` + `rfe_update`)
- **Collection Date Metadata Stamping (`data_acquisition.py`)**:
  - `get_hls_optical_data` and `get_multitemporal_optical_data` stamp `.set({'query_start_date': ..., 'query_end_date': ...})` on every returned `ee.ImageCollection`.
- **Multitemporal Predictor Availability (`predictor.py`)**:
  - `predictor_catalog.check_multitemporal_availability(periods) -> dict`: evaluates predictor availability across $N \ge 2$ periods and marks a predictor `available=True` only when available in **every** period (populating `unavailable_periods: List[str]`).
- **Multitemporal Predictors (`predictor.py` & `multitemporal.py`)**:
  - `PredictorCalculation.compute_multitemporal_predictors(...)` and `compute_multitemporal_predictors(...)` support:
    - Static terrain predictors (`elevation`, `slope`, `aspect`, `landform`) computed **once** per AOI and attached to every period's stack.
    - Static distance predictors (`dist_roads`, `dist_coast`, `dist_settlement`) computed **once** per AOI and attached to every period's stack.
    - Period-matched SAR predictors (`Sentinel-1`: `S1_VV`, `S1_VH`, `S1_VV_VH`; `ALOS PALSAR`: `PALSAR_HH`, `PALSAR_HV`, `PALSAR_HH_HV`). If a requested SAR sensor is unavailable in any period, its bands are automatically dropped across **all** periods (with a warning in `warnings`) so all period stacks maintain identical `band_names`.
- **Post-Predictor Separability (`sample_data_quality.py`)**:
  - `sample_quality.run_multitemporal_separability(..., method='TD'|'JM'|'SILHOUETTE', bands=None, include_silhouette=False)` accepts raw composites or predictor stacks (`{'predictor_stacks': ...}`) and optionally appends non-parametric `'silhouette'` scores per period when `include_silhouette=True`.
- **Optional Multitemporal RFE (`multitemporal.py`)**:
  - `MultitemporalAnalysis.run_feature_selection(...)` and `run_pipeline(..., rfe_config=...)` run `RFE_CV` (defaulting to unified selection on `reference_period` and subsetting all $N$ period predictor stacks to the winning `selected_bands`, or per-period when `per_period_rfe=True`).
- **Optional Simple Gaussian Spatial Smoothing (`classification.py` & `multitemporal.py`)**:
  - `Generate_LULC.soft_classification`, `classify_with_model`, `classify_multitemporal`, and `MultitemporalAnalysis.run_classification` accept `spatial_smoothing: bool = False`, `smoothing_radius: int = 1`, `smoothing_sigma: float = 1.0` to convolve `prob_*` bands with a normalized `ee.Kernel.gaussian` prior to `argmax`.

### Module 1 Opt-In Temporal Segmentation (`LandTrendr` FTV — `temporal_segmentation.py`)
- **Dedicated Module (`src/luma_ge/temporal_segmentation.py`)**:
  - `LandTrendrCompositor` delegates per-year frame creation directly to `Reflectance_Data` and `final_Image` (zero duplicated acquisition logic) and runs GEE's native `ee.Algorithms.TemporalSegmentation.LandTrendr` in Fitted-To-Vertex (`FTV`) mode.
  - Supports 30 m harmonized sensors (`L4_SR`–`L9_SR` with Roy 2016 harmonization and `HLS` / `HLS_L30` / `HLS_S30`), automatically padding short spans to `min_years = 6` consecutive years while preserving custom `MM-DD` seasonal windows.
  - Uses an inverted driver index (`-NBR` default, `-NDVI`, or `-NDMI`) so all 6 optical bands (`BLUE`, `GREEN`, `RED`, `NIR`, `SWIR1`, `SWIR2`) share identical temporal breakpoints, extracts target years via vertex linear interpolation (`extract_fitted_year`), and unmasks pixels with `< minObservationsNeeded` observations back to the raw median composite.
  - Skips post-FTV CDF `histogram_match` (`histogram_matched=False`), reserving CDF histogram matching for standard median composites.
- **Entry Points & Exports**:
  - `final_Image.get_landtrendr_composites(...)` in `data_acquisition.py`.
  - `MultitemporalAnalysis(..., temporal_segmentation=False, segmentation_method='landtrendr', segmentation_driver_index='NBR', segmentation_params=None, min_segmentation_years=6)` and `acquire_imagery(..., lt_image=None)` in `multitemporal.py` (falls back to standard median compositing with a warning for Sentinel-2 10 m or MSS).
  - Lazily exported as `luma_ge.LandTrendrCompositor`.

### Pseudo-Invariant Feature Normalization (`PIF_Normalization` — `imagery_correction.py`)
- Added `PIF_Normalization` (`compute_pif_mask`, `normalize_image`) in `src/luma_ge/imagery_correction.py` (lazily exported as `luma_ge.PIF_Normalization`): unsupervised `ee.Image.spectralDistance` (`'sid'|'sam'|'sed'`, with `.max(1e-4)` clamp for `'sid'`) + `ee.Reducer.percentile([pif_percentile])` + server-side `ee.Reducer.linearFit()` with physical slope bounds fallback `(0.5, 2.0)`.
- `final_Image.get_multitemporal_composites()` and `MultitemporalAnalysis` accept `radiometric_matching: Optional[str] = None` (`'cdf' | 'pif' | 'none'`), `pif_metric='sid'`, `pif_percentile=10.0`. Existing `histogram_match: bool = True` (`'cdf'`) remains completely intact and is still the default when `radiometric_matching=None`.
