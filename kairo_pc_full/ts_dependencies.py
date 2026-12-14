"""Static, bounded local dependency graph. No execution or filesystem resolution outside the scanned set."""
from __future__ import annotations
import posixpath
from collections import defaultdict,deque

EXT=(".ts",".tsx",".js",".jsx",".mts",".cts",".mjs",".cjs")
SUB={".js":(".ts",".tsx",".d.ts",".js"),".jsx":(".tsx",".jsx"),".mjs":(".mts",".d.mts",".mjs"),".cjs":(".cts",".d.cts",".cjs")}

def normalize(p):
    return posixpath.normpath(p.replace("\\","/"))

def source_path(p):
    if not isinstance(p,str) or not p or len(p)>4096 or "\x00" in p:
        raise ValueError("Invalid source path")
    p=normalize(p)
    if p in (".","..") or p.startswith(("../","/")) or ":" in p:
        raise ValueError("Source path must be relative to source root")
    return p

BUNDLER_QUERIES={"raw","url","worker","sharedworker","worker&inline","sharedworker&inline"}
RUNTIME_DECL={".js":".d.ts",".mjs":".d.mts",".cjs":".d.cts"}

def split_module(module):
    base,sep,query=module.partition("?")
    return (base,query) if sep and query in BUNDLER_QUERIES else (module,"")

def resolve_local(source,module,known):
    module,query=split_module(module)
    if module not in (".","..") and not module.startswith(("./","../")):return None,"nonrelative"
    stem=normalize(posixpath.join(posixpath.dirname(source),module))
    if stem==".." or stem.startswith("../") or stem.startswith("/"):return None,"outside_root"
    if query in {"raw","url"} and stem in known:return stem,"resolved"
    suffix=posixpath.splitext(stem)[1]
    extensions=EXT+(".d.ts",".d.mts",".d.cts")
    index_prefix=("" if stem=="." else stem+"/")+"index"
    if module in (".","..") or module.endswith("/"):
        candidates=[index_prefix+e for e in extensions]
    elif suffix in SUB:
        candidates=[stem[:-len(suffix)]+e for e in SUB[suffix]]
    elif suffix in EXT:
        candidates=[stem]
    else:
        candidates=[stem]+[stem+e for e in extensions]+[index_prefix+e for e in extensions]
    # The stem is already normalized, and suffixes contain no path segments.
    found=[candidate for candidate in candidates if candidate in known]
    if len(found)==1:return found[0],"resolved"
    # A runtime JavaScript module and its sole declaration companion are
    # distinct but related files, not competing runtime implementations.
    if suffix in RUNTIME_DECL and stem in known:
        companion=stem[:-len(suffix)]+RUNTIME_DECL[suffix]
        if set(found)=={stem,companion}:return stem,"resolved"
    return None,"ambiguous" if found else "unresolved"

def reachable(start,adj):
    seen={start};queue=deque([start])
    while queue:
        for other in adj[queue.popleft()]:
            if other not in seen:seen.add(other);queue.append(other)
    return sorted(seen-{start})

def components(nodes,adj,rev):
    # Iterative Kosaraju: bounded by indexed nodes/edges, no Python recursion limit.
    visited=set();order=[]
    for n in nodes:
        if n in visited:continue
        visited.add(n);stack=[(n,iter(adj[n]))]
        while stack:
            cur,it=stack[-1]
            try:
                child=next(it)
                if child not in visited:
                    visited.add(child);stack.append((child,iter(adj[child])))
            except StopIteration:
                stack.pop();order.append(cur)
    visited.clear();cycles=[]
    for n in reversed(order):
        if n in visited:continue
        group=[];stack=[n];visited.add(n)
        while stack:
            cur=stack.pop();group.append(cur)
            for child in rev[cur]:
                if child not in visited:visited.add(child);stack.append(child)
        if len(group)>1 or n in adj[n]:cycles.append(sorted(group))
    return sorted(cycles,key=lambda c:(-len(c),c))

