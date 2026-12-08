# Luma Cross-Repo Contracts (`luma-stack` → `luma-be` → `luma-fe`)

## Table of Contents
1. [Repository Topology & Feature Switches](#1-repository-topology--feature-switches)
2. [Module-by-Module Contract Matrix](#2-module-by-module-contract-matrix)
3. [Streaming, Report & Async Export Contracts](#3-streaming-report--async-export-contracts)
4. [Known Coupling Gotchas & Active Drift](#4-known-coupling-gotchas--active-drift)
5. [Multitemporal & Post-Classification Contracts](#5-multitemporal--post-classification-contracts-multitemporal_analysis_support)

---

## 1. Repository Topology & Feature Switches

- **`luma-stack` (`luma_ge`)**: Core Python geospatial/GEE package (`src/luma_ge/`). Installed in `luma-be/requirements.txt` via a **pinned commit SHA**:
  `luma_ge @ git+https://github.com/epistem-io/luma-stack.git@d92d291a0d776bf5c84aab80d3cdc235e19b541e`.
- **`luma-be`**: Flask 3 + gevent + SQLAlchemy + PostGIS REST API (`application/`), ReportLab/Matplotlib PDF report builder (`application/logic/luma/report/`), and standalone Pub/Sub GeoTIFF export worker (`worker_export.py`). Imports `luma_ge` in `application/__init__.py`, `application/logic/geos/aoi.py`, `application/logic/luma/*.py`, and `application/logic/luma/report/service.py`.
- **`luma-fe`**: Next.js 16 + React 19 + OpenLayers 10 app (`src/`). Calls `luma-be` endpoints defined in `src/constants.ts`, predictor client helpers in `src/lib/predictorsApi.ts` (replacing the deleted `src/app/[locale]/components/lulcPredictors.ts`), and types in `src/types/types.d.ts`.
  - **UI Feature Switches (`luma-fe/src/constants.ts`)**:
    - `FEATURE_PREDICTOR_OPTIMIZER = false`: When `false`, Step 4 renders `SelectPredictorBasicAccordion.tsx` (plain dynamic checkbox list from `GET /api/v1/luma/predictor/available` + `RandomForestAccordion.tsx`). When `true`, Step 4 renders `SelectPredictorAccordion.tsx` (auto RFE optimizer, map preview, GeoTIFF download) + `PredictorQualityAccordion.tsx` (before/after separability check).
    - `FEATURE_REPORT_DOWNLOAD = false`: Gates the "Download PDF Report" button (`ReportDownloadDialog.tsx` → `POST /api/v1/luma/report`) in `YourMapDialog.tsx`.
    - **Important**: Even while these frontend flags are `false`, **all corresponding backend routes and `luma_ge` calls in `luma-be` are live and active**. Never break their `luma_ge` contracts assuming they are dead code.

---

## 2. Module-by-Module Contract Matrix

### Module 0: Initialization & Metadata (`luma_ge/__init__.py`, `ee_config.py`)
- **`luma_ge` export**: `auto_initialize() -> bool`
  - Called in `luma-be/application/__init__.py` (exits process on `False` or exception; imported by both Flask app and `worker_export.py`).
  - **Contract invariant**: Must remain importable at package root and return truthy `True` when `GOOGLE_APPLICATION_CREDENTIALS` / service account JSON is configured.
- **Package distribution version (`pyproject.toml` / `setup.py`)**:
  - `luma-be/application/logic/luma/report/service.py` calls `importlib.metadata.version('luma_ge')` to stamp `'luma-ge v<version>'` into generated PDF reports.

### Input Utilities (`luma_ge/input_utils.py`)
- **`shapefile_validator(verbose=True).validate_and_fix_geometry(gdf)`**:
  - Called in `luma-be/application/logic/geos/aoi.py` (`process_zip_and_get_polygon`).
  - **Expects**: Returns cleaned `GeoDataFrame` or `None` on failure. Caller then drops Z coordinates, dissolves, and returns GeoJSON (`AREA_SCOPING_POLYGON_AREA_LIMIT = 2_000_000` ha in `luma-fe`).
- **`EE_converter(verbose=True).convert_roi_gdf(gdf)`**:
  - Called in `luma-be/application/logic/luma/lulc_map.py`, `separability.py`, `thematic.py`, and `predictor_optimizer.py` (`_sample`).
  - **Expects**: Accepts `GeoDataFrame` with `class_id` (and optionally `class_name`, `class_color`) + `geometry` (Point/MultiPoint/Polygon/MultiPolygon in EPSG:4326) and returns `ee.FeatureCollection` preserving all non-geometry columns as feature properties.

### Data Acquisition & Mosaic (`luma_ge/data_acquisition.py`)
- **`Reflectance_Data.get_optical_data(aoi=..., start_date=..., end_date=..., optical_data=..., cloud_cover=..., verbose=False, compute_detailed_stats=False)`**:
  - Called via `luma-be/application/logic/luma/composite.py` (`get_optical_collection`, `build_composite`), consumed by `image_mosaic.py`, `lulc_map.py`, `predictor.py`, `separability.py`, `thematic.py`, and `report/service.py`.
  - **Expects**:
    - Supported `optical_data` keys: `L1_RAW`, `L2_RAW`, `L3_RAW`, `L4_SR`, `L5_SR`, `L7_SR`, `L8_SR`, `L9_SR`, **`S2_SR`** (validated in `luma-be/application/apis/luma/routes.py` and `luma-fe/src/constants.ts` `SATELLITE_OPTIONS_ARRAY`). `S2_SR` is **not** served by `get_optical_data`: `luma-be` routes it to `Reflectance_Data.get_s2_optical_data(aoi, start_date, end_date, cloud_cover, verbose, compute_detailed_stats)` and then `collection.map(reflectance.apply_s2_scale_factors)` (raw DN 0–10000 → 0–1).
    - **`luma-be` chokepoint**: `luma-be/application/logic/luma/composite.py` owns every `luma_ge` acquisition call through `get_optical_collection`, `get_thermal_collection`, `median_composite`, `build_composite(..., return_collection=False, check_images=True)`, `cloud_property`, `is_sentinel2`, and constants `SENTINEL2_SENSORS`, `NO_THERMAL_SENSORS`.
    - Returns `(ee.ImageCollection, dict)`.
    - Images in `collection` must have renamed standardized bands **`RED`, `GREEN`, `BLUE`, `NIR`, `SWIR1`, `SWIR2`** (plus `RE1`–`RE4` on `S2_SR`, hardcoded in `image_mosaic.py` `BAND_COMBINATIONS` and `predictor_rules.py` `SENSOR_BANDS`) and **must preserve scene properties**:
      - **`system:index`**, **`system:time_start`**
      - Cloud cover property: **`CLOUD_COVER_LAND`** (Landsat) or **`CLOUDY_PIXEL_PERCENTAGE`** (`S2_SR`), read by `image_mosaic.py` `_generate_fast` and `report/service.py` `scene_list`
      - Footprint tile/path properties read by `report/service.py::scene_list`: **`WRS_PATH`** and **`WRS_ROW`** (Landsat) or **`MGRS_TILE`** (`S2_SR`)
- **`Reflectance_Data.get_thermal_bands(aoi=..., start_date=..., end_date=..., thermal_data=..., cloud_cover=..., verbose=False, compute_detailed_stats=False)`**:
  - Called (via `composite.get_thermal_collection`) only when `optical_data not in NO_THERMAL_SENSORS` (`L1_RAW`, `L2_RAW`, `L3_RAW`, `S2_SR`) with `thermal_data = optical_data.replace('_SR', '_TOA')`.
  - **Expects**: Returns `(ee.ImageCollection, dict)` with single band **`'THERMAL'`** (visualized with `min: 286, max: 300`, and used by `predictor.py::_composite_indices` for thermal indices such as `EBBI`).
- **`Reflectance_Stats.get_collection_statistics(collection, compute_stats=True, print_report=...)`**:
  - Called in `composite.py` (`_has_images`), `image_mosaic.py` (when `MOSAIC_FAST_PATH=0`), and `lulc_map.py`.
  - **Expects keys**: `'total_images'` (or `'num_images'`), `'Scene_ids'`, `'individual_dates'`, `'cloud_cover': {'values': [...]}`.
  - `image_mosaic.py` passes `cloud_property='CLOUDY_PIXEL_PERCENTAGE'` **only for `S2_SR`** (Landsat uses default `'CLOUD_COVER_LAND'`). Keep this keyword name and default.
- **`final_Image.get_temporal_composite(collection, aoi, reducer='median', verbose=False)`**:
  - Called through `luma-be/application/logic/luma/composite.py::median_composite`, which unwraps `result['image'] if isinstance(result, dict) else result` before `.addBands(thermal_median).toFloat()`. Must preserve `'image'` key.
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
  - `manager = LULC_Scheme_Manager()` → `load_default_scheme('RESTORE+ Project')` → `get_dataframe()` (`'ID'` column required) → `store_classes_of_interest(scheme_name='RESTORE+ Project', classes_of_interest=[int...])` → `manager.classes` passed to `Generate_LULC.classify_from_prebuilt`.

### Predictors, Dynamic Catalog, Preview/Download & RFE Optimizer (`luma_ge/predictor.py`)
- **Dynamic Catalog Architecture (`predictor_catalog`, `sensor_detector`)**:
  - `luma-be` and `luma-fe` **no longer maintain static predictor allowlists** (`lulcPredictors.ts` was deleted). Instead, `GET /api/v1/luma/predictor/available` (`luma-be/application/logic/luma/predictor.py` + `predictor_rules.py`) queries `luma_ge.predictor` directly and serves `PredictorListing` to `luma-fe/src/lib/predictorsApi.ts` (`SelectPredictorBasicAccordion.tsx` and `SelectPredictorAccordion.tsx`).
  - **`predictor_catalog.get_all_catalog() -> dict[str, dict]`**:
    - Each catalog item `(name, meta)` is converted by `predictor_rules.build_entries(catalog)` using these strict rules:
      - `meta['type']`: must be `'spectral'`, `'terrain'`, `'radar'`, or `'distance'` (any other `type` is silently skipped).
      - `meta['category']`: Indonesian display string mapped via `CATEGORY_GROUPS` (`'Vegetasi'` → `'vegetation'`, `'Air & Kelembaban'` → `'waterHumidity'`, `'Tanah dan Lahan Terbangun'` → `'landBuiltUp'`, `'Topografi'` → `'terrain'`, `'Polarisasi Radar'` → `'radar'`, `'Jarak & Aksesibilitas'` → `'distance'`; fallback `TYPE_GROUPS` / `'other'`).
      - `meta['long_name']`, `meta['description']`, `meta['required_bands']` (spyndex band symbols `'B'`, `'G'`, `'R'`, `'RE1'`..`'RE4'`, `'N'`, `'S1'`, `'S2'`, `'T'`, validated against `SENSOR_BANDS` per sensor in `predictor_rules.py`).
      - **API ID & stacked band name conventions**:
        - `'spectral'`: `id = name`, `band = name`. Indices requiring `'T'` (thermal, e.g. `EBBI`) are diverted to `config['composite_indices']`.
        - `'terrain'`: `id = name.upper()`, `band = name.lower()` (`ELEVATION`→`elevation`, `SLOPE`→`slope`, `ASPECT`→`aspect`, `LANDFORM`→`landform`; `predictor_vis.py` remaps `LANDFORM` ALOS values `11..42`).
        - `'radar'`: **hardcoded whitelist** in `predictor_rules.RADAR` — catalog keys `'VV'`, `'VH'`, `'VV-VH Ratio'`, `'HH'`, `'HV'`, `'HV-HH Ratio'` map to API IDs `VV`, `VH`, `VV_VH`, `HH`, `HV`, `HV_HH`, config keys `'sentinel1'` / `'palsar'`, and stacked band names **`S1_VV`, `S1_VH`, `S1_VV_VH`, `PALSAR_HH`, `PALSAR_HV`, `PALSAR_HH_HV`**. Any new radar predictor or band rename requires updating `RADAR` in `predictor_rules.py` and `RADAR_INFO` in `report/context.py`.
        - `'distance'`: `id = name.upper()`, `band = name` (`DIST_ROADS`→`dist_roads`, `DIST_COAST`→`dist_coast`, `DIST_SETTLEMENT`→`dist_settlement`), using `long_name` as UI `label`.
    - **Legacy checkpoint compatibility**: `LEGACY_SPECTRAL = {'OSAVI', 'ARVI', 'GBNDVI', 'AWEInsh'}` is accepted on `POST /api/v1/luma/predictor` even when omitted from `predictor_catalog`, so `SpectralCalculator` (spyndex) must remain capable of computing them.
    - **Conflicts**: `CONFLICTING_PREDICTORS = [('EVI', 'SAVI')]` rejects selecting both on `POST /predictor` (`ERR_VALIDATION`), while optimizer runs pass `allow_conflicts=True` and drop the lower-ranked one into `conflict_dropped`.
  - **`predictor_catalog.check_availability(sensor=..., start_date=..., end_date=...) -> dict[str, dict]`**:
    - Expects `{name: {'available': bool, 'reason': str, 'sensor_compatibility': 'ALL' | <family>}}`.
  - **`sensor_detector.normalize_sensor_name(sensor_code) -> str`**:
    - Called in `predictor.py::_session_context` to distinguish `'sensor'` vs `'date'` unavailability reasons.
- **`PredictorCalculation.compute_predictors(composite=..., aoi=..., predictor_config=..., collection=..., sensor=...)`** & **`SpectralCalculator.calculate_indices(...)`**:
  - Called in `luma-be/application/logic/luma/predictor.py::compute_stack` (used by `lulc_map.py`, `thematic.py`, `separability.py`, `predictor_optimizer.py`, `/predictor/preview`, and `/predictor/download-url`).
  - **Input `predictor_config` shape** (built by `predictor_rules.build_engine_config` + `predictor.engine_config`):
    ```python
    {
      "selected": list[str],             # backend tracking of user-selected API IDs
      "individual_predictors": {
        "spectral_indices": list[str],   # non-thermal spectral indices
        "elevation": bool,
        "slope": bool,
        "aspect": bool,
        "landform": bool,
        "dist_roads": bool,
        "dist_coast": bool,
        "dist_settlement": bool,
      },
      "terrain": bool,
      "spectral_indices": list[str],
      "index_coefficients": {},
      "sentinel1": list[str],            # e.g. ['S1_VV', 'S1_VH', 'S1_VV_VH']
      "palsar": list[str],               # e.g. ['PALSAR_HH', 'PALSAR_HV', 'PALSAR_HH_HV']
      "composite_indices": list[str],    # backend-only: thermal indices (e.g. ['EBBI'])
      "sensor": str,                     # e.g. 'L8_SR', 'S2_SR'
      "start_date": "YYYY-MM-DD",
      "end_date": "YYYY-MM-DD",
    }
    ```
  - **CRITICAL Return Contract (`result['predictors']`, NOT `result['stacked_predictors']`)**:
    - `luma-be` (`predictor.py::compute_stack`) **does not read `result['stacked_predictors']`**. Instead, it checks `result.get('success')` and iterates over **`result['predictors']`** (`dict[str, ee.Image]`, starting with `'original_bands'` for `composite`, plus `'terrain'`, `'spectral'`, `'sentinel1'`/`'palsar'`/`'sar'`, `'distance'`), explicitly checking `if key == 'spectral' and len(spectral_indices) == 1: part = part.rename(spectral_indices)` to work around spyndex leaving a single index named after its first input band (`'NIR'`).
    - For thermal indices in `config['composite_indices']`, `luma-be` calls **`service.spectral_calc.calculate_indices(image=composite, index_list=[name], sensor=config.get('sensor'))`** directly and appends `.rename([name])`, because `collection` lacks the `THERMAL` band that `composite.py` added onto `composite`.
    - `stack_selection` then verifies output band names via `stack.bandNames().getInfo()`; any requested predictor whose expected `band` is absent is reported in `skipped: [{'id', 'label', 'reason'}]`.
  - **Export & Report consumers of `predictor_config`**:
    - `worker_export.py` calls `predictor_logic.selected_labels(luma)` (reads `predictor_config['selected']` with fallback to legacy `individual_predictors`).
    - `application/logic/luma/report/context.py` reads `predictor_config` (`spectral_indices`, `composite_indices`, `individual_predictors`, `sentinel1`, `palsar`) and maps display metadata via `PREDICTOR_INFO`, `TERRAIN_INFO`, `RADAR_INFO`, and `DISTANCE_INFO`.
- **`RFE_CV` (`luma_ge.predictor.RFE_CV`) — Predictor Optimizer**:
  - Called in `luma-be/application/logic/luma/predictor_optimizer.py` (`GET /api/v1/luma/predictor/optimize` → `streamPredictorOptimizer` in `luma-fe/src/lib/predictorsApi.ts`).
  - `luma-be` samples the candidate stack via `ee.data.computeFeatures` pagination (`PAGE_SIZE=4000`, capped `5000 // n_classes` per class) into a `pandas.DataFrame` and runs:
    ```python
    selector = RFE_CV(
        training_data=frame,
        class_property='class_id',
        features=features,
        progress_callback=on_fit,  # signature: (completed: int, total: int, phase: str) -> None
        verbose=False,
    )
    selector.fit()
    ```
  - **Expects**:
    - Accepts `pd.DataFrame` directly without triggering GEE extraction.
    - Invokes `progress_callback(completed, total, phase)` during fitting (`luma-be` uses this callback both to stream NDJSON progress/abort on client disconnect and to `time.sleep(0.001)` so gevent yields between fits).
    - Exposes `selector.get_ranking() -> dict[str, int]` (`1 = selected`), `selector.get_support() -> dict[str, bool]`, and `selector.feature_importances_ -> dict[str, float]`.
    - Raises `ValueError` on invalid sample counts (caught and streamed as an `'error'` NDJSON event).

### Sample Quality / Separability (`luma_ge/sample_data_quality.py`)
- **`sample_quality(training_data=roi_ee, image=image, class_property='class_id', region=aoi, class_name_property='class_name')`**:
  - Called in `luma-be/application/logic/luma/separability.py` (`analyze`, `analyze_detailed`, `analyze_with_predictors`) → `GET /api/v1/luma/training-data/separability` (and `report/service.py`) → `luma-fe` (`SampleQualityCard.tsx`, `DataTrainingComponent.tsx`, `PredictorQualityAccordion.tsx`, `predictorsApi.ts`).
  - **Instance attribute contract**: `analyzer.band_names` (`list[str]`) is read directly in `separability.analyze_with_predictors` to separate `composite_bands` from `predictor_bands`.
- **`extract_spectral_values(scale=scale, max_pixels_per_class=max_pixels_per_class)`**:
  - **Expects**: `pandas.DataFrame` containing `'class_id'` column (empty DataFrame if no pixels extracted).
  - **Bounds enforced by `luma-be` & `luma-fe`**: `scale` in `10..1000` (default session spatial resolution), `max_pixels_per_class` in `1000..10000` (default `5000`).
- **`get_separability_df(pixel_extract, method='TD', bands=...)`**:
  - Called both without `bands` (Step 3 `analyze` / `analyze_detailed`) and **with `bands=bands`** (Step 4 `analyze_with_predictors` for `'composite'` vs `'with_predictors'`).
  - Consumed by `luma-be/application/logic/luma/separability_summary.py` (`build_summary`), which expects columns:
    - `'Class1_ID'`, `'Class1_Name'`, `'Class2_ID'`, `'Class2_Name'`, `'TD_Distance'`, `'Separability_Level'`
  - **Assumption**: `Class1_ID` / `Class2_ID` are stringified ints (`int(c)` must succeed in `separability_summary.py`).
  - `luma-fe` (`SampleQualityResult` in `types.d.ts`) consumes: `mean_td`, `overall` (`"good" | "med" | "poor"`), `pair_counts`, `classes_good`, `classes_total`, `classes_analyzed`, `classes_dropped`, `low_sample_classes`, `problem_pairs`.
- **`compare_predictor_sets(pixel_extract, band_sets)`**:
  - Called in `separability.py::analyze_with_predictors` when `?predictors=` is supplied on `GET /api/v1/luma/training-data/separability` (`band_sets = {'composite': [...], 'with_predictors': [...]}`).
  - Consumed by `separability_summary.build_comparison`, which expects a `pandas.DataFrame` with exact columns:
    - `'Predictor_Set'`, `'Overall_Silhouette'`, `'Mean_Pairwise_Silhouette'`, `'Min_Pairwise_Silhouette'`, `'Worst_Class_Pair'`, `'Negative_Sample_Ratio'`
  - Forwarded to `luma-fe` as `PredictorSeparabilityResult` (`{sample_quality, comparison: {sets, silhouette_change, predictors, skipped}}`).

### Classification, Feature Importance & Model Evaluation (`luma_ge/classification.py`)
- **`FeatureExtraction().stratified_split(roi=roi_ee, image=image, class_prop='class_id', pixel_size=..., train_ratio=...)`**:
  - Called in `lulc_map.py` and `thematic.py` with `train_ratio = luma.split_ratio or 0.7` (`split_ratio` configurable in `0.1..0.9` via `POST /api/v1/luma/predictor`). Returns `(train_data_split, testing_data_split)` (`ee.FeatureCollection` pair).
- **`Generate_LULC().hard_classification(training_data=..., class_property='class_id', image=image, ntrees=..., v_split=None, min_leaf=..., return_model=True|False)`**:
  - Called in `lulc_map.py` (`return_model=True`) and `thematic.py` (`return_model=False`).
  - **Expects**: Classified `ee.Image` has band named **`'classification'`** (selected explicitly in `lulc_map.py` composition calculation, `thematic.py` per-point sampling, and serialized for `worker_export.py` + `report/figures.py`).
- **`Generate_LULC().classify_from_prebuilt(scheme_name='RESTORE+ Project', aoi=aoi, year=..., scheme_classes=manager.classes)`**:
  - Called in `lulc_map.py` visualization step as fallback / comparison layer.
  - **Expects keys**: `'final_map'` (`ee.Image`), `'vis_params'` (`dict`), `'scheme'` (`str`), `'year_used'` (`int`).
- **`Generate_LULC().reclassify_map_by_classes(classification_map=..., classification_df=scheme_df, selected_classes=selection)`**:
  - Called in `lulc_map.py`. Returns `(reclassified_map, _info)`. `lulc_map.py` masks out `999` and sets `prebuilt_vis['bands'] = ['remapped']`.
- **`Generate_LULC().get_feature_importance(trained_model, training_data=train_data_split, class_property='class_id')`**:
  - Called in `lulc_map.py`. `importance_df.to_dict('records')` is sent to `luma-fe` (`{ Band: string; Importance: number }[]` in `types.d.ts`) and saved into `luma_report_data.generation`.
- **`Generate_LULC().evaluate_model(trained_model=trained_model, test_data=testing_data_split, class_property='class_id')`**:
  - Called in `lulc_map.py`.
  - **Expects keys**: `'overall_accuracy'` (**0–1 float**, multiplied by `100` in `lulc_map.py`), `'kappa'`, `'f1_scores'`, `'recall'`, `'precision'`, `'gmean_per_class'`, `'overall_gmean'`, `'confusion_matrix'`, `'actual_class_ids'`, `'predicted_class_ids'`.
  - **Indexing assumption in `lulc_map.py`**: `recalls`, `precisions`, `f1_scores`, `gmean_per_class` are indexed by `class_id` (`0..max_id`) when building `per_class`.

### Thematic Accuracy Assessment (`luma_ge/accuracy.py`)
- **`thematic_accuracy().run_accuracy_assessment(lcmap=lcmap, validation_data=validation_ee, class_property='class_id', scale=...)`**:
  - Called in `luma-be/application/logic/luma/thematic.py` (`assess`) → `POST /api/v1/luma/thematic-accuracy` (also persisted in `luma_report_data.thematic`) → `luma-fe` `YourMapComponent.tsx` & `ThematicAccuracyDetailDialog.tsx`.
  - **Expects**:
    - `lcmap` has `'classification'` band.
    - Returns `(success: bool, results: dict)`. On failure, `results['error']`.
    - On success, `results` has keys: `'producer_accuracy'`, `'user_accuracy'`, `'f1_scores'` (all indexed by `class_id`), `'overall_accuracy'` (**0–1 float**, forwarded raw to `luma-fe`, which multiplies by `100`), `'overall_accuracy_ci'` (2-tuple), `'confidence_level'`, `'kappa'`, `'confusion_matrix'`, `'n_total'`, `'n_correct'`, `'scale'`.

---

## 3. Streaming, Report & Async Export Contracts

- **`GET /api/v1/luma/lulc-map`** (`application/x-ndjson`) in `luma-be/application/logic/luma/lulc_map.py` streams lines `{process, data, w, a, next}` consumed by `luma-fe/src/app/[locale]/components/YourMapComponent.tsx`:
  - `'visualization'` → `data.layers` (`layers[0].url` rendered as OpenLayers XYZ `TileLayer` `zIndex: 15`)
  - `'calculate lulc composition'` → `data.lulc_composition[]` (`class_id`, `class_name`, `class_color`, `area_m2`, `proportion`)
  - `'feature importance'` → `data.feature_importance[]` (`Band`, `Importance`)
  - `'evaluate model quality'` → `data.model_quality` (`overall_accuracy` in 0–100, `kappa`, `average_f1_score`, `gmean_score`, `per_class`, `confusion_matrix`, `actual_class_ids`, `predicted_class_ids`); also snapshots the run into `luma_report_data.generation` (`report/store.py`).
  - `'process export'` + `'end'` → queues an async Pub/Sub job (`luma_export_job` with `ee.serializer.encode(export_image.toInt())`), decoded later in `worker_export.py` and `report/figures.py` via `ee.deserializer.decode`.
- **`GET /api/v1/luma/predictor/optimize`** (`application/x-ndjson`) in `luma-be/application/logic/luma/predictor_optimizer.py` streams `{process, data, w, a, next}` lines (`'preparation'`, `'compute predictors'`, `'sample training data'`, `'select predictors'` per model fit, `'heartbeat'`, `'error'`, `'end'` with `data.recommendation`) consumed by `streamPredictorOptimizer` in `luma-fe/src/lib/predictorsApi.ts`, saving the result to `luma_general.predictor_recommendation`.
- **`GET /api/v1/luma/predictor/preview` & `GET /api/v1/luma/predictor/download-url`** in `luma-be/application/logic/luma/predictor.py` + `predictor_vis.py`:
  - `/predictor/preview` computes 2nd/98th percentile stretches (or fixed ranges for `ASPECT` and 15-class remap for `LANDFORM`) and returns `{layers: PredictorPreviewLayer[], skipped: PredictorSkipped[]}` consumed by `usePredictorPreview.ts` and `PredictorPreviewLegend.tsx`.
  - `/predictor/download-url` casts selected predictor bands `.toFloat()` (renamed to API predictor IDs) and returns `{download_url, bands, skipped}` (COG GeoTIFF, `""` if > 50 MB).
- **`POST /api/v1/luma/report`** in `luma-be/application/logic/luma/report/` (`service.py`, `builder.py`, `context.py`, `figures.py`, `pdf.py`):
  - Combines `luma_report_data` (`generation` + optional `thematic`), `luma_export_job.ee_image_serialized`, live `scene_list` (`WRS_PATH`/`WRS_ROW` or `MGRS_TILE`), and live `separability.analyze_detailed` into a ReportLab PDF, returning `{filename, mimetype: 'application/pdf', content: '<base64>'}` JSON consumed by `ReportDownloadDialog.tsx`.

---

## 4. Known Coupling Gotchas & Active Drift

1. **Pinned `luma_ge` SHA & `engine_compat.py` import shim (`luma-be`)**:
   - `luma-be/requirements.txt` pins `luma_ge` to commit `d92d291a0d776bf5c84aab80d3cdc235e19b541e`, where `luma_ge/predictor.py` used `Tuple` and `Callable` in annotations without importing them from `typing` (raising `NameError` on Python < 3.14).
   - `luma-be/application/logic/luma/engine_compat.py` preloads `luma_ge.predictor` with `Tuple` and `Callable` injected and must be imported before `luma_ge.predictor`. `luma-stack` (`multitemporal_analysis_support`) restores those `typing` imports; keep all annotation symbols imported in `luma_ge` modules, and remember that `luma-stack` changes only reach `luma-be` after bumping the SHA in `luma-be/requirements.txt`.
2. **`PredictorCalculation.compute_predictors()` `result['predictors']` assembly (`luma-be` ignores `stacked_predictors`)**:
   - `luma-be/application/logic/luma/predictor.py::compute_stack` stacks `result['predictors'].values()` itself (expecting `'original_bands'` first, `'spectral'` keyed under `'spectral'` so single-index spyndex outputs can be renamed from `'NIR'`, and `result['success'] == True`), then appends thermal `composite_indices` (`EBBI`) via `service.spectral_calc.calculate_indices(image=composite, ...)`. Renaming `'spectral'`, omitting `'original_bands'` from `result['predictors']`, or breaking `service.spectral_calc.calculate_indices` will silently drop bands or fail Step 4/5.
3. **`final_Image.get_temporal_composite()` return type**:
   - `luma-stack` returns `{'image': ee.Image, 'metadata': dict, 'coverage': ...}` by default; `luma-be` unwraps `result['image']` in `composite.py::median_composite`. Never remove or rename `'image'`.
4. **Accuracy percentage scale split**:
   - `lulc-map` (`evaluate_model`) multiplies `overall_accuracy` by `100` in `luma-be` before sending to `luma-fe` (and saving to `luma_report_data.generation`).
   - `thematic-accuracy` (`thematic_accuracy.run_accuracy_assessment`) sends `overall_accuracy` as `0..1` and `luma-fe` (`YourMapComponent.tsx`) + `report/context.py` format it accordingly. Never change `overall_accuracy` units in `luma_ge`.
5. **Class ID indexing in confusion/accuracy arrays**:
   - Both `lulc_map.py` and `thematic.py` index `producer_accuracy`/`user_accuracy`/`recall`/`precision`/`f1_scores` directly by `class_id` (`0..max_id`), assuming Earth Engine `errorMatrix` returns dense 0-based class-ID-indexed arrays.
6. **Hardcoded band and scene-property names (Landsat and Sentinel-2)**:
   - Optical collections must provide `BLUE`, `GREEN`, `RED`, `NIR`, `SWIR1`, `SWIR2` (plus `RE1`–`RE4` for `S2_SR`, and `THERMAL` from `get_thermal_bands` for Landsat 4–9) and preserve `system:index`, `system:time_start`, `CLOUD_COVER_LAND` / `CLOUDY_PIXEL_PERCENTAGE`, `WRS_PATH` / `WRS_ROW` (Landsat), and `MGRS_TILE` (`S2_SR`).
7. **Spatial resolution and sensor coupling**:
   - `luma-be` `routes.py` accepts `spatial_resolution` in `(10, 30, 100)` and rejects `10` unless `landsat_version == 'S2_SR'`. Adding a sensor or resolution requires coordinated updates across `routes.py`, `composite.py` (`SENTINEL2_SENSORS`/`NO_THERMAL_SENSORS`/`cloud_property`), `predictor_rules.py` (`SENSOR_BANDS`), `report/context.py` (`SENSOR_NAMES`), and `luma-fe/src/constants.ts` (`SATELLITE_OPTIONS_ARRAY`).
8. **Training & validation shapefile rules (`luma-fe` → `luma-be`)**:
   - For the uploaded-classes flow, `DataTrainingComponent.tsx` first POSTs edited `classes` (`id`, `class`, `color`) to `LUC_UPDATE_URL`, then uploads the training ZIP. Both `training_data.process_file` and `thematic.parse_validation_file` enforce `.prj` presence (`gdf.crs is not None`), non-empty geometries, no empty cells in the matched class column, and per-row class name / numeric ID / string ID resolution.

---

## 5. Multitemporal & Post-Classification Contracts (`multitemporal_analysis_support`)

All single-period contracts in Sections 1–4 remain 100% backwards-compatible. The additions below expand `luma_ge` for $N \ge 2$ period Batch / Model Transfer workflows without breaking single-period `predictor.py` callers.

### Package Root Exports (`luma_ge/__init__.py`)
- Lazily exported via `__getattr__` (preserving `is_ee_initialized() == False` on import):
  `BRDF_Correction`, `Topographic_Correction`, `PIF_Normalization`, `LandTrendrCompositor`, `PeriodConfig`, `MultitemporalAnalysis`, `compute_multitemporal_predictors`, `ConsistencyAnalyzer`, `compute_log_loss_from_arrays`.

### Imagery Correction & Multitemporal Acquisition (`imagery_correction.py`, `data_acquisition.py`)
- **`Topographic_Correction(dem=None, sun_zenith_threshold=75.0)`** & **`BRDF_Correction(bands=DEFAULT_OPTICAL_BANDS)`**: `correct_image(img)` and `correct_collection(col)` (preserves scene properties via `copyProperties`, dynamic `system:time_start` sun geometry).
- **`Reflectance_Data.get_hls_optical_data(...)`**: Supports `'HLS'`, `'HLS_L30'`, `'HLS_S30'` (>= `2013-04-01`), unified `Fmask` cloud/shadow masking, `0.0001` scaling, standardized `BLUE..SWIR2` bands.
- **`Reflectance_Data.apply_brdf_harmonization(collection, optical_data)`**: Roy et al. (2016) TM/ETM+ → OLI coefficients on `L4_SR`/`L5_SR`/`L7_SR`.
- **`Reflectance_Data.get_multitemporal_optical_data(aoi, periods, ...)`**: Chronologically sorts $N \ge 2$ periods and returns `{'periods': {label: {...}}, 'period_order': [...]}`.
- **`final_Image.get_temporal_composite(..., return_image_only=False)`**: Default `False` preserves `dict` contract; `True` returns `ee.Image` directly.
- **`final_Image.get_multitemporal_composites(collections_by_period, aoi, reference_period='baseline', drop_aerosol=True, harmonize_sensors=True, histogram_match=True, ...)`**:
  - Always drops `'AEROSOL'` from `L8_SR`/`L9_SR` composites, scales raw `S2_SR` (`0-10000` → `[0, 1]`), aliases MSS `NIR2 -> NIR`, computes ordered `common_bands`, and performs server-side piecewise-linear CDF `histogram_match()` onto `reference_period`.

### Training Validation, Separability & Feature Extraction (`sample_data.py`, `sample_data_quality.py`, `classification.py`)
- **`SyncTrainData.LoadMultitemporalTrainData(training_sources, landcover_df=..., period_order=..., reference_period='baseline', ...)`**:
  - 1 dataset (keyed to `reference_period`) → `mode='model_transfer'`; $N$ datasets → `mode='batch'`; partial counts raise `ValueError`. Supports Shapefiles, EE asset paths, `GeoDataFrame`, and `ee.FeatureCollection`.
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
