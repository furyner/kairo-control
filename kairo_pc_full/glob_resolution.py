"""Bounded, metadata-only matching for a conservative subset of Vite glob patterns."""
from pathlib import Path
import fnmatch
import os
import posixpath
import re
import stat
import time
from .project_index import reparse
from .ts_dependencies import source_path

SAFE_SEGMENT=re.compile(r"^[A-Za-z0-9_.@+* -]+$")
MAX_ENTRIES=30000
MAX_MATCHES=10000

class Unsupported(Exception):
    pass

def resolve_globs(data, root, project_root=None):
    if not any(r["kind"]=="vite_glob" for r in data.get("computed_import_examples",[])):
        return {"resolved_calls":0,"reports":[],"local_edges":[],"matches":0,"entries":0,"resolved_keys":[]}
    source=Path(root)
    base=Path(project_root) if project_root is not None else source
    if not base.is_absolute() or base.parent==base or not base.is_dir():
        raise ValueError("Explicit project directory required")
    for p in (base,*base.parents):
        if reparse(p.lstat()):raise ValueError("Linked project root unsupported")
    relative=source.relative_to(base).as_posix()
    prefix="" if relative=="." else relative+"/"
    known=set(data["graph_paths"]+data.get("asset_paths",[]))
    deadline=time.monotonic()+5
    entries=0
    matched_total=0
    def inspect(p):
        nonlocal entries
        entries+=1
        if entries>MAX_ENTRIES or time.monotonic()>deadline:
            raise Unsupported("budget_exceeded")
        try:s=p.lstat()
        except FileNotFoundError:return None
        if reparse(s):raise Unsupported("linked_path")
        return s
    def segment_parts(pattern,importer):
        if not isinstance(pattern,str) or len(pattern)>512 or not pattern.startswith(("./","../")):
            raise Unsupported("unsupported_pattern")
        if any(not SAFE_SEGMENT.fullmatch(p) for p in pattern.split("/")):
            raise Unsupported("unsupported_pattern")
        # Reject parent traversal after a wildcard rather than changing its semantics.
        if ".." in pattern[pattern.find("*"):].split("/") and "*" in pattern:
            raise Unsupported("unsupported_pattern")
        normalized=posixpath.normpath(posixpath.join(posixpath.dirname(prefix+importer),pattern))
        if normalized==".." or normalized.startswith("../"):
            raise Unsupported("outside_project")
        parts=normalized.split("/")
        if len(parts)>32 or any("**" in p and p!="**" for p in parts):
            raise Unsupported("unsupported_pattern")
        if parts.count("**")>1:
            raise Unsupported("unsupported_pattern")
        return parts
    def targets(parts):
        # Never scan a wildcard at project root, or broad node_modules trees.
        first=next((i for i,p in enumerate(parts) if "*" in p),len(parts))
        if first<1 or (parts[0]=="node_modules" and first<3):
            raise Unsupported("broad_pattern")
        p=base
        for seg in parts[:first]:
            p=p/seg
            st=inspect(p)
            if st is None:return set()
        results=set()
        def visit(folder,index,depth):
            if depth>32:raise Unsupported("depth_exceeded")
            st=inspect(folder)
            if st is None:return
            if index==len(parts):
                if stat.S_ISREG(st.st_mode):
                    results.add(folder.relative_to(base).as_posix())
                    if len(results)>MAX_MATCHES:raise Unsupported("match_budget")
                return
            if not stat.S_ISDIR(st.st_mode):return
            token=parts[index]
            if token=="**":visit(folder,index+1,depth+1)
            with os.scandir(folder) as children:
                for child in children:
                    if child.name.startswith(".") or child.name=="node_modules":continue
                    if token=="**":
                        st=inspect(Path(child.path))
                        if st and stat.S_ISDIR(st.st_mode):visit(Path(child.path),index,depth+1)
                    elif fnmatch.fnmatchcase(child.name,token):
                        visit(Path(child.path),index+1,depth+1)
                    else:
                        # Count even nonmatching entries.
                        nonlocal entries
                        entries+=1
                        if entries>MAX_ENTRIES or time.monotonic()>deadline:raise Unsupported("budget_exceeded")
        visit(p,first,0)
        return results
    reports=[];edges=[];resolved=0;resolved_keys=[]
    for row in data.get("computed_import_examples",[]):
        if row["kind"]!="vite_glob":continue
        record={"path":row["path"],"line":row["line"],"status":"unsupported_pattern","match_count":0}
        try:
            patterns=row.get("patterns")
            if not isinstance(patterns,list) or not 1<=len(patterns)<=32 or not row.get("options_supported"):
                raise Unsupported("unsupported_pattern_or_options")
            importer=source_path(row["path"])
            if importer not in known:raise Unsupported("unknown_source")
            matches=set()
            for pattern in patterns:matches.update(targets(segment_parts(pattern,importer)))
            matches.discard(prefix+importer)
            if not matches:raise Unsupported("no_matches")
            local={p[len(prefix):] for p in matches if p.startswith(prefix)} if prefix else matches
            if not local<=known:raise Unsupported("unindexed_local_match")
            if matched_total+len(matches)>MAX_MATCHES:raise Unsupported("match_budget")
            matched_total+=len(matches)
            edges.extend((importer,p) for p in sorted(local))
            resolved+=1
            resolved_keys.append((row["path"],row.get("offset",row["line"]),row["kind"]))
            record.update(status="matched",match_count=len(matches),local_count=len(local),
                          external_count=len(matches)-len(local),examples=sorted(matches)[:5])
        except Unsupported as exc:record["status"]=str(exc)
        except OSError:record["status"]="filesystem_error"
        reports.append(record)
    return {"resolved_calls":resolved,"reports":reports,"local_edges":edges,"matches":matched_total,"entries":entries,"resolved_keys":resolved_keys}
