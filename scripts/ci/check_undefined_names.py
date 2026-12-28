#!/usr/bin/env python3
"""Check for undefined names (F821 and true-positive F405) in ClipCascade_Desktop/src.

Ruff reports unknown names inside modules containing `from X import *` as F405
rather than F821. This script runs:
  1. `ruff check --select F821` (always fails on any finding).
  2. `ruff check --select F405 --output-format json`, resolves each file's
     star-imported modules via AST, ignores names actually defined or imported
     in those modules, and FAILS on any remaining undefined name (e.g. `msg_dict`
     at line 330 of `p2p_manager.py` in commit 253f5de).
"""
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path


F405_NAME_RE = re.compile(r"^`([^`]+)` may be undefined, or defined from star imports")


def collect_module_exports(py_file: Path, src_root: Path, visited: set[Path] | None = None) -> set[str]:
    if visited is None:
        visited = set()
    resolved = py_file.resolve()
    if resolved in visited or not resolved.is_file():
        return set()
    visited.add(resolved)

    try:
        tree = ast.parse(resolved.read_text(encoding="utf-8-sig", errors="replace"), filename=str(resolved))
    except SyntaxError:
        return set()

    exports: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            exports.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        exports.add(sub.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            exports.add(node.target.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                exports.add(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    if node.module:
                        sub_mod = resolve_module_path(node.module, src_root, resolved.parent)
                        if sub_mod:
                            exports |= collect_module_exports(sub_mod, src_root, visited)
                else:
                    exports.add(alias.asname or alias.name)
        elif isinstance(node, (ast.If, ast.Try, ast.With)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Assign):
                    for target in sub.targets:
                        for t in ast.walk(target):
                            if isinstance(t, ast.Name):
                                exports.add(t.id)
                elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    exports.add(sub.name)
                elif isinstance(sub, ast.ImportFrom):
                    for alias in sub.names:
                        if alias.name != "*":
                            exports.add(alias.asname or alias.name)
                elif isinstance(sub, ast.Import):
                    for alias in sub.names:
                        exports.add(alias.asname or alias.name.split(".", 1)[0])
    return exports


def resolve_module_path(module_name: str, src_root: Path, current_dir: Path) -> Path | None:
    rel = Path(*module_name.split("."))
    for base in (src_root, current_dir):
        candidate_file = base / (str(rel) + ".py")
        if candidate_file.is_file():
            return candidate_file
        candidate_pkg = base / rel / "__init__.py"
        if candidate_pkg.is_file():
            return candidate_pkg
    return None


def star_imported_symbols(py_file: Path, src_root: Path) -> set[str]:
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8-sig", errors="replace"), filename=str(py_file))
    except SyntaxError:
        return set()

    symbols: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            if any(alias.name == "*" for alias in node.names):
                mod_path = resolve_module_path(node.module, src_root, py_file.parent)
                if mod_path is not None:
                    symbols |= collect_module_exports(mod_path, src_root)
    return symbols


def run_ruff_json(select: str, targets: list[str]) -> list[dict]:
    proc = subprocess.run(
        ["ruff", "check", "--select", select, "--output-format", "json", *targets],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode not in (0, 1):
        print(proc.stderr or proc.stdout, file=sys.stderr)
        sys.exit(proc.returncode)
    out = proc.stdout.strip()
    return json.loads(out) if out else []


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: check_undefined_names.py <src_root> [target_file_or_dir ...]", file=sys.stderr)
        return 2

    src_root = Path(sys.argv[1]).resolve()
    targets = sys.argv[2:] if len(sys.argv) > 2 else [str(src_root)]

    failures: list[str] = []

    # 1. All F821 findings are always real undefined names.
    for item in run_ruff_json("F821", targets):
        loc = item.get("location", {})
        failures.append(
            f"{item['filename']}:{loc.get('row')}:{loc.get('column')} [F821] {item['message']}"
        )

    # 2. Filter F405 findings against actual symbols exported by star-imported modules.
    cache: dict[Path, set[str]] = {}
    for item in run_ruff_json("F405", targets):
        fpath = Path(item["filename"]).resolve()
        m = F405_NAME_RE.match(item.get("message", ""))
        name = m.group(1) if m else None
        if fpath not in cache:
            cache[fpath] = star_imported_symbols(fpath, src_root)
        if name is None or name not in cache[fpath]:
            loc = item.get("location", {})
            failures.append(
                f"{item['filename']}:{loc.get('row')}:{loc.get('column')} [F405-UNDEFINED] "
                f"Name `{name}` is not defined locally or in any star-imported module"
            )

    if failures:
        print("Undefined name check FAILED:")
        for line in failures:
            print("  " + line)
        return 1

    print(f"Undefined name check PASSED (F821 + star-import-resolved F405) on: {', '.join(targets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
