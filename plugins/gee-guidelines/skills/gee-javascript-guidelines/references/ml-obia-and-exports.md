# Classification, SNIC OBIA & Export Best Practices

Proven GEE JavaScript patterns for stratified sampling, Random Forest (`MULTIPROBABILITY`), server-side grid search, SNIC superpixel segmentation, spatial smoothing, and production exports.

## Table of Contents
1. [Stratified Sampling & Extraction](#1-stratified-sampling--extraction)
2. [Random Forest (`MULTIPROBABILITY`) & Accuracy Evaluation](#2-random-forest-multiprobability--accuracy-evaluation)
3. [Server-Side Hyperparameter Grid Search](#3-server-side-hyperparameter-grid-search)
4. [SNIC Superpixels & `int32` Overflow Prevention](#4-snic-superpixels--int32-overflow-prevention)
5. [Numerical Safety in Spatial Smoothing & Rules](#5-numerical-safety-in-spatial-smoothing--rules)
6. [Export Data Types, Pyramiding & COG Settings](#6-export-data-types-pyramiding--cog-settings)

---

## 1. Stratified Sampling & Extraction

- **Stratify per class** using `aggregate_array(classProp).distinct()` + `.map()` + `.randomColumn('random', seed)` + `.flatten()`, so rare land cover classes are represented proportionally in both train and test splits.
- **Set `geometries: false`** in `sampleRegions()` whenever extracted points are only used for tabular training/tuning/CSV export—keeping point geometries wastes memory and increases serialization size.
- **Set `tileScale: 16`** for wide feature stacks (30+ bands) to prevent `User memory limit exceeded` during extraction.

```javascript
var classes = samples.aggregate_array(classProp).distinct();
var splitFC = ee.FeatureCollection(classes.map(function(c) {
  var subset = samples.filter(ee.Filter.eq(classProp, c)).randomColumn('random', seed);
  var tr = subset.filter(ee.Filter.lt('random', 0.7)).map(function(f) { return f.set('split', 'train'); });
  var te = subset.filter(ee.Filter.gte('random', 0.7)).map(function(f) { return f.set('split', 'test'); });
  return tr.merge(te);
})).flatten();

var trainPixels = featureStack.sampleRegions({
  collection: splitFC.filter(ee.Filter.eq('split', 'train')),
  properties: [classProp],
  scale: scale,
  tileScale: 16,
  geometries: false
});
```

---

## 2. Random Forest (`MULTIPROBABILITY`) & Accuracy Evaluation

### Multi-Probability Array Flattening
`ee.Classifier.smileRandomForest(params).setOutputMode('MULTIPROBABILITY')` returns a **1D array band** whose elements are ordered by **ascending numeric class ID**.

- Always sort your class schema keys numerically (`Object.keys(schema).map(Number).sort(function(a, b) { return a - b; })`) before calling `.arrayFlatten([classBands])`. Relying on unsorted object key order or string sorting (`'10'` before `'2'`) silently scrambles class labels!
- Omit `variablesPerSplit` when not explicitly tuned so GEE uses its default `sqrt(numFeatures)`.
- Pass a fixed `seed` for reproducibility.

```javascript
var sortedIds = Object.keys(classSchema).map(Number).sort(function(a, b) { return a - b; });
var classBands = sortedIds.map(function(id) { return classSchema[id]; });

var rf = ee.Classifier.smileRandomForest({
  numberOfTrees: 400,
  minLeafPopulation: 1,
  seed: 42
}).setOutputMode('MULTIPROBABILITY');

var trained = rf.train({
  features: trainPixels,
  classProperty: classProp,
  inputProperties: featureStack.bandNames()
});

var probsImage = featureStack.classify(trained)
  .rename('probs')
  .arrayFlatten([classBands]);
```

### Converting Probabilities to Crisp Classes (Argmax)
When converting probability bands back to integer class IDs, wrap `classValues` in `ee.List(classValues)` for `.remap()`:

```javascript
var arr = probsImage.select(classBands).toArray();
var maxIdx = arr.arrayArgmax().arrayGet([0]);
var seq = ee.List.sequence(0, classBands.length - 1);
var crispMap = maxIdx.remap(seq, ee.List(sortedIds)).rename('classification').toUint8();
```

---

## 3. Server-Side Hyperparameter Grid Search

Never write nested client-side `for` loops calling `.getInfo()` to tune Random Forest. Map over `ee.List` grids server-side, return `ee.Feature(null, {...})` (null-geometry tabular features), flatten into an `ee.FeatureCollection`, and sort by metric:

```javascript
var grid = numTreesList.map(function(nTrees) {
  return vSplitList.map(function(vSplit) {
    nTrees = ee.Number(nTrees);
    vSplit = ee.Number(vSplit);

    var clf = ee.Classifier(ee.Algorithms.If(
      vSplit.gt(0),
      ee.Classifier.smileRandomForest({ numberOfTrees: nTrees, variablesPerSplit: vSplit, seed: 42 }),
      ee.Classifier.smileRandomForest({ numberOfTrees: nTrees, seed: 42 })
    ));

    var trained = clf.train({ features: trainPixels, classProperty: classProp, inputProperties: bands });
    var cm = testPixels.classify(trained).errorMatrix(classProp, 'classification');

    return ee.Feature(null, {
      numberOfTrees: nTrees,
      variablesPerSplit: vSplit,
      accuracy: cm.accuracy(),
      kappa: cm.kappa()
    });
  });
});

var resultsFC = ee.FeatureCollection(ee.List(grid).flatten());
var best = resultsFC.sort('accuracy', false).first();
```

---

## 4. SNIC Superpixels & `int32` Overflow Prevention

1. **Normalize input bands to `[0, 1]`** before `ee.Algorithms.Image.Segmentation.SNIC()` so Euclidean spectral distance is balanced across bands with different dynamic ranges (e.g., Red vs. NIR vs. NDVI).
2. **Set `neighborhoodSize`** (typically `>= 2 * size`, e.g., `64` or `128`) to prevent visible square seams between GEE internal computation tiles.
3. **Prevent `int32` clamping overflow on `clusters`**: Raw SNIC cluster IDs encode pixel coordinates and can exceed the signed 32-bit integer ceiling (`2,147,483,647`), silently clamping huge swaths of the map to a single ID. Hash via `toInt64()` first:
   ```javascript
   var rawClusters = snic.select('clusters').toInt64();
   var safeClusters = rawClusters.abs().mod(200000000).add(1).toInt32().rename('segment');
   ```
4. **Tiled SNIC exports with safe `ID_STRIDE`**: If exporting N spatial tiles, add `i * ID_STRIDE` (e.g., `300000000`) where `ID_STRIDE > maxTileId` and `(N - 1) * ID_STRIDE + maxTileId < 2,147,483,647`.
5. **Limit `maxSize` and unmask in `reduceConnectedComponents()`**: Keep `maxSize` reasonable (e.g., `256`–`1024`) to avoid worker memory overflows on giant connected segments. Segments exceeding `maxSize` are **masked out** by `reduceConnectedComponents()`, so always chain `.unmask(pixelFallbackImage)` to avoid nodata holes.
6. **Export segment rasters with `pyramidingPolicy: { '.default': 'sample' }`** (never `'mean'`).

---

## 5. Numerical Safety in Spatial Smoothing & Rules

- **Logit transform clamping**: Clamp probabilities to `[1e-6, 1 - 1e-6]` before computing `log(p / (1 - p))` so `0` or `1` never produce `±Infinity` or `NaN`.
- **Zero-variance guards**: In neighborhood variance calculations (e.g., empirical Bayes smoothing), unmask and replace zero variance (`localVar.unmask(1.0).where(localVar.eq(0), 1.0)`) before dividing.
- **Mask-safe rule refinement**: Prefer `.where(cond, newVal)` over arithmetic tricks (`img.multiply(cond.not()).add(...)`) so masked nodata pixels stay masked and logic remains readable.

---

## 6. Export Data Types, Pyramiding & COG Settings

| Product Type | Recommended Cast | Scale / Encoding | `pyramidingPolicy` |
|---|---|---|---|
| **Class probabilities** | `.multiply(10000).round().toUint16()` | `0..10000` (50% smaller than Float32) | `{ '.default': 'mean' }` |
| **Continuous covariates / indices** | `.toFloat()` | Native float | `{ '.default': 'mean' }` |
| **Thematic LULC classes** | `.toUint8()` (or `.toByte()`) | Integer class IDs (`1..N`) | `{ '.default': 'mode' }` |
| **SNIC segment IDs** | `.toInt32()` | Positive unique IDs `< 2.14e9` | `{ '.default': 'sample' }` |
| **CCDC arrays & circular phase bands** | Native array / float | Multi-dim array or `-π..π` phase | `{ '.default': 'sample' }` (or per-band `'nir_phase': 'sample'`) |

- Always specify `region`, `scale`, `crs`, and `maxPixels: 1e13` (for large extents) explicitly in `Export.image.*`.
- For `Export.image.toDrive()`, include `formatOptions: { cloudOptimized: true }` to emit Cloud-Optimized GeoTIFFs (COGs) ready for streaming reads in GDAL, QGIS, and `rasterio`. For very large extents, export by spatial tiles to avoid Google Drive's 2 GB auto-splitting and worker RAM throttling.
