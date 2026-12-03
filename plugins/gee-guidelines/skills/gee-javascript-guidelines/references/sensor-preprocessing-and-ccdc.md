# Sensor Preprocessing, Multi-Sensor Features & CCDC Patterns

Proven GEE JavaScript idioms for Landsat Collection 2, Sentinel-2 Cloud Score+, SAR ARD, GLCM texture, and CCDC temporal segmentation.

## Table of Contents
1. [Landsat 5/7/8/9 Collection 2 Level-2](#1-landsat-5789-collection-2-level-2)
2. [Sentinel-2 Harmonized + Cloud Score+](#2-sentinel-2-harmonized--cloud-score)
3. [SAR Backscatter (Sentinel-1 & ALOS PALSAR) & GLCM](#3-sar-backscatter-sentinel-1--alos-palsar--glcm)
4. [CCDC Temporal Segmentation & Array Operations](#4-ccdc-temporal-segmentation--array-operations)

---

## 1. Landsat 5/7/8/9 Collection 2 Level-2

Always use **Collection 2 Level-2** (`LANDSAT/LT05|LE07|LC08|LC09/C02/T1_L2`) — Collection 1 is deprecated/removed.

### Key Rules
- **Exact C2 SR scaling**: `reflectance = DN * 0.0000275 - 0.2`. Multiply by `10000` only if feeding CCDC with default `lambda: 20`; keep `0..1` float for direct indices/compositing.
- **Bitwise `QA_PIXEL` masking + `QA_RADSAT`**:
  - Bit 0 (`1`): Fill / SLC-off
  - Bit 1 (`1 << 1`): Dilated cloud
  - Bit 2 (`1 << 2`): Cirrus (OLI/OLI-2)
  - Bit 3 (`1 << 3`): Cloud
  - Bit 4 (`1 << 4`): Cloud shadow
  - Bit 5 (`1 << 5`): Snow
  - `QA_RADSAT.eq(0)`: Reject radiometrically saturated pixels.
- **Band harmonization before `.merge()`**: Landsat 5/7 (TM/ETM+) use `['SR_B1','SR_B2','SR_B3','SR_B4','SR_B5','SR_B7']`, whereas Landsat 8/9 (OLI) use `['SR_B2','SR_B3','SR_B4','SR_B5','SR_B6','SR_B7']`. Rename both to a unified lowercase schema `['blue','green','red','nir','swir1','swir2']` before merging.
- **Preserve timestamps**: Always end the mapped function with `.copyProperties(img, ['system:time_start'])`.

```javascript
function maskAndScaleLandsat(img, sourceBands, scaleFactor) {
  var qa = img.select('QA_PIXEL');
  var mask = qa.bitwiseAnd(1).eq(0)          // Fill / SLC-off
    .and(qa.bitwiseAnd(1 << 1).eq(0))        // Dilated cloud
    .and(qa.bitwiseAnd(1 << 2).eq(0))        // Cirrus
    .and(qa.bitwiseAnd(1 << 3).eq(0))        // Cloud
    .and(qa.bitwiseAnd(1 << 4).eq(0))        // Cloud shadow
    .and(qa.bitwiseAnd(1 << 5).eq(0))        // Snow
    .and(img.select('QA_RADSAT').eq(0));     // Saturated

  var sr = img.select(sourceBands, ['blue', 'green', 'red', 'nir', 'swir1', 'swir2'])
    .multiply(0.0000275)
    .subtract(0.2)
    .multiply(scaleFactor);

  return sr.updateMask(mask)
    .copyProperties(img, ['system:time_start']);
}
```

---

## 2. Sentinel-2 Harmonized + Cloud Score+

- Always use `COPERNICUS/S2_SR_HARMONIZED` (not `COPERNICUS/S2_SR`, which has a baseline processing offset after Jan 2022).
- Prefer **Cloud Score+** (`GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED`) linked via `.linkCollection()` over legacy `QA60` or `SCL` alone—it handles thin clouds and shadows far more reliably.
- Typical clear-sky threshold: `cs_cdf >= 0.60` (range `0.50`–`0.65`).
- Filter **both** collections by `.filterBounds(roi).filterDate(startDate, endDate)` before calling `.linkCollection()`.
- **Monthly composites & empty-month guard**: When building monthly composites with `ee.List.sequence(...)`, attach `.set('n', monthlyCol.size())` and filter out empty months with `.filter(ee.Filter.gt('n', 0))` so zero-band images don't break CCDC or `.select()`.
- **Cross-year seasonal wrap-around** (e.g. Dec–Apr wet season where `startMonth > endMonth`): Start the date window in `year - 1` and chain `.filter(ee.Filter.calendarRange(startMonth, endMonth, 'month'))`.

```javascript
var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(roi)
  .filterDate(startDate, endDate);

var csPlus = ee.ImageCollection('GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED')
  .filterBounds(roi)
  .filterDate(startDate, endDate);

var cleanS2 = s2.linkCollection(csPlus, ['cs_cdf']).map(function(img) {
  var mask = img.select('cs_cdf').gte(0.60);
  var bands = img.select(
    ['B2', 'B3', 'B4', 'B8', 'B11', 'B12'],
    ['blue', 'green', 'red', 'nir', 'swir1', 'swir2']
  ).divide(10000); // Omit divide(10000) if keeping 0..10000 scale for CCDC
  return bands.updateMask(mask).copyProperties(img, ['system:time_start']);
});
```

---

## 3. SAR Backscatter (Sentinel-1 & ALOS PALSAR) & GLCM

### SAR Performance & Numerical Safety
- **Perform speckle filtering and terrain flattening in linear power, then convert to dB** at the end:
  ```javascript
  // Floor linear power to avoid log10(0) -> -Infinity / NaN
  var db = linearImg.max(1e-10).log10().multiply(10.0);
  ```
- **Hoist DEM/slope/aspect outside `collection.map()`**: Terrain derivatives are time-invariant; computing them once outside the map avoids redundant per-scene rasterization (5–10x speedup).
- **Avoid forced 10 m `.reproject()` inside SAR `collection.map()`** and estimate coarse scene metadata (like look azimuth from the 20 km `angle` band) at `scale: 5000` instead of `1000`.
- **Prefer post-composite speckle filtering** on seasonal medians over per-scene O(N²) multi-temporal archive queries when building classification feature stacks.
- **ALOS PALSAR / PALSAR-2 conversion**: `gamma0_lin = DN^2 * 10^(-8.3)` (`Math.pow(10, -8.3)`), then `10 * log10(max(gamma0_lin, 1e-10))`.

### GLCM Texture (`glcmTexture`)
- `ee.Image.glcmTexture()` **requires integer pixel values**. Passing `0..1` float reflectance throws an error or collapses all values to `0` and `1`.
- Scale reflectance (e.g., `* 1000`) and cast with `.toInt32()` before calling `.glcmTexture({ size: 1 })`, then immediately `.select()` only the needed texture bands (e.g., `['B8_contrast', 'B8_ent', 'B8_asm', 'B8_idm']`) instead of keeping all 18 generated GLCM bands.

---

## 4. CCDC Temporal Segmentation & Array Operations

CCDC (`ee.Algorithms.TemporalSegmentation.Ccdc`) outputs **array-valued bands** (`tStart`, `tEnd`, `<band>_coefs`, etc.) where each pixel can have 0, 1, or N temporal segments.

### Critical CCDC Rules
1. **Match `lambda` to reflectance scale**: Default `lambda: 20` assumes reflectance scaled to `0..10000`. If your input collection is `0..1` float, pass `lambda: 0.002` (or `20 / 10000`), otherwise LASSO will zero out almost all harmonic terms.
2. **Guard against 0-length arrays before indexing**: Pixels with no fitted CCDC segment have an empty 0-length array. Calling `arrayArgmax()` or `arrayGet([0])` on empty arrays crashes with an out-of-bounds error. Always mask first:
   ```javascript
   var rawTs = ccdc.select('tStart');
   var hasSeg = rawTs.arrayLength(0).gt(0);
   var tS = rawTs.updateMask(hasSeg);
   var tE = ccdc.select('tEnd').updateMask(hasSeg);
   ```
3. **Case-insensitive coefficient selection with RE2 regex**: Custom CCDC runs often use lowercase (`nir_coefs`), while `GOOGLE/GLOBAL_CCDC/V1` uses uppercase (`NIR_coefs`). Select safely with:
   ```javascript
   var coefs = ccdc.select('(?i)^' + band + '_coefs$');
   ```
4. **Clamp linear trend term `tc` to `[tStart, tEnd]`** when reconstructing synthetic reflectance slightly outside a segment (nearest-segment fallback), while keeping the harmonic terms (`cos`/`sin`) at the exact target date `t`. This prevents runaway linear extrapolation while preserving the target season's phenology.
5. **Single reconstruction pass per season**: Build `synthWet` and `synthDry` **once**, then derive all spectral indices, phenological deltas (`wet - dry`), and GLCM texture from those two images rather than re-slicing CCDC arrays per index.
6. **Hole repair with unnormalized kernels**: When counting valid neighbors in a 3×3 window to fill isolated masked pixels, set `normalize: false` on `ee.Kernel.square` and `.unweighted()` on `ee.Reducer.sum()` so counts are integers in `[0..8]` rather than fractions in `[0..1]`:
   ```javascript
   var kernel = ee.Kernel.square({ radius: 1, units: 'pixels', normalize: false });
   var nValid = img.select(0).mask().reduceNeighborhood({
     reducer: ee.Reducer.sum().unweighted(),
     kernel: kernel
   });
   var filled = img.unmask(img.focalMedian(1, 'square', 'pixels').updateMask(nValid.gte(5)));
   ```
7. **Export CCDC assets with `pyramidingPolicy: { '.default': 'sample' }`**: Array-valued CCDC images cannot be averaged across pyramid levels; `'mean'` fails or corrupts coefficients.
