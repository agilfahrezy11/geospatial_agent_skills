# Code Editor Runtime, API Idioms & Static Verification

Detailed reference for the Google Earth Engine JavaScript Code Editor (`https://code.earthengine.google.com`) and its official API namespaces (`ee`, `Map`, `Export`, `ui`, `Chart`).

## Table of Contents
1. [Code Editor Environment & Globals](#1-code-editor-environment--globals)
2. [Module System (`require` and `exports`)](#2-module-system-require-and-exports)
3. [Visualization (`Map` and `ui`)](#3-visualization-map-and-ui)
4. [Batch Tasks (`Export`)](#4-batch-tasks-export)
5. [Static Verification Patterns](#5-static-verification-patterns)

---

## 1. Code Editor Environment & Globals

When a script runs in the Code Editor, GEE injects several global namespaces and any user-defined **Imports** (geometries drawn with the map tools, imported assets, or tables) above line 1 of the script:

- **`ee`**: Server-side Earth Engine API (`ee.Image`, `ee.ImageCollection`, `ee.Feature`, `ee.FeatureCollection`, `ee.Geometry`, `ee.List`, `ee.Dictionary`, `ee.Number`, `ee.String`, `ee.Date`, `ee.Filter`, `ee.Reducer`, `ee.Kernel`, `ee.Classifier`, `ee.Algorithms`, `ee.Terrain`).
- **`Map`**: Default global `ui.Map` instance representing the interactive map canvas.
- **`Export`**: Batch task registration (`Export.image.*`, `Export.table.*`, `Export.video.*`, `Export.map.*`).
- **`print(...)`**: Asynchronous Console logger that renders client values, `ee.*` server objects (computed lazily), and `ui.*` widgets.
- **`ui`**: Client-side widget and charting namespace (`ui.Panel`, `ui.Label`, `ui.Button`, `ui.Select`, `ui.Slider`, `ui.Map`, `ui.Chart.*`).
- **Imports variables** (e.g., `geometry`, `roi`, `table`): Exist only if the user defined them in the Code Editor's Imports header.

### Handling Implicit Imports Safely
If a script can be run with either a drawn Code Editor `geometry` or an asset AOI, handle it cleanly via a helper or top-level config variable rather than letting `geometry` throw `ReferenceError`:

```javascript
// Top-level configuration pattern
var USER_AOI = null; // Replace with `geometry` (from Imports) or an ee.Geometry
var aoi = cfg.getAOI(USER_AOI);

// Inside config.js
exports.getAOI = function(aoiInput) {
  if (!aoiInput) {
    return ee.FeatureCollection(exports.AOI_ASSET).geometry();
  }
  if (typeof aoiInput === 'string') {
    return ee.FeatureCollection(aoiInput).geometry();
  }
  if (aoiInput instanceof ee.FeatureCollection) {
    return aoiInput.geometry();
  }
  return aoiInput; // Assumed ee.Geometry
};
```

---

## 2. Module System (`require` and `exports`)

The Code Editor uses a repository-based module loader:

```javascript
// Defining a module (e.g. users/username/repo:utils/helpers)
function internalHelper(x) {
  return ee.Number(x).multiply(2);
}

exports.DEFAULT_SCALE = 20;

exports.scaleImage = function(img, factor) {
  factor = (factor !== undefined) ? factor : 10000;
  return img.divide(factor).copyProperties(img, ['system:time_start']);
};
```

```javascript
// Importing modules in a pipeline script
var MODULE_ROOT = 'users/username/repo:';
var cfg     = require(MODULE_ROOT + 'config');
var helpers = require(MODULE_ROOT + 'utils/helpers');
```

### Rules for GEE Modules
- **Attach public API to `exports.<name>`** — do **not** reassign `module.exports = ...` (unsupported in Code Editor).
- **Avoid side effects at module load time**: Modules should not call `Map.addLayer()`, `Map.centerObject()`, or `Export.*` at top level, because `require()` executes the file immediately.
- **Avoid global state**: Pass `aoi`, `scale`, `crs`, and options explicitly into exported functions so modules remain reusable across projects and sensors.
- **Use an `options` object for 4+ parameters**:
  ```javascript
  exports.runPipeline = function(image, aoi, options) {
    options = options || {};
    var scale = (options.scale !== undefined) ? options.scale : 20;
    var fillHoles = (options.fillHoles !== undefined) ? options.fillHoles : true;
    // ...
  };
  ```
- **Avoid `Object.assign()` or spread `{...options}`** (ES6); copy keys with `Object.keys(src).forEach(function(k) { dst[k] = src[k]; });` when merging option objects.

---

## 3. Visualization (`Map` and `ui`)

### `Map.addLayer` Best Practices
```javascript
Map.centerObject(aoi, 10);

// Primary layer visible by default (shown = true)
Map.addLayer(
  lulcMap.clip(aoi),
  { min: 1, max: 18, palette: cfg.CLASS_PALETTE },
  'Classified LULC 2025',
  true
);

// Heavy diagnostic layers hidden by default (shown = false)
// Prevents Code Editor from computing 6 heavy tile pyramids simultaneously on Run
Map.addLayer(
  confusionIndex.clip(aoi),
  { min: 0, max: 1, palette: ['#1A9641', '#FFFFBF', '#D7191C'] },
  'Confusion Index 2025',
  false
);
```

- Always set `shown = false` for intermediate/diagnostic layers so clicking **Run** stays responsive.
- Remember that `Map.addLayer` computes tiles at the **current map zoom level's scale**, not at the sensor's native scale! Zooming out on an uncached complex graph (like SNIC or CCDC) can compute at coarse scale and look completely different from the exported 10 m / 20 m / 30 m result.

### `ui` and `.evaluate()`
When building interactive Code Editor apps (`ui.Panel`, `ui.Button`, `Map.onClick`), never call `.getInfo()` inside click handlers—it freezes the browser tab. Use `.evaluate(callback)`:

```javascript
Map.onClick(function(coords) {
  var pt = ee.Geometry.Point([coords.lon, coords.lat]);
  var val = ndvi.reduceRegion({
    reducer: ee.Reducer.first(),
    geometry: pt,
    scale: 10
  }).get('NDVI');

  statusLabel.setValue('Computing...');
  val.evaluate(function(result, error) {
    if (error) {
      statusLabel.setValue('Error: ' + error);
      return;
    }
    statusLabel.setValue('NDVI: ' + (result !== null ? result.toFixed(3) : 'No data'));
  });
});
```

---

## 4. Batch Tasks (`Export`)

`Export.*` calls in Code Editor JavaScript **do not start execution automatically**. They populate the **Tasks** tab on the right side of the Code Editor; the user must click **Run** on each task.

- **Clean `description` strings**: `description` only accepts letters, digits, underscores, and hyphens (no spaces, slashes, or dots, max 100 chars).
- **Use execution toggles** at the top of pipeline scripts (`var EXPORT_TO_ASSET = false; var EXPORT_TO_DRIVE = true;`) so users can inspect map layers interactively without flooding the Tasks tab, then flip toggles when ready to export.
- **Avoid `Export` inside server-side `.map()`**: `Export` is a client-side function! To register multiple exports (e.g., per year or per spatial tile), iterate over a **client-side JS array** with `.forEach()`:

```javascript
var TARGET_YEARS = [2020, 2025];
TARGET_YEARS.forEach(function(yr) {
  var img = buildYearProduct(yr);
  Export.image.toDrive({
    image: img.clip(aoi),
    description: 'LULC_S2_' + yr,
    folder: 'GEE_Exports',
    fileNamePrefix: 'LULC_S2_' + yr,
    region: aoi,
    scale: 20,
    crs: 'EPSG:32751',
    maxPixels: 1e13,
    formatOptions: { cloudOptimized: true }
  });
});
```

---

## 5. Static Verification Patterns

When reviewing or writing GEE JS offline (outside Code Editor), systematically check for these failure modes:

1. **ES5 compliance**: Search for `\b(const|let)\b`, `=>`, backticks `` ` ``, `...`, `?.`, `??`, `import `, `export default`, `module.exports`.
2. **Server objects in client control flow**:
   - `for (...; i < eeObj.size(); ...)`
   - `if (eeImg.gt(0))` or `if (eeFeature.get('x') === 1)`
   - `eeNum + 1` or `'prefix_' + eeString` (use `eeNum.add(1)` and `ee.String('prefix_').cat(eeString)`).
3. **Untyped returns**: Results of `ee.Algorithms.If()`, `ee.Dictionary.get()`, `ee.Feature.get()`, `ee.List.get()`, and `.map()` callbacks must be wrapped in `ee.Number()`, `ee.String()`, `ee.Image()`, `ee.Feature()`, `ee.List()`, or `ee.Classifier()` before calling type-specific methods.
4. **Property loss**: Check every `collection.map(function(img) { ... })` to verify `.copyProperties(img, ['system:time_start'])` (or `img.propertyNames()`) is called if timestamps or metadata are needed downstream.
5. **Reference errors on shared helpers**: Verify that every helper function called inside a module is either defined in that same module or imported via `require(...)` (GEE modules have isolated scopes—private helpers in module A are not visible in module B).
