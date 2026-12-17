---
name: gee-python-guidelines
description: Google Earth Engine (GEE) Python API (`ee`) coding rules for client vs server separation, EECU and `.getInfo()` optimization, standard Python vs GEE expression graphs, and verified GEE API usage. Use whenever writing, reviewing, debugging, or testing Python code that imports `ee` (`ee.Image`, `ee.ImageCollection`, `ee.FeatureCollection`, `ee.Classifier`, `ee.Reducer`, `ee.Filter`, `ee.Algorithms`, `ee.data`, `ee.batch.Export`, or `geemap`/`eemont`/`spyndex` with Earth Engine), translating GEE JavaScript Code Editor scripts to Python, fixing memory/timeout/quota errors, or integrating GEE with `pandas`, `geopandas`, `scikit-learn`, `folium`, or `matplotlib`.
---

# Google Earth Engine Python API Coding Guidelines

Earth Engine Python (`ee`) is a **declarative expression-graph builder** over Google's distributed cloud compute, not an eager in-memory array library. Every rule below prevents four failure modes: mixing client and server execution, treating GEE proxies like standard Python objects, wasting Earth Engine Compute Units (EECUs) or network round-trips, and hallucinating non-existent `ee.*` functions.

---

## 1. Core Mental Model: Proxy DAG vs Boundary Calls

Every `ee.*` constructor and method (`ee.Image`, `ee.ImageCollection`, `ee.FeatureCollection`, `ee.Number`, `ee.List`, `ee.Dictionary`, `ee.Classifier`) builds a local **proxy node** in a JSON Directed Acyclic Graph (DAG). Proxy nodes hold **zero pixel or feature data** and execute in nanoseconds without touching the network.

- **Graph-building calls (stay on server, 0 RPCs, 0 EECUs until evaluated):**
  `.filter*()`, `.select()`, `.rename()`, `.map()`, `.mosaic()`, `.qualityMosaic()`, `.median()`, `.reduce()`, `.reduceRegion()`, `.reduceRegions()`, `.sample()`, `.sampleRegions()`, `.stratifiedSample()`, `.classify()`, `.first()`, `.size()`, `.get()`, `.toArray()`, `.expression()`.
  *(Note: `.reduceRegion()`, `.sampleRegions()`, `.first()`, `.size()`, and `.get()` do **not** trigger execution—they return lazy `ee.Dictionary`, `ee.FeatureCollection`, `ee.Element`, `ee.Number`, or `ee.ComputedObject` proxies.)*
- **Boundary calls (trigger server evaluation, network I/O, and EECU consumption):**
  - `.getInfo()` / `ee.data.computeValue(obj)` — synchronous blocking RPC; returns Python primitives/GeoJSON.
  - `ee.data.computeFeatures(params)` / `ee.data.computePixels(params)` — synchronous paginated table (`PANDAS_DATAFRAME` / `GEOPANDAS_GEODATAFRAME`) or raster (`NUMPY_NDARRAY` / GeoTIFF) retrieval.
  - `.getMapId(vis_params)` / `.getThumbURL(params)` / `.getDownloadURL(params)` — synchronous tile/thumbnail/small-raster generation.
  - `ee.batch.Export.image.*(...).start()` / `ee.batch.Export.table.*(...).start()` — asynchronous batch job execution.

---

## 2. Lazy Initialization & Offline Unit Testing

Defer `ee.Initialize()` until the first runtime class instantiation or entrypoint call—never run `ee.Initialize()` at module import time, which breaks `pytest` collection, offline imports, and multi-credential setups.

```python
import os
from typing import Optional
import ee

_ee_initialized = False

def ensure_ee_initialized(
    project: Optional[str] = None,
    service_account_file: Optional[str] = None,
) -> None:
    global _ee_initialized
    if _ee_initialized:
        return
    if service_account_file:
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = service_account_file
        ee.Initialize(project=project) if project else ee.Initialize()
    else:
        # Uses existing OAuth/ADC credentials; call ee.Authenticate() interactively only when needed
        ee.Initialize(project=project) if project else ee.Initialize()
    _ee_initialized = True
```

- **Unit tests:** Mock `ee` and `ensure_ee_initialized` (`unittest.mock.patch`) so tests verify graph assembly and client logic offline without calling live Earth Engine servers.

---

## 3. Never Mix Client and Server Execution

### Conditionals and Null Coalescing
An `ee.*` proxy is a normal Python object instance, so `if ee_number.gt(0):` **always evaluates `True`** in Python and silently executes the wrong branch.

