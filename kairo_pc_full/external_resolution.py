"""Standalone external import diagnostics. No MCP registration or project execution."""
import json
import os
import subprocess
import time
from collections import Counter
from pathlib import Path

from .project_index import reparse
from .ts_index import NODE, COMPILER
from .ts_dependencies import resolve_local, source_path

SCRIPT = Path(__file__).with_name("external_resolver.cjs")


def resolve_external(data, project_root, source_dir="src", limit=100):
    if not isinstance(project_root, str) or not Path(project_root).is_absolute():
        raise ValueError("Absolute project directory required")
    if type(limit) is not int or not 1 <= limit <= 300:
        raise ValueError("Invalid limit")
    root = Path(project_root)
    source_dir = source_path(source_dir)
    for p in (root / source_dir, root):
        if not p.is_dir() or p.parent == p:
            raise ValueError("Select project/source directories")
        if any(reparse(a.lstat()) for a in [p, *p.parents]):
            raise ValueError("Linked roots unsupported")
    if not NODE.is_file() or not COMPILER.is_file():
        raise RuntimeError("Local TypeScript compiler unavailable")
    known = {source_path(p) for p in [*data["graph_paths"], *data.get("asset_paths", [])]}
    rows = []
    unknown_source = False
    for row in data["graph_imports"]:
        path = source_path(row["path"])
        module = row["module"]
        if not isinstance(module, str) or len(module) > 4096:
            raise ValueError("Invalid module")
        if path not in known:
            unknown_source = True
            continue
        if resolve_local(path, module, known)[1] in {"nonrelative", "outside_root"}:
            rows.append({"path": path, "module": module, "line": row["line"]})
    if len(rows) > 30000:
        raise ValueError("External import budget exceeded")
    payload = json.dumps({"projectRoot": str(root), "sourceDir": source_dir,
                          "rows": rows}, ensure_ascii=False).encode("utf-8")
    if len(payload) > 8_000_000:
        raise ValueError("External payload budget exceeded")
    start = time.monotonic()
    env = {k:v for k,v in os.environ.items() if k.upper() not in {"NODE_OPTIONS", "NODE_PATH"}}
    proc = subprocess.run([str(NODE), "--max-old-space-size=768", str(SCRIPT)],
                          input=payload, capture_output=True, timeout=25, env=env,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if proc.returncode:
        raise RuntimeError("Static external resolver failed: " + proc.stderr.decode("utf-8",errors="replace")[:400])
    result = json.loads(proc.stdout.decode("utf-8"))
    resolved = result.pop("rows")
    if len(resolved) != len(rows) or any(any(a[k]!=b[k] for k in ("path","module","line")) for a,b in zip(rows,resolved)):
        raise RuntimeError("Resolution result identity mismatch")
    counts = Counter(r["status"] for r in resolved)
    accepted = {"external_file_resolved","external_module_resolved","virtual_provider_resolved"}
    failures = [r for r in resolved if r["status"] not in accepted]
    result.update(external_occurrences=len(rows), statuses=dict(counts),
                  unresolved_count=len(failures), unresolved_examples=failures[:limit],
                  resolved_examples=[r for r in resolved if r["status"] in accepted][:limit],
                  external_resolution_complete=not failures and not data.get("partial") and not data.get("graph_truncated") and not unknown_source,
                  unknown_source=unknown_source,
                  elapsed_ms=round((time.monotonic()-start)*1000,2))
    return result
