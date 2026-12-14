"""Bounded read-only adapter for the existing TS index.

The index has independent presentation limits for files, symbols and imports.
A partial scan is never silently promoted to a complete dependency graph.
Repeated observations are normalized before merging; import occurrences are
preserved in source order. Scan budgets include repeated physical scans.
"""
from __future__ import annotations

import stat
import subprocess
import time
from collections import defaultdict
from pathlib import Path

from .project_index import SKIP, reparse
from .ts_dependencies import build_graph, source_path
from .ts_index import _inspect_graph as inspect_ts

PATH_LIMIT = 300
MAX_CALLS = 60
MAX_DEPTH = 6
WALL_BUDGET = 20.0
MAX_FILES = 10000


def _collect(root, max_files, deadline):
    paths = set()
    assets = set()
    imports = {}
    expected_by_file = {}
    computed_counts = {}
    computed_examples = {}
    state = {"truncated": False, "partial": False, "files": 0, "calls": 0}

    def visit(abs_dir, prefix, depth):
        if (state["files"] >= max_files or state["calls"] >= MAX_CALLS
                or time.monotonic() >= deadline):
            state["truncated"] = True
            return
        state["calls"] += 1
        try:
            data = inspect_ts(str(abs_dir), "", PATH_LIMIT,
                              min(max_files - state["files"], 1000))
        except ValueError:
            if depth == 0:
                raise
            state["partial"] = state["truncated"] = True
            return
        except (RuntimeError, OSError, subprocess.SubprocessError):
            state["partial"] = state["truncated"] = True
            return
        scanned = int(data.get("files_scanned", 0))
        state["files"] += scanned
        observed = set()
        rows = defaultdict(list)
        for f in data["files"]:
            path = source_path(prefix + source_path(f["path"]))
            if path in observed:
                state["partial"] = True
            observed.add(path)
            paths.add(path)
            count = int(f.get("computed_imports_unresolved",0))
            if path in computed_counts and computed_counts[path] != count:
                state["partial"] = True
            computed_counts[path] = max(count,computed_counts.get(path,0))
            if "imports" in f:
                count = int(f["imports"])
                if path in expected_by_file and expected_by_file[path] != count:
                    state["partial"] = True
                expected_by_file[path] = count
        for row in data.get("computed_examples", []):
            path=source_path(prefix+source_path(row["path"]))
            key=(path,row.get("offset",row["line"]),row["kind"])
            if len(computed_examples)<300:
                computed_examples[key]={**row,"path":path}
        for asset in data.get("asset_paths", []):
            assets.add(source_path(prefix + source_path(asset)))
        for row in data["imports"]:
            path = source_path(prefix + source_path(row["path"]))
            rows[path].append((row["module"], row["line"]))
        for path in observed | rows.keys():
            new = rows[path]
            old = imports.get(path, [])
            # A capped scan yields a prefix of each file's ordered imports.
            # Do not add overlapping observations or deduplicate same-line imports.
            short, long = sorted((old, new), key=len)
            if short != long[:len(short)]:
                state["partial"] = True
            if len(new) >= len(old):
                imports[path] = new
        if data.get("partial") or data.get("reason"):
            state["partial"] = True

        expected_imports = data.get("import_matches")
        incomplete = (scanned != len(observed)
                      or (expected_imports is not None
                          and expected_imports != len(data["imports"]))
                      or (expected_imports is None and data.get("results_truncated"))
                      or bool(data.get("reason")))
        if not incomplete:
            return
        if depth >= MAX_DEPTH:
            state["truncated"] = True
            return

        try:
            subs = []
            for child in Path(abs_dir).iterdir():
                if (child.name.startswith(".") or child.name.lower() in SKIP
                        or child.name.lower() in {"vendor", "target", "_dataset_backups"}):
                    continue
                try:
                    st = child.lstat()
                    if not reparse(st) and stat.S_ISDIR(st.st_mode):
                        subs.append(child)
                except OSError:
                    state["partial"] = True
                    state["truncated"] = True
            for sub in sorted(subs, key=lambda c: c.name):
                visit(sub, prefix + sub.name + "/", depth + 1)
        except OSError:
            state["partial"] = state["truncated"] = True
            return

        # A parent scan without a scan/read/parse failure gives independent
        # totals for its subtree. Recovery is accepted only when both totals
        # are matched, not merely because we visited its child directories.
        subtree_paths = {p for p in paths if p.startswith(prefix)}
        subtree_imports = sum(len(v) for p, v in imports.items()
                              if p.startswith(prefix))
        if (data.get("reason") or data.get("partial")
                or expected_imports is None
                or len(subtree_paths) != scanned
                or subtree_imports != expected_imports):
            state["truncated"] = True

    visit(Path(root), "", 0)
    if any(len(imports.get(p, [])) != n for p, n in expected_by_file.items()):
        state["truncated"] = True
    return {
        "graph_paths": sorted(paths),
        "asset_paths": sorted(assets),
        "graph_imports": [
            {"path": path, "module": module, "line": line}
            for path in sorted(imports)
            for module, line in imports[path]
        ],
        "computed_imports_unresolved": sum(computed_counts.values()),
        "computed_import_examples": sorted(computed_examples.values(),key=lambda r:(r["path"],r["line"],r["kind"])),
        "graph_truncated": state["truncated"],
        "partial": state["partial"],
        "scan_files_total": state["files"],
        "scan_calls": state["calls"],
    }


