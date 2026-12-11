#!/usr/bin/env python3
"""Verify Related Function symbols, @sec- cross-references, and @bib citations in luma-dr .qmd files."""

from __future__ import annotations

import argparse
import ast
import difflib
import os
import re
import subprocess
import sys
import warnings
from pathlib import Path

ENV_LUMA_STACK = "LUMA_STACK_PATH"
ENV_LUMA_DR = "LUMA_DR_PATH"
EXTERNAL_MODULES = {"ee", "pd", "np", "plt", "sns", "geemap", "sklearn", "spyndex", "gpd", "os", "sys", "json"}
QUARTO_PREFIXES = ("sec-", "fig-", "tbl-", "eq-", "lst-", "thm-", "lem-", "cor-", "prp-", "cnj-", "def-", "exm-", "exr-")


def resolve_dr_root(explicit: str | None) -> tuple[Path, str]:
    """Resolve luma-dr checkout via CLI flag -> LUMA_DR_PATH -> CWD -> ../luma-dr."""
    if explicit:
        return Path(explicit).expanduser().resolve(), "cli"

    env_val = os.environ.get(ENV_LUMA_DR, "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve(), f"env:{ENV_LUMA_DR}"

    cwd = Path.cwd().resolve()
    if (cwd / "_quarto.yml").is_file():
        return cwd, "auto"
    sibling = cwd.parent / "luma-dr"
    if (sibling / "_quarto.yml").is_file():
        return sibling.resolve(), "auto"
    return cwd, "cwd-fallback"


def resolve_luma_stack(explicit: str | None, dr_root: Path) -> tuple[Path | None, str]:
    """Resolve luma-stack checkout via CLI flag -> LUMA_STACK_PATH -> CWD -> sibling of dr_root/CWD."""
    if explicit:
        return Path(explicit).expanduser().resolve(), "cli"

    env_val = os.environ.get(ENV_LUMA_STACK, "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve(), f"env:{ENV_LUMA_STACK}"

    cwd = Path.cwd().resolve()
    candidates = [cwd, dr_root.parent / "luma-stack", cwd.parent / "luma-stack"]
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if (resolved / "src" / "luma_ge").is_dir():
            return resolved, "auto"

    return None, "missing"


def _index_stmts(
    stmts: list[ast.stmt], top_level: set[str], classes: dict[str, set[str]]
) -> None:
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            top_level.add(node.name)
        elif isinstance(node, ast.ClassDef):
            top_level.add(node.name)
            members = classes.setdefault(node.name, set())
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    members.add(item.name)
                elif isinstance(item, ast.Assign):
                    for target in item.targets:
                        if isinstance(target, ast.Name):
                            members.add(target.id)
                elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    members.add(item.target.id)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    top_level.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            top_level.add(node.target.id)
        elif isinstance(node, ast.If):
            _index_stmts(node.body, top_level, classes)
            _index_stmts(node.orelse, top_level, classes)
        elif isinstance(node, ast.Try):
            _index_stmts(node.body, top_level, classes)
            for handler in node.handlers:
                _index_stmts(handler.body, top_level, classes)
            _index_stmts(node.orelse, top_level, classes)
            _index_stmts(node.finalbody, top_level, classes)


def build_symbol_index(luma_ge_dir: Path) -> dict[str, dict[str, set[str] | dict[str, set[str]]]]:
    """Index modules -> top-level symbols and class members from src/luma_ge/*.py."""
    index: dict[str, dict[str, set[str] | dict[str, set[str]]]] = {}
    for py_file in sorted(luma_ge_dir.glob("*.py")):
        mod_name = py_file.stem
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue

        top_level: set[str] = set()
        classes: dict[str, set[str]] = {}
        _index_stmts(tree.body, top_level, classes)

        index[mod_name] = {"top": top_level, "classes": classes}
    return index


def collect_sec_anchors(dr_root: Path) -> set[str]:
    anchors: set[str] = set()
    pattern = re.compile(r"\{#((?:sec|fig|tbl|eq)-[^}\s]+)")
    for qmd in dr_root.rglob("*.qmd"):
        if "_book" in qmd.parts:
            continue
        text = qmd.read_text(encoding="utf-8", errors="replace")
        for m in pattern.finditer(text):
            anchors.add(m.group(1))
    return anchors


def collect_bib_keys(bib_path: Path) -> set[str]:
    if not bib_path.exists():
        return set()
    text = bib_path.read_text(encoding="utf-8", errors="replace")
    return set(re.findall(r"@\w+\s*\{\s*([^,\s]+)\s*,", text))


def extract_related_function_refs(qmd_text: str) -> list[tuple[int, str]]:
    """Extract backticked dotted symbol paths inside callout-tip Related Function blocks."""
    refs: list[tuple[int, str]] = []
    lines = qmd_text.splitlines()
    in_tip = False
    in_related = False
    tip_indent = 0

    for lineno, line in enumerate(lines, start=1):
        stripped = line.lstrip()
        indent = len(line) - len(stripped)

        if re.match(r"^:::\s*\{?\.?callout-tip", stripped):
            in_tip = True
            in_related = False
            tip_indent = indent
            continue
        if in_tip and stripped == ":::" and indent <= tip_indent:
            in_tip = False
            in_related = False
            continue
        if in_tip and re.match(r"^##\s+Related\s+Functions?\b", stripped, re.IGNORECASE):
            in_related = True
            continue
        if in_tip and in_related:
            for code in re.findall(r"`([^`]+)`", line):
                # Normalize `mod.Cls.method():` -> `mod.Cls.method`
                token = code.strip().rstrip(":").strip()
                token = re.sub(r"\([^)]*\)$", "", token).strip()
                if "." in token and re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", token):
                    refs.append((lineno, token))
    return refs


def check_symbol(token: str, index: dict) -> tuple[str, str]:
    parts = token.split(".")
    if parts[0] == "luma_ge":
        parts = parts[1:]
    mod = parts[0]
    if mod in EXTERNAL_MODULES:
        return "OK", ""
    if mod not in index:
        # Check if first part is actually a class in any module
        owners = [m for m, data in index.items() if mod in data["classes"]]
        if owners:
            return "WARN", f"Missing module prefix; `{mod}` lives in `{owners[0]}`"
        close = difflib.get_close_matches(mod, index.keys(), n=2, cutoff=0.7)
        hint = f" (did you mean `{close[0]}`?)" if close else ""
        return "ERROR", f"Unknown module `{mod}`{hint}"

    mod_data = index[mod]
    if len(parts) == 1:
        return "OK", ""

    sym = parts[1]
    if sym not in mod_data["top"]:
        # Check if sym is actually a method on one of the module's classes
        class_owners = [c for c, members in mod_data["classes"].items() if sym in members]
        if class_owners:
            return "ERROR", f"Symbol `{sym}` is a method on `{mod}.{class_owners[0]}` (did you mean `{mod}.{class_owners[0]}.{sym}`?)"
        close = difflib.get_close_matches(sym, mod_data["top"], n=2, cutoff=0.6)
        hint = f" (did you mean `{mod}.{close[0]}`?)" if close else ""
        return "ERROR", f"Symbol `{sym}` not found in `{mod}.py`{hint}"

    if len(parts) == 2:
        return "OK", ""

    member = parts[2]
    if sym not in mod_data["classes"]:
        return "ERROR", f"`{mod}.{sym}` is not a class, cannot access `.{member}`"

    members = mod_data["classes"][sym]
    if member not in members:
        close = difflib.get_close_matches(member, members, n=2, cutoff=0.6)
        hint = f" (did you mean `{mod}.{sym}.{close[0]}`?)" if close else ""
        return "ERROR", f"Member `{member}` not found on `{mod}.{sym}`{hint}"

    return "OK", ""


def extract_citations_and_xrefs(qmd_text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    xrefs: list[tuple[int, str]] = []
    bibs: list[tuple[int, str]] = []
    # Strip inline code and fenced blocks when looking for @refs
    in_fence = False
    for lineno, line in enumerate(qmd_text.splitlines(), start=1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        clean = re.sub(r"`[^`]*`", "", line)
        # Avoid matching email addresses or decorators preceded by word chars
        for m in re.finditer(r"(?<![A-Za-z0-9_])@([A-Za-z0-9_:-]+)", clean):
            key = m.group(1)
            if key.startswith(QUARTO_PREFIXES):
                xrefs.append((lineno, key))
            elif "_" in key or re.search(r"\d{4}", key):
                bibs.append((lineno, key))
    return xrefs, bibs


def get_changed_qmds(dr_root: Path) -> list[Path]:
    proc = subprocess.run(
        ["git", "-C", str(dr_root), "status", "--porcelain"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    paths: list[Path] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip().split(" -> ")[-1]
        if rel.endswith(".qmd"):
            p = dr_root / rel
            if p.exists():
                paths.append(p)
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify symbols, cross-refs, and citations in luma-dr .qmd files.")
    parser.add_argument("files", nargs="*", help=".qmd files to check")
    parser.add_argument("--changed", action="store_true", help="Check modified/untracked .qmd files in git status")
    parser.add_argument(
        "--dr-root",
        default=None,
        help=f"Path to luma-dr root (defaults to ${ENV_LUMA_DR}, current dir if _quarto.yml exists, or ../luma-dr)",
    )
    parser.add_argument(
        "--luma-stack",
        default=None,
        help=f"Path to luma-stack repo (defaults to ${ENV_LUMA_STACK}, current dir, or ../luma-stack)",
    )
    args = parser.parse_args()

    dr_root, dr_source = resolve_dr_root(args.dr_root)
    if dr_source != "cli":
        print(
            f"[Notice] Resolved luma-dr ({dr_source}): {dr_root} "
            f"— confirm this path with the user or pass --dr-root <path> / set {ENV_LUMA_DR}.",
            file=sys.stderr,
        )

    luma_stack_root, stack_source = resolve_luma_stack(args.luma_stack, dr_root)
    if luma_stack_root is None:
        print(
            f"Error: Could not auto-locate 'luma-stack' (checked current directory and '../luma-stack'). "
            f"Please confirm the repository path with the user and pass --luma-stack <path> (or set {ENV_LUMA_STACK}).",
            file=sys.stderr,
        )
        return 1
    if stack_source != "cli":
        print(
            f"[Notice] Resolved luma-stack ({stack_source}): {luma_stack_root} "
            f"— confirm this path with the user or pass --luma-stack <path> / set {ENV_LUMA_STACK}.",
            file=sys.stderr,
        )

    luma_ge_dir = luma_stack_root / "src" / "luma_ge"
    if not luma_ge_dir.exists():
        print(f"Error: {luma_ge_dir} not found.", file=sys.stderr)
        return 1

    targets: list[Path] = []
    if args.changed:
        targets.extend(get_changed_qmds(dr_root))
    for f in args.files:
        p = Path(f)
        targets.append(p if p.is_absolute() else (dr_root / p))

    if not targets:
        print("No .qmd files specified (pass file paths or --changed).")
        return 0

    symbol_index = build_symbol_index(luma_ge_dir)
    sec_anchors = collect_sec_anchors(dr_root)
    bib_keys = collect_bib_keys(dr_root / "references.bib")

    errors = 0
    warnings = 0

    for qmd in targets:
        if not qmd.exists():
            print(f"[ERROR] File not found: {qmd}")
            errors += 1
            continue
        text = qmd.read_text(encoding="utf-8", errors="replace")
        rel_qmd = qmd.relative_to(dr_root) if qmd.is_relative_to(dr_root) else qmd
        print(f"=== {rel_qmd} ===")

        file_issues = 0
        for lineno, token in extract_related_function_refs(text):
            status, msg = check_symbol(token, symbol_index)
            if status == "ERROR":
                print(f"  [ERROR] L{lineno} `{token}`: {msg}")
                errors += 1
                file_issues += 1
            elif status == "WARN":
                print(f"  [WARN]  L{lineno} `{token}`: {msg}")
                warnings += 1
                file_issues += 1

        xrefs, bibs = extract_citations_and_xrefs(text)
        for lineno, key in xrefs:
            if key not in sec_anchors:
                print(f"  [ERROR] L{lineno} `@{key}`: anchor `#{key}` not found in any .qmd")
                errors += 1
                file_issues += 1
        for lineno, key in bibs:
            if key not in bib_keys:
                print(f"  [ERROR] L{lineno} `@{key}`: citation key not found in references.bib")
                errors += 1
                file_issues += 1

        if file_issues == 0:
            print("  OK (all Related Function symbols, @sec- anchors, and @bib citations resolved)")

    print(f"\nSummary: {errors} error(s), {warnings} warning(s).")
    return 1 if errors > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
