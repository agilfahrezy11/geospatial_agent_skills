# Standard Python & GEE JavaScript vs GEE Python Reference

Side-by-side reference comparing standard Python (`numpy`/`pandas`/`sklearn`), GEE JavaScript (Code Editor), and GEE Python (`ee`), including verified `earthengine-api` (`1.7+`) signatures and end-to-end patterns from [An Intro to the Earth Engine Python API](https://developers.google.com/earth-engine/tutorials/community/intro-to-python-api).

## Table of Contents
1. [Standard Python vs GEE Python](#1-standard-python-vs-gee-python)
2. [GEE JavaScript (Code Editor) → GEE Python Translation Rules](#2-gee-javascript-code-editor--gee-python-translation-rules)
3. [Python Ecosystem Workflows (`pandas`, `matplotlib`, `folium`, `geemap`, `spyndex`)](#3-python-ecosystem-workflows-pandas-matplotlib-folium-geemap-spyndex)
4. [Verified GEE Python Class & Method Reference (Anti-Hallucination)](#4-verified-gee-python-class--method-reference-anti-hallucination)

---

## 1. Standard Python vs GEE Python

| Dimension | Standard Python (`numpy` / `pandas`) | GEE Python (`ee`) |
|---|---|---|
| **Evaluation** | Eager, in-process, immediate | Lazy proxy DAG; evaluated remotely on boundary calls |
| **`print(obj)`** | Prints computed array/value | Prints **serialized JSON expression graph** (does **not** compute pixels or raise `TypeError`) |
| **Boolean `if` / `and` / `or` / `not`** | Evaluates truthiness of values | **Broken on `ee.*` proxies** (proxies are always truthy); use `.where()`, `.updateMask()`, `ee.Filter.And/Or/Not`, `img.And/Or/Not()`, `ee.Algorithms.If` |
| **Math operators** | `+`, `-`, `*`, `/`, `**`, `%` operate eagerly on arrays/scalars | `+`, `-`, `*`, `/`, `**`, `%` work on `ee.Image` via operator overloading (not on generic `ComputedObject`); prefer explicit `.add()`, `.subtract()`, `.multiply()`, `.divide()`, `.pow()`, `.mod()` so types and band behavior stay unambiguous |
| **`atan2` argument order** | `math.atan2(y, x)` / `np.arctan2(y, x)` | **`x.atan2(y)`** (`x` is receiver, `y` is argument—reversed from `math.atan2`!) |
| **Iteration** | Fast local vectorization / loops | `.map(fn)` for dynamic server collections; Python `for` loop ONLY for small static client lists (e.g., 6 band names) without `.getInfo()` |
| **Error timing** | Immediate stack trace at offending line | Deferred until `.getInfo()` / `compute*()` / `Export` runs the serialized DAG |
| **Timestamps** | Seconds (`datetime.fromtimestamp(s)`) | **Milliseconds since UTC epoch** (`system:time_start` → divide by `1000` or `pd.to_datetime(ms, unit="ms", utc=True)`) |

---

## 2. GEE JavaScript (Code Editor) → GEE Python Translation Rules

When porting GEE JavaScript snippets or documentation examples to Python:

1. **No `var`, semicolons, or unquoted dict keys:**
   JS `{bands: ['B4', 'B3', 'B2'], min: 0, max: 0.3}` → Python `{"bands": ["B4", "B3", "B2"], "min": 0, "max": 0.3}` (quote all dictionary keys!).
2. **Literals:** JS `true` / `false` / `null` → Python `True` / `False` / `None`.
3. **Reserved Python keywords (`and`, `or`, `not`):**
   - JS `ee.Filter.and(f1, f2)` → Python `ee.Filter.And(f1, f2)` (`Or`, `Not`).
   - JS `mask1.and(mask2)` → Python `mask1.And(mask2)` (`Or`, `Not`).
4. **Anonymous functions (`function(img) { ... }`):**
   - Single expression → `lambda img: img.normalizedDifference(["B8", "B4"])`
   - Multi-step logic → standard `def add_indices(img): ... return img.addBands(...)` (Python `lambda` cannot contain statements).
5. **Multiline method chaining:**
   Wrap chained calls in parentheses `(...)` rather than trailing backslashes or bare leading dots:
   ```python
   composite = (
       ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
       .filterBounds(aoi)
       .filterDate("2023-01-01", "2023-12-31")
       .median()
   )
   ```
6. **Exports require `ee.batch.` AND `.start()`:**
   JS `Export.image.toDrive({...})` → Python `task = ee.batch.Export.image.toDrive(...); task.start()`.
7. **No `Map`, `ui.*`, or `Chart.*` globals:**
   Code Editor UI widgets (`ui.Panel`, `ui.Chart`, `Map.addLayer`, `Map.centerObject`) do **not** exist in `earthengine-api`. Use `geemap`, `folium`, `matplotlib`, or `plotly` (see Section 3).

---

## 3. Python Ecosystem Workflows (`pandas`, `matplotlib`, `folium`, `geemap`, `spyndex`)

Patterns aligned with Google's *An Intro to the Earth Engine Python API*:

### A. Time-Series Extraction (`getRegion` → `pandas` → `matplotlib`)
`ic.getRegion(geometry, scale)` extracts `[id, longitude, latitude, time, *bands]` rows across an `ee.ImageCollection` in **one** `.getInfo()` call:

```python
import pandas as pd
import matplotlib.pyplot as plt
import ee

poi = ee.Geometry.Point([106.8272, -6.1751])
lst_col = (
    ee.ImageCollection("MODIS/061/MOD11A1")
    .filterDate("2023-01-01", "2024-01-01")
    .select(["LST_Day_1km"])
)

raw_rows = lst_col.getRegion(poi, scale=1000).getInfo()
header, data = raw_rows[0], raw_rows[1:]
df = pd.DataFrame(data, columns=header).dropna(subset=["LST_Day_1km"])
df["datetime"] = pd.to_datetime(df["time"], unit="ms", utc=True)
df["lst_celsius"] = df["LST_Day_1km"].astype(float) * 0.02 - 273.15
df = df.sort_values("datetime")

fig, ax = plt.subplots(figsize=(9, 4))
ax.plot(df["datetime"], df["lst_celsius"], marker="o", markersize=3)
ax.set_ylabel("Land Surface Temp (°C)")
```

### B. Interactive Web Maps (`folium` & `geemap`)
With `folium` (standard library-free notebook/web integration via `getMapId`):
```python
import folium
import ee

def add_ee_layer(self, ee_image_object, vis_params, name):
    map_id_dict = ee.Image(ee_image_object).getMapId(vis_params)
    folium.raster_layers.TileLayer(
        tiles=map_id_dict["tile_fetcher"].url_format,
        attr='Map Data &copy; <a href="https://earthengine.google.com/">Google Earth Engine</a>',
        name=name,
        overlay=True,
        control=True,
    ).add_to(self)

folium.Map.add_ee_layer = add_ee_layer

m = folium.Map(location=[-6.1751, 106.8272], zoom_start=10)
m.add_ee_layer(
    composite,
    {"bands": ["RED", "GREEN", "BLUE"], "min": 0.0, "max": 0.3, "gamma": 1.4},
    "RGB Composite",
)
folium.LayerControl().add_to(m)
```
Or with `geemap` (install separately via `pip install geemap` if not already present):
```python
import geemap

m = geemap.Map()
m.centerObject(aoi, zoom=10)
m.addLayer(composite, {"bands": ["RED", "GREEN", "BLUE"], "min": 0, "max": 0.3}, "Composite")
```

### C. Static Thumbnails vs Small Downloads vs Batch Exports
- **Static PNG preview (<32 MB):**
  ```python
  url = composite.getThumbURL({
      "bands": ["RED", "GREEN", "BLUE"],
      "min": 0.0,
      "max": 0.3,
      "region": aoi,
      "dimensions": 512,
      "format": "png",
  })
  ```
- **Direct GeoTIFF link (only for small regions <32 MB; token expires):**
  ```python
  dl_url = composite.getDownloadURL({
      "bands": ["RED", "GREEN", "BLUE"],
      "region": aoi,
      "scale": 30,
      "format": "GEO_TIFF",
  })
  ```
- **Production / large AOI GeoTIFFs:** Always use `ee.batch.Export.image.toDrive(...)` or `toCloudStorage(...)` or `toAsset(...)` + `.start()`.

### D. Spectral Indices with `spyndex` on `ee.Image`
`spyndex.computeIndex` accepts `ee.Image` bands directly and returns a lazy `ee.Image` (zero RPCs):
```python
import spyndex

indices_img = spyndex.computeIndex(
    index=["NDVI", "EVI", "MNDWI"],
    params={
        "N": composite.select("NIR"),
        "R": composite.select("RED"),
        "G": composite.select("GREEN"),
        "B": composite.select("BLUE"),
        "S1": composite.select("SWIR1"),
        "g": 2.5, "C1": 6.0, "C2": 7.5, "L": 1.0,
    },
)
```

---

## 4. Verified GEE Python Class & Method Reference (Anti-Hallucination)

Every signature below is verified against `earthengine-api` (`1.7+`). Do **not** invent methods outside GEE's actual API surface:

### `ee.Classifier` (Supervised Classification)
- **Valid constructors:**
  - `ee.Classifier.smileRandomForest(numberOfTrees, variablesPerSplit=None, minLeafPopulation=1, bagFraction=0.5, maxNodes=None, seed=0)`
  - `ee.Classifier.smileCart(maxNodes=None, minLeafPopulation=1)`
  - `ee.Classifier.smileGradientTreeBoost(numberOfTrees, shrinkage=0.005, samplingRate=0.7, maxNodes=None, loss="LeastAbsoluteDeviation", seed=0)`
  - `ee.Classifier.libsvm(decisionProcedure="Voting", svmType="C_SVC", kernelType="LINEAR", ...)`
  - `ee.Classifier.smileKNN(...)`, `ee.Classifier.smileNaiveBayes(...)`, `ee.Classifier.minimumDistance(...)`, `ee.Classifier.amnhMaxent(...)`, `ee.Classifier.decisionTree(treeString)`, `ee.Classifier.decisionTreeEnsemble(treeStrings)`
- **Valid instance methods:**
  - `.setOutputMode(mode)` — `"CLASSIFICATION"` (default), `"PROBABILITY"` (binary 0/1 classes only), `"MULTIPROBABILITY"` (1D array of class probabilities sorted by integer class ID), `"REGRESSION"`.
  - `.train(features, classProperty, inputProperties=None, subsampling=None, subsamplingSeed=None)`
  - `.explain()` → returns `ee.Dictionary` (contains `"importance"` dict for `smileRandomForest` / `smileGradientTreeBoost`).
  - `.confusionMatrix()` → resubstitution (training) `ee.ConfusionMatrix`; for held-out test accuracy, use `test_fc.classify(trained_model).errorMatrix(actual_col, "classification")`.
- **Non-existent (hallucinated):** `ee.Classifier.randomForest`, `ee.Classifier.xgboost`, `clf.fit()`, `clf.predict()`, `clf.predict_proba()`, `clf.feature_importances_`.

### `ee.ConfusionMatrix` (Accuracy Metrics)
- **Valid methods:**
  - `.accuracy()` (Overall Accuracy), `.kappa()`, `.producersAccuracy()` (Recall, 2D column array), `.consumersAccuracy()` (User's Accuracy / Precision, 2D row array), `.fscore(beta=1)` (1D array of per-class F-scores), `.array()` (2D confusion matrix), `.order()` (ordered class labels).
- **Non-existent (hallucinated):** `.usersAccuracy()`, `.userAccuracy()`, `.producerAccuracy()`, `.f1Score()`, `.precision()`, `.recall()`.

### `ee.Filter` (Predicates)
- **Valid constructors:**
  - Comparison: `eq`, `neq`, `lt`, `lte`, `gt`, `gte`, `inList`, `listContains`, `notNull`, `rangeContains`
  - Logical: **`And`**, **`Or`**, **`Not`** *(capitalized!)*
  - Spatial/Temporal: `bounds`, `intersects`, `disjoint`, `isContained`, `withinDistance`, `date`, `calendarRange`, `dayOfYear`, `maxDifference`
  - String: `stringContains`, `stringStartsWith`, `stringEndsWith`
- **Non-existent (hallucinated):** `ee.Filter.and`, `ee.Filter.or`, `ee.Filter.not`, `ee.Filter.mod`, `ee.Filter.isNull` (use `ee.Filter.Not(ee.Filter.notNull([prop]))`).

### `ee.Image` & `ee.ImageCollection` Gotchas
- **Collection shorthand vs `.reduce()`:**
  `col.median()`, `col.mean()`, `col.min()`, `col.max()`, `col.mosaic()` **preserve original band names**. `col.reduce(ee.Reducer.median())` **appends `_median` to every band name** (`BLUE_median`)—chain `.rename(orig_bands)` if downstream code expects original names.
- **Stratified vs Region Sampling:**
  - `image.sampleRegions(collection, properties=None, scale=None, projection=None, tileScale=1, geometries=False)` — samples pixels intersecting a `FeatureCollection`.
  - `image.stratifiedSample(numPoints, classBand=None, region=None, scale=None, projection=None, seed=0, classValues=None, classPoints=None, dropNulls=True, tileScale=1, geometries=False)` — generates stratified random points from a discrete class band. *(Note: there is **no** `maxFeatures` parameter on `sampleRegions` or `reduceRegions`.)*
- **Native Temporal Segmentation:**
  - `ee.Algorithms.TemporalSegmentation.LandTrendr(timeSeries, maxSegments=6, spikeThreshold=0.9, vertexCountOvershoot=3, preventOneYearRecovery=True, recoveryThreshold=0.25, pvalThreshold=0.05, bestModelProportion=0.75, minObservationsNeeded=6)` — Band 0 of each annual image drives vertex detection (disturbance = **increasing** values, so multiply `NBR`/`NDVI`/`NDMI` by `-1`); subsequent bands produce `<band>_fit` 1D annual arrays.
  - `ee.Algorithms.TemporalSegmentation.Ccdc(...)` — Continuous Change Detection and Classification.
- **`ee.Terrain`:**
  - `ee.Terrain.slope(input)`, `ee.Terrain.aspect(input)`, `ee.Terrain.hillshade(input, azimuth=270, elevation=45)`, `ee.Terrain.products(input)`.