def dependency_graph(root, target="", limit=100, max_files=1000, *, project_root=None):
    """Local graph; optional explicitly scoped static external resolution report.

    External targets are not recursively traversed or included in local reachability.
    No MCP registration or package execution.
    """
    if not isinstance(root, str) or not Path(root).is_absolute():
        raise ValueError("Absolute source directory required")
    if type(max_files) != int or not 1 <= max_files <= MAX_FILES:
        raise ValueError("Invalid max_files")
    started = time.monotonic()
    data = _collect(root, max_files, started + WALL_BUDGET)
    from .glob_resolution import resolve_globs
    glob=resolve_globs(data,root,project_root)
    data["glob_edges"]=glob.pop("local_edges")
    data["computed_imports_unresolved"]-=glob["resolved_calls"]
    resolved_keys=set(glob.pop("resolved_keys"))
    data["computed_import_examples"]=[row for row in data["computed_import_examples"]
        if (row["path"],row.get("offset",row["line"]),row["kind"]) not in resolved_keys]
    result = build_graph(data, target, limit)
    result["glob_resolution"]=glob
    result["root"] = root
    result["files_indexed"] = len(data["graph_paths"])
    result["assets_indexed"] = len(data["asset_paths"])
    result["imports_indexed"] = len(data["graph_imports"])
    result["scan_files_total"] = data["scan_files_total"]
    result["scan_calls"] = data["scan_calls"]
    if project_root is not None:
        from .external_resolution import resolve_external
        if not isinstance(project_root, str) or not Path(project_root).is_absolute():
            raise ValueError("Absolute project directory required")
        try:
            source_dir = Path(root).relative_to(Path(project_root)).as_posix()
        except ValueError:
            raise ValueError("Source must be inside explicit project root") from None
        ext = resolve_external(data, project_root, source_dir, limit)
        result["external_resolution"] = ext
        result["external_resolution_complete"] = ext["external_resolution_complete"]
        result["direct_resolution_complete"] = bool(result["local_resolution_complete"] and ext["external_resolution_complete"])
        result["note"] += " External direct imports are resolved separately against the explicit project; transitive external package graphs are not traversed."

    result["elapsed_ms"] = round((time.monotonic() - started) * 1000, 2)
    return result


def local_test_plan(root, changed, *, max_files=1000, inventory_complete=False):
    """Local-only Vitest-style test candidates from a single scoped scan.

    Discovers *.test.ts under __tests__ directories. Other naming conventions,
    test trees outside root, dynamic discovery and test execution are excluded.
    Caller confirmation of inventory completeness is required to narrow a run.
    """
    from .test_impact import select_test_candidates
    if not isinstance(root, str) or not Path(root).is_absolute():
        raise ValueError("Absolute source directory required")
    if type(max_files) != int or not 1 <= max_files <= MAX_FILES:
        raise ValueError("Invalid max_files")
    started = time.monotonic()
    data = _collect(root, max_files, started + WALL_BUDGET)
    tests = [p for p in data["graph_paths"] if p.endswith(".test.ts")
             and "__tests__" in p.split("/")[:-1]]
    result = select_test_candidates(data, changed, tests,
                                    inventory_complete=inventory_complete)
    result.update(files_indexed=len(data["graph_paths"]),
                  assets_indexed=len(data["asset_paths"]),
                  imports_indexed=len(data["graph_imports"]),
                  elapsed_ms=round((time.monotonic()-started)*1000,2),
                  inventory_rule="**/__tests__/**/*.test.ts")
    return result
