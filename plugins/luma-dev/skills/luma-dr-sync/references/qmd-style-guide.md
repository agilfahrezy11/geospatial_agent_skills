# Luma Development Reference (`.qmd`) Style Guide

Follow the structure and conventions used across `01_data_acquisition.qmd`–`07_accuracy.qmd`.

## Chapter Skeleton

```markdown
# <Module Title> {#sec-module-N}

# Module Overview {.unnumbered}

Concise summary of the module's purpose, key algorithms/datasets, and what it passes to downstream modules.

# Input {.unnumbered}

| Name of Input | Input Type | Details |
|---|---|---|
| <Input name> | User's input | <Format, options, defaults> |
| <System input> | System's input | <Source dataset or built-in config> |
| <Upstream output> | Input from Other Modules | Output from @sec-module-X |

# Output {.unnumbered}

1. <Primary output>.
2. <Secondary output>.

# Process {.unnumbered}

## <Step Name> {#sec-step-slug}

### <Sub-step Name> {#sec-substep-slug}

1. <Clear description of system behavior, logic, defaults, and constraints.>

   ::: callout-tip
   ## Related Function

   `module_name.ClassName.method_name()`: <Concise description of what it computes/returns>.
   :::

   ::: callout-important
   ## Error Handling Notification

   <Condition under which an error/exception is raised and what is communicated.>
   :::

# References {.unnumbered}
```

## Conventions & Rules

1. **Title & Section IDs**:
   - Module titles use `# <Title> {#sec-module-N}`.
   - `Module Overview`, `Input`, `Output`, and `Process` always carry `{.unnumbered}`.
   - Step (`##`) and sub-step (`###`) headings get `{#sec-...}` anchors when referenced from other sections or chapters (`@sec-...`).

2. **Step, Sub-step, and Input Table Boundaries** (per `writing_guidelines.qmd`):
   - Start a new `## Step` when ownership shifts, a new input set is consumed, or an intermediate output is produced for later logic.
   - Start a new `### Sub-step` for atomic actions within a step. Add any new conceptual inputs/outputs introduced by new steps to `# Input` / `# Output` using the chapter's plain-language table style (describe the data/parameter conceptually rather than dumping raw Python variable names unless the chapter already documents programmatic configs).
   - If a UI sub-step has no backend logic, note: `This sub-step does not involve any operations within the Luma Geospatial Engine.`
   - When referencing another module, use `@sec-module-N` if that chapter's anchor is active in `_quarto.yml` (and use plain text like `Module 8` if the target module is still a placeholder or not yet linked in `_quarto.yml`).

3. **Callout Blocks**:
   - `::: callout-tip` with `## Related Function` (or `## Related Functions`):
     - Format entries as `` `module.Class.method()`: description `` or `` `module.function()`: description `` (matching the module filename under `src/luma_ge/`, e.g., `predictor.RFEGEE.validate_inputs()`).
     - Verify exact spelling, capitalization, and class ownership directly in `luma-stack/src/luma_ge/`.
   - `::: callout-important` with `## Error Handling Notification`: document explicit validation failures, raised `ValueError`/`RuntimeError` conditions, and prerequisite guards.
   - `::: callout-note` with `## Success Notification`: document success states/feedback when relevant.
   - `::: callout-caution` with `## Feature Note` or `## Under development`: note hard-coded limitations, size limits, or WIP constraints.

4. **Tone & Clarity**:
   - Write in clear, accessible English suitable for both remote sensing scientists and software engineers.
   - Explain *what* a method or parameter does and *why* it matters (e.g., memory caps, sensor differences, default fallbacks) without pasting raw Python code blocks unless explaining a formula or exact config structure.

5. **Citations & `references.bib` (Per-Page References)**:
   - Cite papers, libraries, or global datasets using Quarto citations (`[@author_keyword_year]` or `@author_keyword_year`).
   - Add corresponding BibTeX entries to `references.bib` using the existing key convention (`lastname_firstword_year`, e.g., `montero_standardized_2023`, `mullissa_sentinel_2021`). Check `references.bib` first to avoid duplicate keys.
   - Because `luma-dr` renders references per chapter rather than in a standalone `references.qmd`, ensure any chapter containing `@key` citations ends with `# References {.unnumbered}` as its final heading.