def build_graph(data,target="",limit=100,*,_all_dependents=False,_changed_paths=None):
    if type(limit)!=int or not 1<=limit<=300:raise ValueError("Invalid limit")
    if not isinstance(target,str) or len(target)>500:raise ValueError("Invalid target")
    target=source_path(target) if target else ""
    if target.startswith(("../","/")) or target==".." or ":" in target:raise ValueError("Target must be relative to source root")
    paths=[source_path(p) for p in data["graph_paths"]]
    assets=[source_path(p) for p in data.get("asset_paths",[])]
    known=set(paths+assets)
    if len(known)!=len(paths)+len(assets):raise ValueError("Duplicate normalized source path")
    adj={n:set() for n in known};rev={n:set() for n in known}
    counts=defaultdict(int);examples=[];direct=[];companion_edges=set()
    for row in data["graph_imports"]:
        source=source_path(row["path"]);module=row["module"]
        if not isinstance(module,str):raise ValueError("Invalid module specifier")
        if source not in known:
            dest,status=None,"unknown_source"
        else:
            dest,status=resolve_local(source,module,known)
        counts[status]+=1
        if status=="resolved":
            adj[source].add(dest);rev[dest].add(source)
            base,query=split_module(module)
            suffix=posixpath.splitext(base)[1]
            if not query and suffix in RUNTIME_DECL and dest.endswith(suffix):
                companion=dest[:-len(suffix)]+RUNTIME_DECL[suffix]
                if companion in known:
                    adj[source].add(companion);rev[companion].add(source)
                    companion_edges.add((source,companion))
            if source==target and len(direct)<limit:direct.append({"module":module,"path":dest,"line":row["line"]})
        elif status!="nonrelative" and len(examples)<limit:
            examples.append({"path":source,"module":module[:240],"line":row["line"],"status":status})
    for source,dest in data.get("glob_edges",[]):
        if source not in known or dest not in known:raise ValueError("Unknown glob edge")
        adj[source].add(dest);rev[dest].add(source)
    cycles=components(known,adj,rev)
    result={"nodes":len(known),"edges":sum(map(len,adj.values())),"type_companion_edges":len(companion_edges),"import_occurrences":dict(counts),
            "unresolved_examples":examples,"cycle_components":len(cycles),
            "cycle_files":sum(map(len,cycles)),"cycles":[{"size":len(c),"files":c[:limit],"truncated":len(c)>limit} for c in cycles[:min(limit,20)]],
            "cycles_truncated":len(cycles)>min(limit,20),"import_budget_exceeded":data["graph_truncated"],
            "target":target or None,"target_found":target in known if target else None}
    if target in known:
        deps=reachable(target,adj);users=reachable(target,rev)
        result["target_dependencies"]={"direct":sorted(adj[target])[:limit],"direct_count":len(adj[target]),"transitive":deps[:limit],"transitive_count":len(deps),"imports":direct}
        result["target_dependents"]={"direct":sorted(rev[target])[:limit],"direct_count":len(rev[target]),"transitive":users if _all_dependents else users[:limit],"transitive_count":len(users)}
        result["target_in_cycle"]=any(target in c for c in cycles)
    if _changed_paths is not None:
        # One multi-source reverse traversal; shared dependencies visited once.
        changed={source_path(p) for p in _changed_paths}
        if any(len(p)>500 for p in changed):raise ValueError("Invalid target")
        seen=changed & known
        pending=deque(seen)
        while pending:
            for parent in rev[pending.popleft()]:
                if parent not in seen:
                    seen.add(parent);pending.append(parent)
        result["_affected_paths"]=sorted(seen|changed)
        result["_missing_changes"]=sorted(changed-known)
    result["coverage_complete"]=not bool(data["graph_truncated"] or data.get("partial") or counts["unknown_source"])
    computed=data.get("computed_imports_unresolved",0)
    if type(computed)!=int or computed<0:raise ValueError("Invalid computed import count")
    result["computed_imports_unresolved"]=computed
    result["computed_import_examples"]=data.get("computed_import_examples",[])[:limit]
    result["local_resolution_complete"]=result["coverage_complete"] and not bool(counts["unresolved"] or counts["ambiguous"] or computed)
    result["graph_partial"]=not result["local_resolution_complete"] or bool(counts["outside_root"])
    result["external_resolution_complete"]=not bool(counts["outside_root"] or counts["nonrelative"])
    result["note"]="Static relative-import candidates within the scanned source and asset set only. Recognized Vite query suffixes and runtime declaration companions included. No tsconfig aliases, package resolution or type checking. Bounded constant string expressions supported; other computed imports reported as unknown. Type-only imports included; cycles are not proof of runtime bugs. Transitive dependents are candidates for review, not proven affected behavior."
    return result