- **Pixel conditionals:** Use masks and `.where()` instead of Python `if/else`:
  ```python
  # Cap values > 1.0 to 1.0 and mask clouds without any boundary call
  clean = image.updateMask(qa.bitwiseAnd(1 << 3).eq(0)).where(image.gt(1.0), 1.0)
  ```
- **Server scalar/collection branching:** Use `ee.Algorithms.If(condition, true_val, false_val)` and cast the returned `ComputedObject` (`ee.Image(ee.Algorithms.If(...))`). Because `Algorithms.If` can evaluate both branches, prefer `ee.Filter` or `.where()` whenever possible.
- **Nullable metadata properties:** Python `or` / `is None` cannot inspect server `null`. Coalesce server-side with `firstNonNull()`:
  ```python
  sun_elev = ee.Number(
      ee.List([image.get("SUN_ELEVATION"), 0]).reduce(ee.Reducer.firstNonNull())
  )
  ```

### Loops: Dynamic Server Collections vs Static Client Lists
Distinguish **what** you are iterating over:

1. **Dynamic server collections (`ee.ImageCollection`, `ee.FeatureCollection`, `ee.List` of server length):**
   Use `.map(fn)`. Inside `fn(el)`:
   - Return an `ee.*` object (keep original metadata via `.copyProperties(img, img.propertyNames())` when band math strips properties).
   - Never call `.getInfo()`, `Export`, or mutate outer Python lists. (`print(el)` inside `.map()` only prints the symbolic proxy *once* during graph serialization, not per element.)
   - **Cast untyped elements** from `ee.List.map()` or `.get()` before calling typed methods (`ee.Number(x).multiply(2)`, `ft.getNumber("val")`, `ee.Image(x)`).
   - **Avoid Python closure late-binding** when creating `.map()` callbacks inside a Python loop:
     ```python
     def make_harmonizer(sensor_code: str):
         return lambda img: harmonize_sensor(img, sensor_code)
     col = col.map(make_harmonizer(sensor))
     ```

2. **Small, fixed client-side lists (e.g., 6 known band names or 3 named mapping periods):**
   Use a plain Python `for` loop to assemble `ee.Image` graph nodes and stack with `ee.Image.cat(bands)` **without** calling `.getInfo()`. This avoids `ee.List.map` casting overhead while producing a single server DAG:
   ```python
   bands = ["BLUE", "GREEN", "RED", "NIR", "SWIR1", "SWIR2"]
   matched = [
       src.select(b).interpolate(src_x[b], src_cdf[b], "clamp").rename(b)
       for b in bands
   ]
   result = ee.Image.cat(matched)  # Zero RPCs; builds one DAG
   ```

### Client Geospatial & ML Handoff (`geopandas` / `pandas` / `scikit-learn`)
- **Sanitize client vectors before constructing `ee.Geometry` / `ee.FeatureCollection`:**
  Reproject `GeoDataFrame` to `EPSG:4326`, repair invalid rings (`shapely.validation.make_valid`), strip `NaN` attributes (`{k: v for k, v in props.items() if pd.notna(v)}`—`NaN` fails GEE JSON serialization), and simplify polygons exceeding ~3,000 vertices so serialized DAG payloads stay compact.
- **Extract Once, Iterate Locally:**
  For iterative cross-validation (`RFECV`), dimensionality reduction (`PCA`, `TSNE`), `silhouette_samples`, statistical modeling, or `matplotlib`/`plotly` charting:
  1. Sample server-side once while **dropping geometries** (`image.sampleRegions(collection=roi, properties=[label_col], scale=30, geometries=False, tileScale=4)` or `fc.select(cols, retainGeometry=False)`).
  2. Pull the compact property table to a `pandas.DataFrame` via `.getInfo()` (if ≤4,000 rows) or `ee.data.computeFeatures({"expression": fc, "fileFormat": "PANDAS_DATAFRAME"})`.
  3. Run iterative Python/ML steps locally at zero EECU cost.
  4. For wall-to-wall raster mapping, train a native GEE classifier (`ee.Classifier.smileRandomForest(...).train(...)`) on the selected feature names—`scikit-learn` models cannot be passed to `ee.Image.classify()`.

---

## 4. EECU & API Call Optimization

Every `.getInfo()` or `Export` re-evaluates its upstream expression graph unless GEE caches it. Minimize both **network round-trips** and **server EECU-seconds**:

