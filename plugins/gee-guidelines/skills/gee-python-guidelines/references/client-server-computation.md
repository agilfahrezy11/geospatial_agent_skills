# Client vs Server-Side Computation in GEE Python

 Deep-dive reference for expression-graph (DAG) execution boundaries, `.map()` / `.iterate()` rules, `ComputedObject` type casting, `GeoDataFrame` ↔ `ee` boundary hygiene, and offline unit-test mocking.

## Table of Contents
1. [How the Expression DAG Executes](#1-how-the-expression-dag-executes)
2. [Exact Boundary Classification of GEE Methods](#2-exact-boundary-classification-of-gee-methods)
3. [Writing Safe `.map()` and `.iterate()` Functions](#3-writing-safe-map-and-iterate-functions)
4. [Server-Side Conditionals, Null Handling, and Array Ops](#4-server-side-conditionals-null-handling-and-array-ops)
5. [Client ↔ Server Geospatial & Tabular Handoffs](#5-client--server-geospatial--tabular-handoffs)
6. [Testing GEE Python Code Offline with Mocks](#6-testing-gee-python-code-offline-with-mocks)

---

## 1. How the Expression DAG Executes

When Python executes `ndvi = image.normalizedDifference(["NIR", "RED"])`, **no pixels are read and no HTTP request is sent**. The `earthengine-api` client constructs a nested tree of `ee.ComputedObject` / `ee.Function` nodes locally in Python RAM.

```python
import ee

# 1. Pure local DAG construction (0 network calls, 0 EECUs)
col = (
    ee.ImageCollection("LANDSAT/LC08/C02/T1_L2")
    .filterBounds(aoi)
    .filterDate("2023-01-01", "2023-12-31")
    .filter(ee.Filter.lt("CLOUD_COVER_LAND", 20))
)
composite = col.median()
ndvi = composite.normalizedDifference(["SR_B5", "SR_B4"]).rename("NDVI")
mean_dict = ndvi.reduceRegion(
    reducer=ee.Reducer.mean(),
    geometry=aoi,
    scale=30,
    maxPixels=1e9,
)

# Notice: mean_dict is STILL a lazy ee.Dictionary proxy!
# Calling print(mean_dict) does NOT raise TypeError; it prints the serialized JSON graph.

# 2. Boundary crossing: serializes the DAG, sends 1 RPC, blocks until evaluated
mean_val = mean_dict.getInfo()["NDVI"]
```

### Critical Consequence: Re-evaluating Unshared `.getInfo()` Calls
GEE evaluates the DAG attached to *each* boundary call independently (modulo short-lived server tile/result caches). Calling `.getInfo()` five times on five metrics derived from the same `sampleRegions()` or `errorMatrix()` forces five round-trips and risks recomputing upstream nodes:

```python
# ❌ BAD: 4 separate RPCs against the same confusion matrix DAG
cm = test_samples.classify(model).errorMatrix("class_id", "classification")
oa = cm.accuracy().getInfo()
kappa = cm.kappa().getInfo()
pa = cm.producersAccuracy().getInfo()
ua = cm.consumersAccuracy().getInfo()

# ✅ GOOD: 1 RPC via ee.Dictionary bundling
metrics = ee.Dictionary({
    "oa": cm.accuracy(),
    "kappa": cm.kappa(),
    "pa": cm.producersAccuracy(),
    "ua": cm.consumersAccuracy(),
    "matrix": cm.array(),
}).getInfo()
```

---

## 2. Exact Boundary Classification of GEE Methods

| Category | Methods | Crosses Boundary? | Returns |
|---|---|---|---|
| **Collection filtering/transforms** | `.filter()`, `.filterBounds()`, `.filterDate()`, `.limit()`, `.sort()`, `.map()`, `.merge()`, `.flatten()`, `.linkCollection()` | No | `ee.ImageCollection` / `ee.FeatureCollection` |
| **Raster math & compositing** | `.select()`, `.rename()`, `.regexpRename()`, `.addBands()`, `.multiply()`, `.expression()`, `.where()`, `.updateMask()`, `.unmask()`, `.remap()`, `.convolve()`, `.median()`, `.reduce()`, `.qualityMosaic()` | No | `ee.Image` |
| **Spatial & tabular reductions** | `.reduceRegion()`, `.reduceRegions()`, `.reduceNeighborhood()`, `.reduceToImage()`, `.reduceColumns()`, `.aggregate_array()`, `.aggregate_histogram()`, `.aggregate_stats()` | **No** | `ee.Dictionary`, `ee.FeatureCollection`, `ee.Image`, `ee.List` |
| **Sampling & ML** | `.sample()`, `.sampleRegions()`, `.stratifiedSample()`, `clf.train()`, `img.classify()`, `fc.classify()`, `fc.errorMatrix()`, `clf.explain()` | **No** | `ee.FeatureCollection`, `ee.Classifier`, `ee.Image`, `ee.ConfusionMatrix`, `ee.Dictionary` |
| **Element accessors** | `.first()`, `.size()`, `.get()`, `.getNumber()`, `.getString()`, `.bandNames()`, `.propertyNames()`, `.geometry()` | **No** | `ee.Element`, `ee.Number`, `ee.ComputedObject`, `ee.List`, `ee.Geometry` |
| **Interactive value/table/pixel fetch** | `.getInfo()`, `ee.data.computeValue()`, `ee.data.computeFeatures()`, `ee.data.computePixels()`, `ic.getRegion(...).getInfo()` | **Yes (Blocking)** | Python `dict` / `list` / `int` / `float` / `DataFrame` / `ndarray` |
| **Visualization & direct download** | `.getMapId()`, `.getThumbURL()`, `.getDownloadURL()` | **Yes (Blocking)** | Tile fetcher dict / HTTPS URL string |
| **Batch export** | `ee.batch.Export.image.toDrive(...).start()`, `toAsset(...).start()`, `toCloudStorage(...).start()`, `ee.batch.Export.table.*(...).start()` | **Yes (Async Batch)** | Starts server-side `ee.batch.Task` |

---

## 3. Writing Safe `.map()` and `.iterate()` Functions

### How Python `.map(fn)` Actually Works
When you call `collection.map(fn)`, the Python client invokes `fn(placeholder_element)` **exactly once** on your local machine using a symbolic variable placeholder to record the subgraph, then sends that recorded subgraph to Google's servers to run in parallel across all elements.

Rules that follow directly from single-pass symbolic tracing:
1. **No `.getInfo()`, `ee.data.*`, or `Export` inside `fn`:** Attempting `.getInfo()` on the symbolic placeholder raises an `EEException` (`Parameter 'object' is required` or `Unrecognized argument type` / variable scope error).
2. **Always return an `ee.Element` / `ee.ComputedObject`:** Returning `None` crashes collection mapping.
3. **Preserve properties across band math:** Arithmetic (`img.multiply(0.0001)`), `.select()`, and `.updateMask()` may drop or subset non-system properties needed downstream (such as `system:time_start` or solar angles). Copy them explicitly:
   ```python
   def scale_s2(img: ee.Image) -> ee.Image:
       scaled = img.multiply(0.0001).toFloat()
       return ee.Image(scaled.copyProperties(img, img.propertyNames()))
   ```
4. **Explicitly cast untyped `ComputedObject` inputs:**
   `ee.ImageCollection.map` passes an `ee.Image` and `ee.FeatureCollection.map` passes an `ee.Feature`, **but** `ee.List.map` and `.get(key)` produce generic `ee.ComputedObject` instances that lack `.add()`, `.multiply()`, `.select()`, or `.set()`:
   ```python
   # ❌ Raises AttributeError: 'ComputedObject' object has no attribute 'Filter' / 'multiply'
   # classes.map(lambda c: c.multiply(10))

   # ✅ Cast explicitly inside ee.List.map
   classes = roi.aggregate_array("class_id").distinct()
   per_class_fc = ee.FeatureCollection(
       classes.map(lambda c: roi.filter(ee.Filter.eq("class_id", c)).randomColumn("r", 42).limit(500))
   ).flatten()
   ```
5. **Avoid `.iterate()` when `.map()` or array reducers work:**
   `collection.iterate(fn, initial)` forces **sequential** state dependency on the server, defeating distributed parallelism. For cumulative sums or piecewise trajectories across time/bins, convert to `ee.Array` and use `.accum(axis)` or `ee.Algorithms.TemporalSegmentation.LandTrendr`.

### When a Plain Python `for` Loop IS the Right Tool
If you have a **small, fixed client-side sequence** (e.g., `bands = ["BLUE", "GREEN", "RED", "NIR", "SWIR1", "SWIR2"]`, or `years = [2015, 2020, 2024]`), loop in Python to construct graph nodes and combine them into one `ee.Image` or `ee.ImageCollection.fromImages(...)` **without** `.getInfo()`:

```python
# ✅ Client loop over 6 known band names -> 1 server DAG, 0 RPCs
injected = []
for band in ["RED_EDGE1", "RED_EDGE2", "RED_EDGE3", "RED_EDGE4", "SWIR1", "SWIR2"]:
    w = std_20m.select([band]).divide(std_hpf).multiply(0.25)
    injected.append(resampled_20m.select([band]).add(hpf.multiply(w)).rename(band))
sharpened_20m = ee.Image.cat(injected)
```

Only avoid Python `for` loops when:
- You call `.getInfo()` inside the loop ("Loop of Death"), OR
- The loop count is large (>50–100 iterations), which balloons the serialized JSON DAG past GEE's request payload limit (~10 MB) and causes `"Request payload size exceeds the limit"`.

---

## 4. Server-Side Conditionals, Null Handling, and Array Ops

### Prefer Masks, `.where()`, and `.remap()` Over `ee.Algorithms.If`
For pixel-level branching, `.updateMask()`, `.unmask()`, `.where()`, and `.remap()` operate natively on tiles in parallel:

```python
# Conditional replacement: replace invalid rule hits (-999999) with base class
remapped = code_img.remap(from_codes, target_ids, -999999)
corrected = base_cls.where(remapped.neq(-999999), remapped).toInt()

# Guarded division without zero-division NaNs:
safe_denom = denom.max(1e-6)  # or denom.add(denom.eq(0)) when sign matters
```

### Safe Empty-Collection & Null-Property Guards
When an annual or regional filter might yield 0 scenes inside a multi-period pipeline, guard server-side without `.getInfo()` round-trips:

```python
empty_fallback = (
    ee.Image.constant([0.0] * len(bands))
    .rename(bands)
    .toFloat()
    .updateMask(ee.Image.constant(0))
)
safe_composite = ee.Image(
    ee.Algorithms.If(
        filtered_col.size().gt(0),
        filtered_col.median().select(bands).toFloat(),
        empty_fallback,
    )
)
```

For dictionary/histogram lookups where a band or key might be null (e.g., completely masked region):
```python
default_hist = ee.Dictionary({"bucketMeans": [0.0, 1.0], "histogram": [1.0, 1.0]})
raw_hist = ee.Dictionary(
    ee.List([hist_dict.get(band_name), default_hist]).reduce(ee.Reducer.firstNonNull())
)
```

### Server-Side Argmax Across Multi-Band Probability Stacks
To convert $K$ probability bands into a hard integer class map on the server:
```python
# sorted_ids is a Python list of int class IDs matching prob_stack band order, e.g. [1, 2, 5, 8]
max_prob_index = prob_stack.toArray().arrayArgmax().arrayGet(0)
hard_class = max_prob_index.remap(list(range(len(sorted_ids))), sorted_ids).rename("classification")
confidence = prob_stack.toArray().arrayReduce(ee.Reducer.max(), [0]).arrayGet([0]).rename("confidence")
```

---

## 5. Client ↔ Server Geospatial & Tabular Handoffs

### Uploading Local Shapefiles / GeoDataFrames to GEE
Complex client polygons serialized inline into `ee.Geometry` get embedded into **every** downstream `reduceRegion` / `clip` / `sampleRegions` request payload. Clean and simplify locally first:

```python
import geopandas as gpd
import pandas as pd
from shapely.validation import make_valid
import ee

def gdf_to_ee_feature_collection(gdf: gpd.GeoDataFrame, max_vertices: int = 3000) -> ee.FeatureCollection:
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    elif str(gdf.crs).upper() != "EPSG:4326":
        gdf = gdf.to_crs("EPSG:4326")

    gdf = gdf[gdf.geometry.notnull() & ~gdf.geometry.is_empty].copy()
    invalid = ~gdf.geometry.is_valid
    if invalid.any():
        gdf.loc[invalid, "geometry"] = gdf.loc[invalid, "geometry"].apply(make_valid)

    features = []
    for _, row in gdf.iterrows():
        geom = row.geometry
        if hasattr(geom, "exterior") and len(geom.exterior.coords) > max_vertices:
            geom = geom.simplify(tolerance=0.001, preserve_topology=True)
        # Strip NaN/NaT values—JSON serialization rejects float('nan')
        props = {k: v for k, v in row.drop("geometry").to_dict().items() if pd.notna(v)}
        features.append(ee.Feature(geom.__geo_interface__, props))
    return ee.FeatureCollection(features)
```
*(Tip: If a training or boundary dataset exceeds a few thousand features or several megabytes, upload it once as a GEE Table Asset and reference `ee.FeatureCollection("projects/.../assets/...")` instead of inlining GeoJSON on every call.)*

### Accepting Flexible AOI Inputs (`ee.Geometry` vs `ee.FeatureCollection`)
Functions in geospatial pipelines often receive either an `ee.Geometry` or an `ee.FeatureCollection`. Normalize before calling geometry-only methods like `.buffer()` or `.centroid(maxError=1000)`:
```python
geometry = aoi.geometry() if isinstance(aoi, (ee.FeatureCollection, ee.Feature)) else aoi
centroid_lon_lat = geometry.centroid(maxError=1000).getInfo()["coordinates"]
```
*(Always pass a non-zero `maxError` in meters—such as `100` or `1000`—to `.centroid()`, `.bounds()`, `.area()`, `.buffer()`, and `.convexHull()` when the geometry doesn't have an intrinsic meter projection.)*

---

## 6. Testing GEE Python Code Offline with Mocks

Never require live GEE credentials in unit tests. Patch `ensure_ee_initialized` and mock chainable `ee.Image` / `ee.FeatureCollection` objects:

```python
from unittest.mock import MagicMock, patch

def make_chainable_image(name: str = "img") -> MagicMock:
    img = MagicMock(name=name)
    for m in (
        "select", "rename", "addBands", "multiply", "add", "subtract", "divide",
        "toFloat", "toInt", "byte", "clip", "updateMask", "unmask", "where",
        "remap", "normalizedDifference", "copyProperties", "set",
    ):
        getattr(img, m).return_value = img
    return img

@patch("my_package.module.ensure_ee_initialized")
@patch("my_package.module.ee")
def test_pipeline_builds_graph_without_network(mock_ee, mock_init):
    img = make_chainable_image()
    mock_ee.Image.side_effect = lambda x=None: x if x is img else make_chainable_image()
    # Assert band selections, scale factors, and zero unexpected .getInfo() calls
```
