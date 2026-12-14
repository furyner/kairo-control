"""Content-hash incremental TS/JS metadata cache; no source text retained."""
from __future__ import annotations
import hashlib,json,os,stat,subprocess,threading,time
from collections import OrderedDict
from pathlib import Path
from .ts_index import NODE,COMPILER,EXT,MAX_SOURCE_BYTES
from .project_index import reparse,SKIP
SCRIPT=Path(__file__).with_name("ts_cache.cjs")
CACHE=OrderedDict()
LOCK=threading.RLock()
MAX_ENTRIES=1200
MAX_BYTES=24_000_000
cache_bytes=0

def get(key):
    with LOCK:
        item=CACHE.get(key)
        if item is not None:CACHE.move_to_end(key)
        return item[0] if item else None

def put(key,value):
    global cache_bytes
    size=len(json.dumps(value,ensure_ascii=False).encode("utf-8"))
    if size>MAX_BYTES:return
    with LOCK:
        old=CACHE.pop(key,None)
        if old:cache_bytes-=old[1]
        CACHE[key]=(value,size);cache_bytes+=size
        while len(CACHE)>MAX_ENTRIES or cache_bytes>MAX_BYTES:
            _,(_,n)=CACHE.popitem(last=False);cache_bytes-=n

def inspect_cached(root,query="",limit=100,max_files=1000,use_cache=True):
    if not isinstance(root,str) or not Path(root).is_absolute():raise ValueError("Absolute source root required")
    if not isinstance(query,str) or len(query)>120:raise ValueError("Invalid query")
    if type(limit)!=int or not 1<=limit<=300 or type(max_files)!=int or not 1<=max_files<=1000 or type(use_cache)!=bool:raise ValueError("Invalid limits")
    root=Path(root)
    if not root.is_dir() or root.parent==root:raise ValueError("Choose a project directory")
    for p in [root,*root.parents]:
        if reparse(p.lstat()):raise ValueError("Linked root unsupported")
    start=time.perf_counter()
    # Compiler and parser identities invalidate cache on ordinary upgrades.
    parser_hash=hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    cs=COMPILER.stat()
    identity=(parser_hash,cs.st_size,cs.st_mtime_ns,cs.st_ctime_ns)
    rows=[];miss=[];errors=[];todo=[root];total=entries=hits=0;reason=None
    while todo and not reason:
        folder=todo.pop()
        try:
            if reparse(folder.lstat()):continue
            with os.scandir(folder) as it:
                for e in it:
                    entries+=1
                    if entries>30000 or time.perf_counter()-start>8:reason="scan_budget";break
                    if e.name.startswith(".") or e.name.lower() in SKIP or e.name.lower() in {"vendor","target","_dataset_backups"}:continue
                    p=Path(e.path)
                    try:
                        st=p.lstat()
                        if reparse(st):continue
                        if stat.S_ISDIR(st.st_mode):todo.append(p);continue
                        if not stat.S_ISREG(st.st_mode) or p.suffix.lower() not in EXT:continue
                        rel=str(p.relative_to(root))
                        if len(rows)>=max_files:reason="file_budget";break
                        if st.st_size>MAX_SOURCE_BYTES:errors.append({"path":rel,"status":"oversize"});continue
                        if total+st.st_size>24_000_000:reason="byte_budget";break
                        with p.open("rb") as f:raw=f.read(MAX_SOURCE_BYTES+1)
                        after=p.lstat()
                        if len(raw)!=st.st_size or len(raw)>MAX_SOURCE_BYTES or reparse(after) or (st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns,after.st_ino):
                            errors.append({"path":rel,"status":"changed_during_read"});continue
                        total+=len(raw)
                        # Path is included because parser behavior can depend on the name.
                        key=(identity,str(p),hashlib.sha256(raw).hexdigest())
                        result=get(key) if use_cache else None
                        row={"path":rel,"result":result}
                        if result is None:miss.append((row,key,{"path":rel,"source":raw.decode("utf-8-sig")}))
                        else:hits+=1
                        rows.append(row)
                    except (OSError,UnicodeError):errors.append({"path":str(p.relative_to(root)),"status":"read_error"})
        except OSError:errors.append({"path":str(folder.relative_to(root)),"status":"directory_error"})
    if miss:
        env={k:v for k,v in os.environ.items() if k.upper() not in {"NODE_OPTIONS","NODE_PATH"}}
        for i in range(0,len(miss),1000):
            batch=miss[i:i+1000]
            payload=json.dumps([x[2] for x in batch],ensure_ascii=False).encode("utf-8")
            proc=subprocess.run([str(NODE),"--max-old-space-size=768",str(SCRIPT)],input=payload,capture_output=True,timeout=25,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if proc.returncode:raise RuntimeError("TypeScript cache parser failed")
            parsed=json.loads(proc.stdout.decode("utf-8"))
            if len(parsed)!=len(batch):raise RuntimeError("Parser result count mismatch")
            for (row,key,_),value in zip(batch,parsed):
                row["result"]=value;put(key,value)
    symbols=[];imports=[];diagnostics=[];ns=ni=ne=0;truncated=False;q=query.lower()
    for row in rows:
        value=row["result"];p=row["path"];ne+=value["error_count"];truncated|=value["truncated"]
        for s in value["symbols"]:
            if not q or q in s["qualified"].lower():
                ns+=1
                if len(symbols)<limit:symbols.append({"path":p,**s})
        for m in value["imports"]:
            if not q or q in m["module"].lower():
                ni+=1
                if len(imports)<limit:imports.append({"path":p,**m,"module":m["module"][:240]})
        for d in value["errors"]:
            if len(diagnostics)<50:diagnostics.append({"path":p,**d})
    return {"files_scanned":len(rows),"cache_hits":hits,"files_parsed":len(miss),"bytes_read":total,
        "symbols":symbols,"imports":imports,"symbol_matches":ns,"import_matches":ni,"error_count":ne,
        "errors":diagnostics,"read_errors":errors[:50],"read_error_count":len(errors),"partial":bool(reason or errors or ne or truncated),
        "reason":reason,"results_truncated":truncated or ns>len(symbols) or ni>len(imports),
        "elapsed_ms":round((time.perf_counter()-start)*1000,2),
        "note":"Content hashes require rereading files. Only AST metadata is cached in memory, bounded by serialized size and entry count. No persistent cache or project code execution. Compiler identity uses metadata; use_cache=false forces reparse."}