1. **Bundle multiple scalars/lists into one `ee.Dictionary(...).getInfo()`:**
   ```python
   # 1 RPC instead of 4 separate .getInfo() calls
   props = ["CLOUD_COVER_LAND", "system:time_start", "WRS_PATH", "WRS_ROW"]
   summary = ee.Dictionary({
       "size": col.size(),
       **{p: col.aggregate_array(p) for p in props},
   }).getInfo()
   ```
2. **Combine reducers with `sharedInputs=True` & keep regional stats server-side:**
   ```python
   stats_dict = image.select(bands).reduceRegion(
       reducer=ee.Reducer.mean().combine(ee.Reducer.stdDev(), sharedInputs=True),
       geometry=aoi,
       scale=30,
       maxPixels=1e9,
       bestEffort=True,
       tileScale=4,
   )
   # Feed stats back into raster math WITHOUT .getInfo():
   stats_img = stats_dict.toImage()
   ```
3. **Filter and select early, cap collection depth:**
   Chain `.filterBounds(aoi)` → `.filterDate(start, end)` → `.filter(ee.Filter.lt(...))` → `.limit(300)` → `.select(bands)` *before* `.map()`, compositing, or sampling.
4. **Preserve scale-on-demand (avoid `.reproject()` and premature `.clip()`):**
   - Never call `.reproject()` on intermediate layers—it defeats GEE's multi-resolution pyramid evaluation, forces global/full-res pixel materialization, and triggers `"User memory limit exceeded"`. Pass `crs` and `scale` directly to `reduceRegion()`, `sampleRegions()`, or `Export`. Only call `.reproject()` immediately before grid-dependent resampling/convolutions.
   - Do not `.clip(aoi)` every intermediate image in a collection; pass `geometry=aoi` / `region=aoi` to reducers/exports, and `.clip(aoi)` once on the final output (or `.clipToCollection(fc)` for complex `FeatureCollection` boundaries).
5. **Prefer linear-time & single-pass server algorithms:**
   - **Proximity rasters:** Rasterize vector features via `.reduceToImage(["const"], ee.Reducer.first()).unmask(0)` + `.fastDistanceTransform(1024, "pixels", "squared_euclidean").sqrt().multiply(ee.Image.pixelArea().sqrt())` instead of `cumulativeCost()` or `fc.distance(1e6)` (10–50× lower EECU).
   - **Soft classification:** Use one `ee.Classifier.smileRandomForest(...).setOutputMode("MULTIPROBABILITY")` + `.arrayFlatten([prob_band_names])` instead of training $K$ separate binary One-vs-Rest classifiers unless per-class custom weights are required.
   - **Cross-tabulation:** Encode class transitions as `past.multiply(1000).add(future)` with a single `ee.Reducer.frequencyHistogram()` instead of $K^2$ masked reductions.
   - **Sentinel-2 cloud masking:** Join Cloud Score+ server-side via `s2_col.linkCollection(ee.ImageCollection("GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED"), ["cs_cdf"])`.
   - **Static covariates:** Compute AOI-static layers (DEM elevation/slope/aspect, landform, road/coast distance) **once** and reuse across multi-period stacks.
6. **Tune memory & route heavy workloads to Batch:**
   - On `"User memory limit exceeded"` or timeouts in reductions/sampling, increase `tileScale` (`4`, `8`, or `16`—splits tiles into $4^2..16^2$ smaller chunks), drop unneeded bands/geometries (`geometries=False`), or coarsen `scale`.
   - Keep `.getInfo()`, `.getThumbURL()`, and `.getDownloadURL()` to lightweight interactive outputs (<5,000 features, <32 MB). Queue large rasters/tables asynchronously via `ee.batch.Export.*(...).start()`—start all tasks in a batch first before polling `task.active()`.
   - Profile EECU bottlenecks with `with ee.data.profiling(print):` and attribute compute with `with ee.data.workloadTagContext("my-tag"):`.

---

## 5. Verified GEE Python API Guardrails (Zero Hallucinations)

LLMs frequently invent `ee.*` methods by blending GEE JavaScript globals, deprecated pre-2020 GEE APIs, or `numpy`/`sklearn` names. **Before using any unfamiliar `ee.*` method or parameter**, verify it offline in Python (`hasattr(ee.Image, "method")`, `inspect.signature(...)`—available without calling `ee.Initialize()` in `earthengine-api` 1.x), or consult `references/python-vs-gee-comparison.md`.

