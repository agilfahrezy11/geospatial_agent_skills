# EECU & API Call Optimization in GEE Python

Practical reference for minimizing Earth Engine Compute Units (EECUs), eliminating redundant `.getInfo()` round-trips, resolving memory/timeout/element-count limits, paginating `ee.data` high-volume endpoints, and scaling batch exports.

## Table of Contents
1. [Understanding EECUs & Profiling Bottlenecks](#1-understanding-eecus--profiling-bottlenecks)
2. [Collapsing Network Round-Trips (`.getInfo()` Consolidation)](#2-collapsing-network-round-trips-getinfo-consolidation)
3. [Scale-on-Demand, Pyramids, and Memory Tuning (`tileScale`)](#3-scale-on-demand-pyramids-and-memory-tuning-tilescale)
4. [EECU-Optimal Geospatial & ML Algorithms](#4-eecu-optimal-geospatial--ml-algorithms)
5. [High-Volume Data Extraction (`computeFeatures`, `computePixels`)](#5-high-volume-data-extraction-computefeatures-computepixels)
6. [Extract Once, Iterate Locally (Hybrid GEE + `scikit-learn`)](#6-extract-once-iterate-locally-hybrid-gee--scikit-learn)
7. [Batch Exports & Resilient Retry Patterns](#7-batch-exports--resilient-retry-patterns)

---

## 1. Understanding EECUs & Profiling Bottlenecks

Earth Engine meters server work in **EECU-seconds / EECU-hours** (instantaneous distributed compute power × time). Because GEE parallelizes across hundreds of workers, a single poorly scoped `.getInfo()` or `Export` that finishes in 30 wall-clock seconds can burn several EECU-hours if it forces full-resolution reprojection or uncached collection scans.

### Profile EECU Usage Directly in Python
Use `ee.data.profiling` to capture server profile IDs and `ee.data.workloadTagContext` to attribute EECU consumption by pipeline stage in Google Cloud Monitoring:

```python
import ee

profile_ids = []
with ee.data.workloadTagContext("lulc-composite-stats"):
    with ee.data.profiling(profile_ids.append):
        stats = composite.reduceRegion(
            reducer=ee.Reducer.mean(),
            geometry=aoi,
            scale=30,
            maxPixels=1e9,
        ).getInfo()

print("Captured profile IDs:", profile_ids)
```

*(Note: `ee.data.getInfo()` is **not** a quota-inspection function—it takes an `asset_id` string. To check legacy asset storage quota, call `ee.data.getAssetRootQuota(root_id)`; monitor EECU consumption via Cloud Monitoring or `ee.data.profiling`.)*

---

## 2. Collapsing Network Round-Trips (`.getInfo()` Consolidation)

### Bundle Independent Server Expressions into One `ee.Dictionary`
Never call `.getInfo()` sequentially on multiple properties, collection aggregates, or area reductions when they can share a single RPC:

```python
# ❌ 5 blocking RPCs
total = col.size().getInfo()
clouds = col.aggregate_array("CLOUD_COVER_LAND").getInfo()
times = col.aggregate_array("system:time_start").getInfo()
paths = col.aggregate_array("WRS_PATH").getInfo()
rows = col.aggregate_array("WRS_ROW").getInfo()

# ✅ 1 blocking RPC
props = ["CLOUD_COVER_LAND", "system:time_start", "WRS_PATH", "WRS_ROW"]
summary = ee.Dictionary({
    "total": col.size(),
    **{p: col.aggregate_array(p) for p in props},
}).getInfo()
```

Same pattern for dual raster reductions (e.g., valid pixel coverage vs total AOI area):
```python
pixel_area = ee.Image.pixelArea()
total_area = pixel_area.reduceRegion(ee.Reducer.sum(), aoi, scale=30, maxPixels=1e9, bestEffort=True, tileScale=4)
valid_area = composite.select(0).mask().multiply(pixel_area).rename("valid").reduceRegion(
    ee.Reducer.sum(), aoi, scale=30, maxPixels=1e9, bestEffort=True, tileScale=4
)
# Fetch both sums in 1 network round-trip
areas = ee.Dictionary({
    "total_m2": total_area.get("area"),
    "valid_m2": valid_area.get("valid"),
}).getInfo()
```

### Combine Reducers with `sharedInputs=True`
Computing mean, standard deviation, min, and max in separate `reduceRegion()` calls scans every pixel multiple times. Chain `.combine(..., sharedInputs=True)` to scan tiles **once**:

```python
combined_reducer = (
    ee.Reducer.mean()
    .combine(ee.Reducer.stdDev(), sharedInputs=True)
    .combine(ee.Reducer.minMax(), sharedInputs=True)
)
stats = image.select(bands).reduceRegion(
    reducer=combined_reducer,
    geometry=aoi,
    scale=30,
    maxPixels=1e9,
    bestEffort=True,
    tileScale=4,
)
# Band outputs are named "<band>_mean", "<band>_stdDev", "<band>_min", "<band>_max"
```

### Keep Regional Statistics on the Server via `.toImage()`
When normalizing an image by its regional mean and standard deviation (e.g., histogram stretch, pan-sharpening, z-score standardization), do **not** `.getInfo()` the stats just to wrap them back into `ee.Image.constant()`:

```python
stats_img = (
    image.select(bands)
    .reduceRegion(
        reducer=ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True),
        geometry=aoi,
        crs="EPSG:32748",
        scale=20,
        bestEffort=True,
        tileScale=4,
    )
    .toImage()
)
mean_img = stats_img.select(".*_mean").regexpRename("(.*)_mean", "$1")
std_img = stats_img.select(".*_stdDev").regexpRename("(.*)_stdDev", "$1").max(1e-6)
z_score = image.select(bands).subtract(mean_img).divide(std_img)
```

---

## 3. Scale-on-Demand, Pyramids, and Memory Tuning (`tileScale`)

### Filter First, Select Only Needed Bands, Cap Depth
Apply spatial, temporal, and metadata filters **before** `.map()` or reductions, and `.select()` only the bands actually consumed downstream:

```python
s2 = (
    ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
    .filterBounds(aoi)
    .filterDate("2023-01-01", "2023-12-31")
    .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", 30))
    .limit(250)  # Prevent unbounded stack depth over multi-year ranges
    .linkCollection(
        ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"),
        ["cs_cdf"],
    )
    .map(lambda img: img.updateMask(img.select("cs_cdf").gte(0.65)).select(["B2", "B3", "B4", "B8"]))
)
```

### Never Call `.reproject()` on Intermediate Rasters
GEE stores image pyramids from native resolution up to coarse global overviews. When you pass `scale=100` to `reduceRegion()`, GEE reads pre-aggregated pyramid tiles rather than native 10m pixels (100× fewer pixels!). Calling `.reproject(crs, scale=10)` on an intermediate layer overrides pull-based scaling and forces 10m evaluation everywhere.

- **Default rule:** Pass `crs` and `scale` directly to `reduceRegion()`, `reduceRegions()`, `sampleRegions()`, or `ee.batch.Export`.
- **Valid exception:** Only call `.reproject()` immediately before `.resample("bilinear")` or pixel-unit convolutions/distance transforms where a deterministic grid is mathematically required.

### Avoid Premature `.clip()`
Calling `.clip(complex_aoi)` inside `.map()` rasterizes the polygon geometry against every single scene in the collection. Instead:
- Pass `geometry=aoi` / `region=aoi` to reducers and exports.
- Call `.clip(aoi)` **once** on the final composite/classified map for visualization.
- If clipping to a large `FeatureCollection` of many polygons, use `image.clipToCollection(fc)` rather than `image.clip(fc.geometry())` (unifying thousands of polygons via `fc.geometry()` is expensive).

### Resolving `"User memory limit exceeded"` with `tileScale`
GEE streams tiles (typically 256×256 pixels) through worker memory. Wide predictor stacks (20–40 bands) or `sampleRegions()` / `reduceRegion()` over large AOIs can exceed per-worker memory at `tileScale=1`.

| `tileScale` | Sub-tile Split | Effect |
|---|---|---|
| `1` (default) | 1× (full tile) | Fastest when memory fits; prone to OOM on 20+ band stacks |
| `4` | 4×4 (16 sub-tiles) | Recommended default for multi-band `reduceRegion` / `sampleRegions` |
| `8`–`16` | 8×8 to 16×16 (64–256 sub-tiles) | Cuts per-task memory up to 256×; use for large AOIs or dense polygon sampling |

Also pass `geometries=False` to `sampleRegions()` whenever point coordinates are not needed downstream—dropping geometries cuts feature memory and payload size dramatically.

---

## 4. EECU-Optimal Geospatial & ML Algorithms

Real-world replacements proven in `luma-stack` to cut EECU by 5–50×:

| Expensive / Timeout-Prone Approach | EECU-Optimal GEE Replacement | Savings |
|---|---|---|
| `fc.distance(searchRadius=1e6)` or `cost.cumulativeCost(source, maxDistance)` | Rasterize `fc` with `.reduceToImage(["const"], ee.Reducer.first()).unmask(0)`, then `.fastDistanceTransform(1024, "pixels", "squared_euclidean").sqrt().multiply(ee.Image.pixelArea().sqrt())` | **10–50× lower EECU**, linear time, no neighborhood timeout |
| Training $K$ binary `smileRandomForest` models in One-vs-Rest (`PROBABILITY`) | Train **1** `ee.Classifier.smileRandomForest(...).setOutputMode("MULTIPROBABILITY")`, classify once, and unpack bands with `.arrayFlatten([prob_band_names])` | **$K\times$ lower training & classification EECU** |
| $K^2$ masked `reduceRegion` calls for LULC transition matrices | Encode transitions as `past.toInt().multiply(1000).add(future.toInt())` and run **1** `reduceRegion(ee.Reducer.frequencyHistogram(), ...)` | **$K^2\times$ fewer passes** |
| Recomputing DEM slope/aspect and road/coast distance for every time period | Compute static terrain & distance covariates **once** per AOI and `.addBands()` onto each period's optical stack | **$T\times$ savings** across $T$ periods |
| Regression over full 10m/30m scene (e.g., SCSc topographic $c$-factor) | Run `ee.Reducer.linearRegression(numX=2, numY=len(bands))` at coarser scale (`max(scale * 10, 300)`) with `bestEffort=True, tileScale=4` | **100× fewer pixels** for global scene slope-illumination fit |

---

## 5. High-Volume Data Extraction (`computeFeatures`, `computePixels`)

Calling `.getInfo()` on an `ee.FeatureCollection` with **>5,000 elements** raises `EEException: Collection query aborted after accumulating over 5000 elements` (or hits the ~32 MB interactive response cap).

### Option A: Direct DataFrame / Paginated Extraction via `ee.data.computeFeatures`
Always strip unneeded geometries and properties first (`retainGeometry=False`):

```python
import ee
import pandas as pd

cols = feature_bands + ["class_id"]
compact_fc = sampled_fc.select(propertySelectors=cols, retainGeometry=False)

# Option A1: Built-in multi-page fetch directly to pandas.DataFrame (earthengine-api >= 1.x)
df = ee.data.computeFeatures({
    "expression": compact_fc,
    "fileFormat": "PANDAS_DATAFRAME",
})

# Option A2: Manual pagination with explicit cap (e.g., max 10,000 rows)
rows, page_token = [], None
while len(rows) < 10_000:
    req = {"expression": compact_fc, "pageSize": 4000}
    if page_token:
        req["pageToken"] = page_token
    resp = ee.data.computeFeatures(req) or {}
    rows.extend(f.get("properties", {}) for f in resp.get("features", []))
    page_token = resp.get("nextPageToken")
    if not page_token:
        break
df_capped = pd.DataFrame(rows[:10_000])
```

### Option B: Small Raster Tiles to NumPy via `ee.data.computePixels`
For small chips/patches (<32 MB), fetch structured NumPy arrays directly instead of writing temporary files:
```python
arr = ee.data.computePixels({
    "expression": composite.select(["RED", "GREEN", "BLUE"]),
    "fileFormat": "NUMPY_NDARRAY",
})
```

---

## 6. Extract Once, Iterate Locally (Hybrid GEE + `scikit-learn`)

GEE excels at massively parallel pixel extraction and wall-to-wall raster classification, **not** iterative Python loops (such as 5-fold × 25-step Recursive Feature Elimination, hyperparameter grid searches, t-SNE, PCA, or Silhouette matrices).

**Anti-pattern:** Training 75 `smileRandomForest` models in a Python `while` loop calling `classifier.explain().getInfo()` on each round—burns EECUs and stalls on 75 sequential RPCs.

**Production hybrid pattern:**
1. Cap per-class sample counts server-side (`randomColumn("r", 42).sort("r").limit(per_class_cap)`), run `image.sampleRegions(..., geometries=False, tileScale=8)`, and pull the table **once** to `pandas`.
2. Run `sklearn.feature_selection.RFECV`, `PCA`, `TSNE`, or `silhouette_samples` locally in milliseconds at **0 EECU**.
3. Pass the winning `selected_features` list back to GEE (`image.select(selected_features)`) to train **one** `ee.Classifier.smileRandomForest` for wall-to-wall `image.classify(model)`.
   *(Remember: `sklearn` tree weights/probabilities differ slightly from Smile RF, and `sklearn` estimators cannot be passed directly to `ee.Image.classify()`.)*

---

## 7. Batch Exports & Resilient Retry Patterns

### Queue Exports in Parallel (Fire-and-Forget)
Never block inside a loop waiting for each `Export` task to finish before starting the next—GEE's batch scheduler runs multiple queued tasks concurrently:

```python
tasks = []
for period_label, lulc_img in maps_by_period.items():
    task = ee.batch.Export.image.toDrive(
        image=lulc_img.toByte(),
        description=f"lulc_{period_label}",
        folder="gee_exports",
        fileNamePrefix=f"lulc_{period_label}",
        region=aoi,
        scale=30,
        crs="EPSG:4326",
        maxPixels=1e10,
    )
    task.start()  # Must call .start()!
    tasks.append(task)
```
*(Cast integer classification/probability rasters with `.toByte()` or `.toInt16()` before exporting—exporting `float64` rasters inflates GeoTIFF size 4–8× and slows Drive/Cloud Storage writes.)*

### Exponential Backoff for Transient Timeout / Memory Spikes
Wrap critical interactive `.getInfo()` / `computeValue()` calls in bounded exponential backoff ONLY for transient capacity/timeout errors—fail fast on syntax or missing-band `EEException`s:

```python
import time
import ee

def compute_with_backoff(ee_obj, max_retries: int = 3, base_delay: float = 1.0):
    delay = base_delay
    for attempt in range(max_retries):
        try:
            return ee_obj.getInfo()
        except ee.EEException as exc:
            msg = str(exc)
            transient = any(t in msg for t in ("Computation timed out", "Too Many Requests", "503"))
            if transient and attempt < max_retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise
```
