#!/usr/bin/env python3
"""Summarize code changes in luma-stack (src/luma_ge/) and map them to luma-dr chapters."""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

ENV_LUMA_STACK = "LUMA_STACK_PATH"


def resolve_luma_stack(explicit: str | None) -> tuple[Path | None, str]:
    """Resolve luma-stack checkout via CLI flag -> LUMA_STACK_PATH -> CWD -> ../luma-stack."""
    if explicit:
        return Path(explicit).expanduser().resolve(), "cli"

    env_val = os.environ.get(ENV_LUMA_STACK, "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve(), f"env:{ENV_LUMA_STACK}"

    cwd = Path.cwd().resolve()
    for candidate in (cwd, cwd.parent / "luma-stack"):
        if (candidate / "src" / "luma_ge").is_dir():
            return candidate.resolve(), "auto"

    return None, "missing"

MODULE_TO_CHAPTER: dict[str, str] = {
    "ee_config.py": "ee_init.qmd",
    "helpers.py": "helpers.qmd",
    "data_acquisition.py": "01_data_acquisition.qmd",
    "input_utils.py": "01_data_acquisition.qmd",
    "imagery_correction.py": "01_data_acquisition.qmd",
    "classification_scheme.py": "02_classification_scheme.qmd",
    "sample_data.py": "03_sample_data.qmd",
    "sample_data_quality.py": "04_sample_data_quality.qmd",
    "predictor.py": "05_predictor.qmd",
    "sar.py": "05_predictor.qmd",
    "classification.py": "06_classification.qmd",
    "accuracy.py": "07_accuracy.qmd",
    "post_classification.py": "09_multitemporal.qmd",
    "multitemporal.py": "09_multitemporal.qmd",
    "temporal_segmentation.py": "09_multitemporal.qmd / 01_data_acquisition.qmd",
    "__init__.py": "Relevant module chapter(s) (public re-exports)",
}


def run_git(repo: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def git_show(repo: Path, rev: str, rel_path: str) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), "show", f"{rev}:{rel_path}"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def format_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = []
    pos_args = node.args.posonlyargs + node.args.args
    n_pos = len(pos_args)
    n_def = len(node.args.defaults)
    for idx, arg in enumerate(pos_args):
        if arg.arg == "self":
            continue
        def_idx = idx - (n_pos - n_def)
        if def_idx >= 0:
            default_src = ast.unparse(node.args.defaults[def_idx])
            args.append(f"{arg.arg}={default_src}")
        else:
            args.append(arg.arg)
    if node.args.vararg:
        args.append(f"*{node.args.vararg.arg}")
    elif node.args.kwonlyargs:
        args.append("*")
    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        if default is not None:
            args.append(f"{arg.arg}={ast.unparse(default)}")
        else:
            args.append(arg.arg)
    if node.args.kwarg:
        args.append(f"**{node.args.kwarg.arg}")
    return f"({', '.join(args)})"


def _collect_block(
    stmts: list[ast.stmt], prefix: str, symbols: dict[str, dict[str, Any]]
) -> None:
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qname = f"{prefix}.{node.name}" if prefix else node.name
            kind = "method" if prefix and "." not in prefix else ("nested_func" if prefix else "function")
            symbols[qname] = {
                "kind": kind,
                "signature": format_signature(node),
                "dump": ast.dump(node),
            }
            _collect_block(node.body, qname, symbols)
        elif isinstance(node, ast.ClassDef):
            qname = f"{prefix}.{node.name}" if prefix else node.name
            symbols[qname] = {
                "kind": "class",
                "signature": "",
                "dump": ast.dump(node),
            }
            _collect_block(node.body, qname, symbols)
        elif isinstance(node, ast.If):
            _collect_block(node.body, prefix, symbols)
            _collect_block(node.orelse, prefix, symbols)
        elif isinstance(node, ast.Try):
            _collect_block(node.body, prefix, symbols)
            for handler in node.handlers:
                _collect_block(handler.body, prefix, symbols)
            _collect_block(node.orelse, prefix, symbols)
            _collect_block(node.finalbody, prefix, symbols)
        elif not prefix:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        symbols[target.id] = {
                            "kind": "constant",
                            "signature": "",
                            "dump": ast.dump(node),
                        }
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                symbols[node.target.id] = {
                    "kind": "constant",
                    "signature": "",
                    "dump": ast.dump(node),
                }


def extract_symbols(source: str | None) -> dict[str, dict[str, Any]]:
    """Return {qualname: {kind, signature, body_dump}} for defs, classes, methods, and module constants."""
    if not source:
        return {}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError:
        return {}

    symbols: dict[str, dict[str, Any]] = {}
    _collect_block(tree.body, "", symbols)
    return symbols


def diff_symbols(
    old_syms: dict[str, dict[str, Any]], new_syms: dict[str, dict[str, Any]]
) -> dict[str, list[dict[str, str]]]:
    added: list[dict[str, str]] = []
    modified: list[dict[str, str]] = []
    removed: list[dict[str, str]] = []

    for name, info in new_syms.items():
        if name not in old_syms:
            added.append({"name": name, "kind": info["kind"], "signature": info["signature"]})
        elif info["dump"] != old_syms[name]["dump"]:
            # Skip noisy class-level diff when individual methods already capture changes
            if info["kind"] == "class":
                continue
            sig_changed = info["signature"] != old_syms[name]["signature"]
            modified.append(
                {
                    "name": name,
                    "kind": info["kind"],
                    "signature": info["signature"],
                    "signature_changed": "yes" if sig_changed else "no",
                }
            )
    for name, info in old_syms.items():
        if name not in new_syms:
            removed.append({"name": name, "kind": info["kind"], "signature": info["signature"]})

    return {"added": added, "modified": modified, "removed": removed}


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize luma-stack changes for luma-dr updates.")
    parser.add_argument(
        "--repo",
        default=None,
        help=f"Path to luma-stack repository (defaults to ${ENV_LUMA_STACK}, current dir, or ../luma-stack)",
    )
    parser.add_argument("--base", default="main", help="Base git ref (default: main)")
    parser.add_argument("--target", default="HEAD", help="Target git ref (default: HEAD)")
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="Inspect only uncommitted working-tree changes against HEAD",
    )
    parser.add_argument(
        "--include-working-tree",
        action="store_true",
        help="Compare base ref against live working tree (committed branch changes + uncommitted edits)",
    )
    parser.add_argument(
        "--module",
        action="append",
        default=[],
        help="Filter to specific src/luma_ge module(s), e.g. --module accuracy or --module predictor.py",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = parser.parse_args()

    repo, repo_source = resolve_luma_stack(args.repo)
    if repo is None:
        print(
            f"Error: Could not auto-locate 'luma-stack' (checked current directory and '../luma-stack'). "
            f"Please confirm the repository path with the user and pass --repo <path> (or set {ENV_LUMA_STACK}).",
            file=sys.stderr,
        )
        return 1
    if repo_source != "cli":
        print(
            f"[Notice] Resolved luma-stack ({repo_source}): {repo} "
            f"— confirm this path with the user or pass --repo <path> / set {ENV_LUMA_STACK}.",
            file=sys.stderr,
        )
    if not (repo / ".git").exists():
        print(f"Error: {repo} is not a git repository.", file=sys.stderr)
        return 1

    module_filters = {m if m.endswith(".py") else f"{m}.py" for m in args.module}
    branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).strip()
    use_disk_target = args.working_tree or args.include_working_tree
    if args.working_tree:
        diff_args = ["diff", "--name-status", "HEAD"]
        base_ref = "HEAD"
        target_label = "WORKING_TREE"
    elif args.include_working_tree:
        base_ref = run_git(repo, ["merge-base", args.base, "HEAD"]).strip()
        diff_args = ["diff", "--name-status", base_ref]
        target_label = "WORKING_TREE"
    else:
        diff_args = ["diff", "--name-status", f"{args.base}...{args.target}"]
        base_ref = run_git(repo, ["merge-base", args.base, args.target]).strip()
        target_label = args.target

    raw_status = run_git(repo, diff_args).strip().splitlines()
    ge_changes = []
    other_changes = {"tests": [], "notebooks": [], "docs_plans": [], "other": []}

    for line in raw_status:
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        status = parts[0]
        rel_path = parts[-1]

        if rel_path.startswith("src/luma_ge/") and rel_path.endswith(".py"):
            mod_file = Path(rel_path).name
            if module_filters and mod_file not in module_filters:
                continue
            old_src = None if status.startswith("A") else git_show(repo, base_ref, rel_path)
            if use_disk_target:
                fp = repo / rel_path
                new_src = fp.read_text(encoding="utf-8", errors="replace") if fp.exists() else None
            else:
                new_src = None if status.startswith("D") else git_show(repo, args.target, rel_path)

            sym_diff = diff_symbols(extract_symbols(old_src), extract_symbols(new_src))
            ge_changes.append(
                {
                    "status": status,
                    "path": rel_path,
                    "chapter": MODULE_TO_CHAPTER.get(mod_file, "<unmapped>"),
                    "symbols": sym_diff,
                }
            )
        elif rel_path.startswith("tests/"):
            other_changes["tests"].append(f"{status} {rel_path}")
        elif rel_path.startswith("notebooks/"):
            other_changes["notebooks"].append(f"{status} {rel_path}")
        elif rel_path.startswith(("docs/", "plans/", "specs/")):
            other_changes["docs_plans"].append(f"{status} {rel_path}")
        else:
            other_changes["other"].append(f"{status} {rel_path}")

    if use_disk_target:
        untracked = run_git(repo, ["ls-files", "--others", "--exclude-standard"]).strip().splitlines()
        for rel_path in untracked:
            if rel_path.startswith("src/luma_ge/") and rel_path.endswith(".py"):
                mod_file = Path(rel_path).name
                if module_filters and mod_file not in module_filters:
                    continue
                new_src = (repo / rel_path).read_text(encoding="utf-8", errors="replace")
                ge_changes.append(
                    {
                        "status": "?",
                        "path": rel_path,
                        "chapter": MODULE_TO_CHAPTER.get(mod_file, "<unmapped>"),
                        "symbols": diff_symbols({}, extract_symbols(new_src)),
                    }
                )

    result = {
        "repo": str(repo),
        "repo_source": repo_source,
        "branch": branch,
        "comparison": f"{args.base}...{target_label}" if not args.working_tree else "HEAD..WORKING_TREE",
        "luma_ge_changes": ge_changes,
        "other_changes": other_changes,
    }

    if args.json:
        print(json.dumps(result, indent=2))
        return 0

    print(f"# luma-stack Diff Summary ({result['comparison']})")
    print(f"- **Repo**: `{repo}` (resolved via `{repo_source}`, current branch: `{branch}`)")
    print(f"- **Changed `src/luma_ge/*.py` files**: {len(ge_changes)}\n")

    for mod in ge_changes:
        print(f"## `{mod['path']}` ({mod['status']}) -> `{mod['chapter']}`")
        syms = mod["symbols"]
        for bucket in ("added", "modified", "removed"):
            items = syms[bucket]
            if not items:
                continue
            print(f"- **{bucket.capitalize()}** ({len(items)}):")
            for item in items:
                sig = item["signature"]
                extra = " [sig changed]" if item.get("signature_changed") == "yes" else ""
                print(f"  - `{item['name']}{sig}` ({item['kind']}){extra}")
        if not any(syms.values()):
            print("- (module-level constants/imports/comments changed; inspect diff directly)")
        print()

    for label, entries in other_changes.items():
        if entries:
            print(f"### Other changed `{label}` ({len(entries)})")
            for entry in entries:
                print(f"- `{entry}`")
            print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
