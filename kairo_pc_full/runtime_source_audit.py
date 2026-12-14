"""Standalone diagnostic for explicitly provided generated JavaScript and observations.

No loader, network, instrumentation, automatic collection, or module execution.
Observations are caller-supplied evidence, not independently verified runtime events.
"""
import hashlib
import json
import os
import subprocess
from pathlib import Path
from .ts_index import NODE, COMPILER

SCRIPT=Path(__file__).with_name("runtime_source_ast.cjs")
SOURCE_LIMIT=256*1024
KNOWN_SHIMS=frozenset(("oakscriptjs","oakscriptjs/script","lightweight-charts-indicators/helpers"))

def audit_generated_source(source, *, observations=()):
    if not isinstance(source,str) or len(source)>SOURCE_LIMIT:raise ValueError("Invalid source")
    raw=source.encode("utf-8")
    if len(raw)>SOURCE_LIMIT:raise ValueError("Source budget")
    digest=hashlib.sha256(raw).hexdigest()
    if not isinstance(observations,(tuple,list)) or len(observations)>1000:raise ValueError("Observation budget")
    if not NODE.is_file() or not COMPILER.is_file():raise RuntimeError("Compiler unavailable")
    env={k:v for k,v in os.environ.items() if k.upper() not in {"NODE_PATH","NODE_OPTIONS"}}
    p=subprocess.run([str(NODE),"--max-old-space-size=256",str(SCRIPT)],
        input=json.dumps({"source":source},ensure_ascii=False).encode("utf-8"),
        capture_output=True,timeout=10,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if p.returncode:raise RuntimeError("Static generated source parser failed")
    result=json.loads(p.stdout)
    sites={s["offset"]:s for s in result["sites"]}
    for s in sites.values():
        s["observed_targets"]=[]
        s["candidate_shims"]=[m for m in (s["candidates"] or []) if m in KNOWN_SHIMS]
    for row in observations:
        if not isinstance(row,dict) or set(row)!={"source_sha256","offset","specifier"}:
            raise ValueError("Invalid observation")
        offset=row["offset"];target=row["specifier"]
        if row["source_sha256"]!=digest or type(offset)!=int or offset not in sites:
            raise ValueError("Observation source/site mismatch")
        if not isinstance(target,str) or not target or len(target)>4096 or "\x00" in target:
            raise ValueError("Invalid specifier")
        s=sites[offset]
        if s["kind"]!="dynamic":raise ValueError("Observation must reference dynamic import")
        if s["candidates"] is not None and target not in s["candidates"]:
            raise ValueError("Observation conflicts with static candidates")
        if target not in s["observed_targets"]:s["observed_targets"].append(target)
    for s in sites.values():
        s["observed_targets"].sort()
        s["observed_shims"]=[m for m in s["observed_targets"] if m in KNOWN_SHIMS]
        s["status"]=("static_candidates" if s["candidates"] is not None else
                     "observed_targets_only" if s["observed_targets"] else "unknown")
    result.update(source_sha256=digest,source_bytes=len(raw),
        unknown_sites=sum(s["candidates"] is None for s in sites.values()),
        observed_sites=sum(bool(s["observed_targets"]) for s in sites.values()),
        static_site_inventory_complete=not result["truncated"] and not result["syntax_errors"],
        all_detected_specifiers_static=not result["truncated"] and not result["syntax_errors"] and not result["indirect_code_markers"] and all(s["candidates"] is not None for s in sites.values()),
        runtime_coverage_complete=False,execution_verified=False,
        observation_provenance="caller_supplied_not_verified",
        scope="Explicit JavaScript syntax and supplied observations only; not a resolver, policy enforcement, runtime trace, or completeness proof for arbitrary code.")
    return result