| Hallucinated / Broken Call | Verified GEE Python Equivalent | Why It Fails |
|---|---|---|
| `ee.Filter.and(f1, f2)` / `or` / `not` | `ee.Filter.And(f1, f2)`, `ee.Filter.Or(...)`, `ee.Filter.Not(...)` | `and`/`or`/`not` are reserved Python keywords (`SyntaxError`) |
| `img1 and img2`, `img1 & img2` (logical) | `img1.And(img2)`, `img1.Or(img2)`, `img1.Not()`, `qa.bitwiseAnd(mask)` | Python `and` short-circuits on truthy proxy objects |
| `Export.image.toDrive({...})` | `ee.batch.Export.image.toDrive(image=..., region=..., scale=30, maxPixels=1e9).start()` | `Export` is under `ee.batch` and does nothing until `.start()` |
| `Map.addLayer(img)` / `ui.*` / `Chart.*` | `geemap.Map()`, `folium` + `img.getMapId(vis)["tile_fetcher"].url_format`, or `img.getThumbURL(vis)` | Code Editor `Map`, `ui`, and `Chart` do not exist in Python |
| `ee.Classifier.randomForest()` / `.cart()` / `.svm()` | `ee.Classifier.smileRandomForest()`, `.smileCart()`, `.libsvm()`, `.smileGradientTreeBoost()` | Legacy non-Smile classifiers were removed |
| `clf.fit(X, y)` / `clf.predict(img)` | `trained = clf.train(features=fc, classProperty=col, inputProperties=bands)` → `img.classify(trained)` | GEE classifiers use `.train()` and `Image/FC.classify()` |
| `cm.usersAccuracy()` / `cm.f1Score()` | `cm.consumersAccuracy()`, `cm.producersAccuracy()`, `cm.fscore()`, `cm.accuracy()`, `cm.kappa()` | GEE names User's Accuracy `consumersAccuracy` and F-score `fscore` |
| `ee.List([1, 2]).map(lambda x: x.multiply(2))` | `ee.List([1, 2]).map(lambda x: ee.Number(x).multiply(2))` | `x` is an untyped `ee.ComputedObject` (`AttributeError` without cast) |
| `ft.get("val").add(1)` | `ft.getNumber("val").add(1)` (or `ee.Number(ft.get("val")).add(1)`) | `.get()` returns untyped `ComputedObject`; use `getNumber`/`getString`/`getArray` |
| `col.reduce(ee.Reducer.median()).select("BLUE")` | `col.median().select("BLUE")` or `col.reduce(reducer).rename(orig_bands)` | `.reduce(ee.Reducer.median())` renames every band with a `_median` suffix |
| `y.atan2(x)` (expecting `math.atan2(y, x)`) | `x.atan2(y)` | In GEE `atan2`, the receiver is `x` and the argument is `y` |
| `ee.data.getInfo()` (for quota) | `ee.data.getAssetRootQuota(root_id)` / `with ee.data.profiling(hook):` | `ee.data.getInfo(id)` requires an asset ID |
| `LANDSAT/LC08/C01/...` or raw `COPERNICUS/S2` | `LANDSAT/LC08/C02/T1_L2` (`* 0.0000275 - 0.2`), `COPERNICUS/S2_SR_HARMONIZED` (`* 0.0001`) | Landsat C01 is deprecated; non-harmonized S2 has post-2022 BOA offset shifts |

---

## 6. Reference Guides (Read on Demand)

Load these references when your task enters their specific branch:

- **[references/client-server-computation.md](references/client-server-computation.md)** — Read when writing complex `.map()` / `.iterate()` / `ee.Algorithms.If` logic, casting `ComputedObject` outputs, validating/converting `GeoDataFrame` or Shapely geometries, or mocking `ee` in `pytest`.
- **[references/api-optimization.md](references/api-optimization.md)** — Read when optimizing EECU usage, fixing `"User memory limit exceeded"` / `"Computation timed out"` / 5,000-element `.getInfo()` aborts, paginating `ee.data.computeFeatures` / `computePixels`, profiling with `ee.data.profiling`, or batching `Export` tasks.
- **[references/python-vs-gee-comparison.md](references/python-vs-gee-comparison.md)** — Read when translating GEE JavaScript Code Editor scripts to Python, building `folium` / `geemap` / `pandas` / `matplotlib` / `spyndex` workflows (per Google's *Intro to the Earth Engine Python API*), or checking exact GEE Python class/method signatures.
