---
name: gee-javascript-guidelines
description: Coding best practices, idioms, and Code Editor constraints for Google Earth Engine (GEE) JavaScript development. Use this skill whenever writing, editing, reviewing, debugging, or refactoring GEE JavaScript (.js) scripts or modules—including ee.Image, ee.ImageCollection, ee.FeatureCollection, Landsat, Sentinel-2, SAR, CCDC temporal segmentation, SNIC segmentation, Random Forest classification, Map.addLayer, Export.image/table, ui.* apps, or require('users/...') / exports.* modules—even if the user does not explicitly ask for "best practices." Do not use for Python GEE scripts (use gee-python-guidelines instead).
---

# Google Earth Engine JavaScript Coding Guidelines

This skill equips you to write, review, and refactor **Google Earth Engine (GEE) JavaScript** that runs cleanly in the [GEE Code Editor](https://code.earthengine.google.com) without syntax errors, client/server mismatches, memory limit failures, or silent geospatial bugs.

---

## 1. The Code Editor Execution Constraint (Read First)

**GEE JavaScript can only be executed inside the Google Earth Engine Code Editor.** It relies on Code Editor globals (`ee`, `Map`, `Export`, `print`, `ui`, `Chart`, and Imports-panel variables like `geometry`) and a custom repository module loader (`require('users/<user>/<repo>:<path>')`) that do not exist in Node.js or standard browser runtimes.

Because you cannot execute `.js` GEE scripts locally:

1. **Never try to run GEE scripts with `node`, `npm`, `deno`, or `bun`**, and never install `@google/earthengine` to "test" a Code Editor script.
2. **Never use Node/ESM module syntax** (`import`/`export`, `module.exports`, `require('./local')`). Use Code Editor `exports.fn = ...` and `require('users/<user>/<repo>:<module>')`.
3. **Verify statically before handing off**: Since errors only surface when the user clicks **Run** in the Code Editor, perform a deliberate static audit before finishing (see the [Static Verification Checklist](#8-static-verification--code-editor-handoff)).
4. **Make Code Editor prerequisites explicit**: If a script expects drawn Imports (`geometry`, `roi`), external assets, or `require('users/...')` paths, declare them clearly at the top (or provide a fallback/config toggle) and remind the user that `Export.*` calls only *register* tasks—they must click **Run** in the **Tasks** tab.

---

## 2. Strict ES5 JavaScript Syntax

The GEE Code Editor parses scripts with an **ECMAScript 5 (ES5)** engine. Modern ES6+ syntax causes parse errors or editor lint failures.

| Avoid (ES6+) | Use Instead (ES5) |
|---|---|
| `const x = 1; let y = 2;` | `var x = 1; var y = 2;` |
| `(img) => img.select('B4')` | `function(img) { return img.select('B4'); }` |
| `` `Year: ${yr}` `` | `'Year: ' + yr` |
| `function f(a, b = 10)` | `function f(a, b) { b = (b !== undefined) ? b : 10; }` |
| `var {a, b} = obj;` | `var a = obj.a; var b = obj.b;` |
| `[...arr1, ...arr2]` | `arr1.concat(arr2)` |
| `obj?.prop ?? 'default'` | `(obj && obj.prop !== undefined) ? obj.prop : 'default'` |

Use `!== undefined` (not `||`) for defaults whenever `0` or `false` is a valid argument—e.g. `seed = (seed !== undefined) ? seed : 0;`, because `0 || 42` silently overrides `0`.

---

## 3. Client vs. Server Separation

Everything starting with `ee.` is a **server-side proxy object** representing a lazy computation graph on Google's servers. Native JS values (`Number`, `String`, `Array`, `Object`, `Date`), `Map`, `ui`, and `Export` configuration objects are **client-side** and run in the browser.

### Why mixing them breaks
Client-side control flow (`for`, `while`, `if (eeBool)`, `+`, `>`, `<`) cannot inspect server-side proxy objects. Mixing them either throws an immediate type error or silently builds broken graphs.

- **Iteration**: Never loop over an `ee.ImageCollection`, `ee.FeatureCollection`, or `ee.List` with a JS `for` loop. Use `.map()` (parallel, stateless) or `.iterate()` (only when strictly sequential).
  - *Exception*: Client-side loops (`targetYears.forEach(...)`, `tileList.forEach(...)`) are completely fine over small **client-side JS arrays** (e.g., 2–5 years or export tiles, or building `ui.*` widgets), because they simply assemble the server graph or register `Export` tasks.
- **Conditionals**:
  - Never test an `ee.Boolean` in a JS `if (...)` or ternary `cond ? a : b`—an `ee.Boolean` is a truthy JS object, so the true branch *always* executes silently (e.g., `img.bandNames().contains('b') ? ... : ...` is a classic silent bug).
  - For **pixel-level** branching on images, prefer `.where(condition, replacement)` and `.updateMask(mask)`—never `ee.Algorithms.If` inside pixel math.
  - For **object-level** branching inside `.map()` (e.g., choosing a classifier config based on an `ee.Number`), use `ee.Algorithms.If(cond, trueVal, falseVal)` and **cast the return value** (e.g., `ee.Classifier(...)`, `ee.Image(...)`, `ee.Number(...)`) because `If` returns an untyped `ee.ComputedObject`.
- **Explicit casting inside `.map()`**: Elements passed into `ee.List.map(function(el) { ... })` arrive as untyped `ee.ComputedObject`. Cast them immediately (`el = ee.Number(el)` or `ee.String(el)`).
- **Avoid `.getInfo()`**: `.getInfo()` synchronously blocks the browser and triggers immediate computation.
  - Use `print(eeObject)` for inspection—it evaluates asynchronously in the Console without freezing the UI.
  - Use `.evaluate(function(val, err) { ... })` when a `ui.*` app needs a server value asynchronously.
  - Never put `.getInfo()` inside `print('Count: ' + ic.size().getInfo())`—write `print('Count:', ic.size())` instead.

---

## 4. Modularity & Configuration (`require` / `exports`)

For anything beyond a one-off exploratory script, avoid duplicating class schemas, asset IDs, band mappings, or export boilerplate across scripts:

- **Centralize project constants in a `config` module** (`AOI_ASSET`, `DEFAULT_CRS`, `SCALE`, `CLASS_SCHEMA`, `CLASS_PALETTE`, tile asset IDs, and `toAsset`/`toDrive` wrappers) and import via `var cfg = require('users/<user>/<repo>:config');`.
- **Export functions with `exports.<name> = function(...) { ... };`** and document parameters with JSDoc comments (`@param`, `@returns`) so callers know expected types, units, and reflectance scales.
- **Keep `require()` paths explicit** at the top of the script. Remember that Code Editor `require()` paths are absolute repository paths (`users/<user>/<repo>:<path>`), not relative filesystem paths.

For detailed Code Editor API patterns (`Map`, `Export`, `ui`, `Chart`, module design), read [references/code-editor-and-api.md](references/code-editor-and-api.md).

---

## 5. Performance, Memory & EECU Optimization

Interactive Code Editor runs have strict memory and ~5-minute timeout limits; batch exports (`Export.*`) have much larger budgets. Design scripts to minimize wasted computation:

1. **Filter before mapping**: Always apply `.filterBounds(aoi)` and `.filterDate(start, end)` *before* `.map()` or `.linkCollection()`.
2. **Avoid unnecessary `.clip()`**: Clipping early forces geometry rasterization on every intermediate tile and hurts caching. Use `.filterBounds(aoi)` for collections and defer `.clip(aoi)` to final visualization (`Map.addLayer`) or export.
3. **Avoid `.reproject()` in intermediate steps**: Earth Engine automatically handles scale and projection lazily from the output (Map zoom level or `Export` `crs`/`scale`). Forcing `.reproject()` breaks the pyramid and triggers `User memory limit exceeded`.
   - *When allowed*: Only when an algorithm requires a fixed pixel grid (e.g., visual inspection of 1-pixel SNIC boundaries at a specific scale) or when explicitly documenting why native grid alignment is required. For exports, always pass `crs` and `scale` to `Export.image.*` instead.
4. **Hoist invariant computation outside `.map()`**: Precompute static layers (DEM slope/aspect, masks, constants) once outside `collection.map()`, and compute expensive reconstructions (like CCDC synthetic stacks) **once per season** rather than re-evaluating them per index.
5. **Preserve `system:time_start` in `.map()`**: Any image math (`select`, `multiply`, `updateMask`) strips image properties. Always chain `.copyProperties(img, ['system:time_start'])` on time-series collections (CCDC, compositing, charts).
6. **Tune `tileScale`, combine reducers, and drop geometries**: In `sampleRegions()`, `reduceRegion()`, and `reduceRegions()`, increase `tileScale` (4, 8, or 16) when hitting memory limits, combine reducers (`mean().combine({reducer2: variance(), sharedInputs: true})`) to halve passes, set `bestEffort: true` for exploratory stats, and set `geometries: false` when extracting tabular ML samples.
7. **Stage heavy pipelines with `Export.image.toAsset()`**: Break multi-stage workflows (e.g., CCDC fitting → feature/RF inference → SNIC OBIA) into intermediate Asset exports. For national/large extents, split into spatial tiles to avoid memory ceilings.

---

## 6. Domain Patterns: Sensors, CCDC, ML & OBIA

Read the relevant reference file when working on these domains:

- **Optical, SAR & CCDC pipelines** → [references/sensor-preprocessing-and-ccdc.md](references/sensor-preprocessing-and-ccdc.md)
  - Landsat 5/7/8/9 Collection 2 Level-2 (`0.0000275 * DN - 0.2`, `QA_PIXEL` bitmasking + `QA_RADSAT.eq(0)`, TM/ETM+ vs OLI band harmonization).
  - Sentinel-2 L2A Harmonized + **Cloud Score+** (`GOOGLE/CLOUD_SCORE_PLUS/V1/S2_HARMONIZED` via `.linkCollection()`, replacing legacy `QA60`).
  - SAR ARD optimization (linear-power filtering, `max(1e-10)` before `log10()`, post-composite speckle filtering) and GLCM integer casting (`.toInt32()`).
  - CCDC array safety (`arrayLength(0).gt(0)` before `arrayArgmax`/`arrayGet`, RE2 case-insensitive `(?i)^band_coefs$`, trend clamping, `lambda` scaling).
- **Classification, SNIC OBIA & Exports** → [references/ml-obia-and-exports.md](references/ml-obia-and-exports.md)
  - Stratified train/test splits (`randomColumn` + `sampleRegions` with `geometries: false`, `tileScale: 16`).
  - `ee.Classifier.smileRandomForest` in `MULTIPROBABILITY` mode + ascending-ID `.arrayFlatten([classBands])`.
  - Pure server-side hyperparameter grid search (`ee.List.map` → `ee.Feature(null, ...)` → `.flatten()`).
  - SNIC normalization (`[0, 1]`), `neighborhoodSize` seam prevention, and `int64`→`int32` modulo/stride hashing to prevent 32-bit clamping overflow (`2,147,483,647`).
  - Export data types, **pyramiding policies** (`mean` for continuous/probabilities, `mode` for thematic classes, `sample` for CCDC arrays and segment IDs), and Cloud-Optimized GeoTIFFs (`formatOptions: { cloudOptimized: true }`).

---

## 7. Common Pitfalls at a Glance

- **Wrong `pyramidingPolicy` on export**: Using `'mean'` on categorical LULC maps creates fake intermediate class IDs at coarse zoom levels; using `'sample'` on continuous probabilities degrades multi-scale aggregation. Match policy to data type (`mode` = classes, `mean` = continuous, `sample` = IDs/arrays).
- **Silent `int32` overflow on SNIC cluster IDs**: Raw SNIC `clusters` values can exceed `2,147,483,647` across large extents and clamp to a single value. Cast to `toInt64()`, hash with `.abs().mod(200000000).add(1).toInt32()`, and use a safe tile `ID_STRIDE` if tiling.
- **Forgetting `toInt32()` before `glcmTexture()`**: `glcmTexture()` rejects float images; scale reflectance (e.g., `* 1000`) and cast to integer first.
- **Unclamped `log()` / division by zero**: Always clamp probabilities (`clamp(1e-6, 1 - 1e-6)`) before logit transforms and floor linear SAR power (`max(1e-10)`) before `log10()`.
- **Map layers overwhelming the browser**: Pass `false` as the 4th argument to `Map.addLayer(img, vis, name, false)` for secondary/diagnostic layers so only key layers render on click of **Run**.

---

## 8. Static Verification & Code Editor Handoff

Because you cannot execute GEE JS locally, run through this checklist before finalizing any script or edit:

1. **ES5 Syntax Audit**: Confirm zero `const`, `let`, `=>`, template literals, destructuring, default params, spread operators, or ESM `import`/`export`.
2. **Client/Server Audit**: Confirm zero JS loops over `ee.*` collections/lists, zero `if` statements on `ee.*` booleans, zero blocking `.getInfo()` calls in loops or `print()`, and proper casting inside `.map()` / `ee.Algorithms.If()`.
3. **Metadata & Band Consistency**: Confirm `.copyProperties(img, ['system:time_start'])` on mapped collections, consistent band names across sensors/modules, and matching sorted class IDs for `MULTIPROBABILITY` `.arrayFlatten()`.
4. **Scale, CRS & Export Safety**: Confirm explicit `region`, `scale`, `crs`, `maxPixels` (`1e13` for large exports), appropriate data casting (`toUint8` / `toUint16` / `toInt32` / `toFloat`), and matching `pyramidingPolicy` / `cloudOptimized: true`.
5. **Code Editor Handoff Note**: In your response to the user, briefly list:
   - Required Code Editor Imports or asset paths to configure (e.g., `geometry`, `MODULE_ROOT`, asset IDs).
   - How to sanity-check on a small AOI first (e.g., inspect `print()` metadata and toggled `Map.addLayer` layers).
   - Which tasks will appear in the **Tasks** tab to run manually.
