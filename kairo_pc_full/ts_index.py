"""Bounded, read-only TS/JS AST diagnostics using the existing local compiler."""
from __future__ import annotations
import json,os,stat,subprocess,time,shutil
from pathlib import Path
from .project_index import reparse,SKIP
NODE=Path(shutil.which("node") or "C:/Program Files/nodejs/node.exe")
SCRIPT=Path(__file__).with_name("ts_index.cjs")
COMPILER=SCRIPT.parent.parent/"node_modules"/"typescript"/"lib"/"typescript.js"
EXT={".ts",".tsx",".js",".jsx",".mts",".cts",".mjs",".cjs"}

MAX_SOURCE_BYTES=1024*1024
ASSET_EXT={".json",".css",".scss",".sass",".less",".svg",".png",".jpg",".jpeg",".webp",".gif",".ico",".woff",".woff2",".ttf",".otf",".wasm",".html",".txt",".md",".csv"}

def inspect_ts(root,query="",limit=100,max_files=1000):
    return _inspect(root,query,limit,max_files,False)


def _inspect_graph(root,query="",limit=100,max_files=1000):
    """Local metadata consumer only; not an MCP tool or public result mode."""
    return _inspect(root,query,limit,max_files,True)


def _inspect(root,query,limit,max_files,graph_only):
    if not isinstance(root,str) or not Path(root).is_absolute():raise ValueError("Absolute source directory required")
    if not isinstance(query,str) or len(query)>120:raise ValueError("Invalid query")
    if type(limit)!=int or not 1<=limit<=300 or type(max_files)!=int or not 1<=max_files<=1000:raise ValueError("Invalid limits")
    p=Path(root)
    if not p.is_dir() or p.parent==p:raise ValueError("Select source directory, not drive root")
    for a in [p,*p.parents]:
        if reparse(a.lstat()):raise ValueError("Linked roots unsupported")
    if not NODE.is_file() or not COMPILER.is_file():raise RuntimeError("Local Node/TypeScript compiler unavailable")
    start=time.perf_counter();files=[];assets=[];errors=[];total=0;entries=0;reason=None;todo=[p]
    while todo and not reason:
        folder=todo.pop()
        try:
            if reparse(folder.lstat()):continue
            with os.scandir(folder) as it:
                for e in it:
                    entries+=1
                    if entries>30000 or time.perf_counter()-start>8:reason="scan_budget";break
                    if e.name.startswith(".") or e.name.lower() in SKIP or e.name.lower() in {"vendor","target","_dataset_backups"}:continue
                    child=Path(e.path)
                    try:
                        st=child.lstat()
                        if reparse(st):continue
                        if stat.S_ISDIR(st.st_mode):todo.append(child);continue
                        if not stat.S_ISREG(st.st_mode):continue
                        suffix=child.suffix.lower()
                        if graph_only and suffix in ASSET_EXT:
                            if len(assets)>=10000:reason="asset_budget";break
                            assets.append(child.relative_to(p).as_posix())
                        if suffix not in EXT:continue
                        if len(files)>=max_files:reason="file_budget";break
                        if st.st_size>MAX_SOURCE_BYTES:
                            errors.append({"path":str(child.relative_to(p)),"status":"oversize"});continue
                        if total+st.st_size>24_000_000:reason="byte_budget";break
                        with child.open("rb") as f:raw=f.read(MAX_SOURCE_BYTES+1)
                        end=child.lstat()
                        if len(raw)!=st.st_size or len(raw)>MAX_SOURCE_BYTES or reparse(end) or (st.st_size,st.st_mtime_ns,st.st_ino)!=(end.st_size,end.st_mtime_ns,end.st_ino):
                            errors.append({"path":str(child.relative_to(p)),"status":"changed_or_oversize"});continue
                        files.append({"path":str(child.relative_to(p)),"source":raw.decode("utf-8-sig")})
                        total+=len(raw)
                    except (OSError,UnicodeError):errors.append({"path":str(child.relative_to(p)),"status":"read_error"})
        except OSError:errors.append({"path":str(folder.relative_to(p)),"status":"directory_error"})
    payload=json.dumps({"files":files,"query":query,"limit":limit,"graphOnly":graph_only},ensure_ascii=False).encode("utf-8")
    # No project script execution or dynamic compiler path from a request.
    env={k:v for k,v in os.environ.items() if k.upper() not in {"NODE_OPTIONS","NODE_PATH"}}
    r=subprocess.run([str(NODE),"--max-old-space-size=768",str(SCRIPT)],input=payload,capture_output=True,timeout=25,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if r.returncode:raise RuntimeError("Local TypeScript AST parser failed")
    data=json.loads(r.stdout.decode("utf-8"))
    if graph_only:data["asset_paths"]=assets
    data.update({"root":str(p),"bytes_parsed":total,"read_errors":errors[:50],"read_error_count":len(errors),
                 "partial":bool(reason or errors or data["error_count"]),"reason":reason,"elapsed_ms":round((time.perf_counter()-start)*1000,2),
                 "note":"Syntactic AST only. No type checking, resolved dependency graph, project execution or cache. Compiler from this distribution; no project code execution. Results are bounded."})
    return data
