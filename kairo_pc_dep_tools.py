"""MCP surface for the read-only static dependency graph engine.

Contract (frozen for this revision):
  pc_dep_graph(root, target="", limit=100, max_files=1000) -> dict

Input:
  root       Absolute existing source directory. Drive root and reparse
             (symlink/junction) roots are rejected by the indexer.
  target     Optional path relative to root. Empty = whole-graph report only.
  limit      1..300. Caps every returned path/example list.
  max_files  1..10000. Hard cap on parsed source files; the engine also stops
             on its own call, depth and wall-clock budgets.

Guarantees:
  Static analysis only. Analyzed sources are parsed as text and never loaded
  or executed. No writes, no network, no credentials, no cache.
  Unresolved, ambiguous and computed imports are reported, never guessed.
  Budget exhaustion sets graph_partial/graph_truncated instead of failing.

Errors (MCP isError):
  ValueError  invalid root/target/limit/max_files.
  RuntimeError/OSError  local Node or TypeScript compiler unavailable, or the
             parser subprocess failed.

Limits: no tsconfig aliases, no package resolution, no transitive external
package graph, no type checking, no test execution. Relative imports inside
the scanned set only.
"""
from __future__ import annotations

from pathlib import Path

from kairo_pc_full import dep_graph

MAX_LIMIT = 300
MAX_FILES = 10000


def pc_dep_graph(root: str, target: str = "", limit: int = 100, max_files: int = 1000) -> dict:
    """Static read-only dependency graph for a TypeScript/JavaScript tree.

    Returns bounded nodes/edges, direct and transitive dependencies and
    dependents, cycle components and explicit partial flags. See the module
    docstring for the full contract and limits.
    """
    if not isinstance(root, str) or not root or not Path(root).is_absolute():
        raise ValueError("Absolute source directory required")
    if not Path(root).is_dir():
        raise ValueError("Source directory does not exist")
    if type(limit) != int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError("Invalid limit (1..300)")
    if type(max_files) != int or not 1 <= max_files <= MAX_FILES:
        raise ValueError("Invalid max_files (1..10000)")
    if not isinstance(target, str) or len(target) > 500:
        raise ValueError("Invalid target")
    return dep_graph.dependency_graph(root, target, limit, max_files)


DEP_TOOLS = (pc_dep_graph,)