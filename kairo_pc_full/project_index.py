"""Scoped Python source inventory. Parses AST, never imports project modules.
Bounded per-process metadata cache; no source text persisted or returned."""
from __future__ import annotations
import ast,os,stat,time,threading,hashlib
from pathlib import Path
from collections import OrderedDict
SKIP={".git",".hg",".svn",".venv","venv","env","node_modules","__pycache__","dist","build",".pytest_cache",".mypy_cache",".ruff_cache",".idea",".vscode","site-packages"}
CACHE=OrderedDict()
LOCK=threading.RLock()
MAX_CACHE=128

def reparse(st):
    return bool(getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024)) or stat.S_ISLNK(st.st_mode)

class _Visitor(ast.NodeVisitor):
    def __init__(self):
        self.scope=[];self.symbols=[];self.imports=[]
    def visit(self,node):
        return _HANDLERS.get(type(node),ast.NodeVisitor.generic_visit)(self,node)
    def _symbol(self,node,kind):
        self.symbols.append({"name":node.name,"qualified":".".join(self.scope+[node.name]),"kind":kind,
            "line":node.lineno,"end_line":getattr(node,"end_lineno",node.lineno)})
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()
    def visit_FunctionDef(self,node):self._symbol(node,"function")
    def visit_AsyncFunctionDef(self,node):self._symbol(node,"async_function")
    def visit_ClassDef(self,node):self._symbol(node,"class")
    def visit_Import(self,node):
        for n in node.names:self.imports.append({"module":n.name,"line":node.lineno})
    def visit_ImportFrom(self,node):
        self.imports.append({"module":"."*node.level+(node.module or ""),"line":node.lineno})

_HANDLERS={ast.FunctionDef:_Visitor.visit_FunctionDef,ast.AsyncFunctionDef:_Visitor.visit_AsyncFunctionDef,
           ast.ClassDef:_Visitor.visit_ClassDef,ast.Import:_Visitor.visit_Import,ast.ImportFrom:_Visitor.visit_ImportFrom}

def scan_file(p,st,use_cache=True):
    key=str(p)
    stamp=(st.st_mtime_ns,st.st_ctime_ns,st.st_size,st.st_ino)
    if st.st_size>512_000:return {"status":"oversize"},False
    try:
        with p.open("rb") as f:source=f.read(512_001)
        if len(source)>512_000:return {"status":"oversize"},False
        end=p.lstat()
        if reparse(end) or (end.st_mtime_ns,end.st_ctime_ns,end.st_size,end.st_ino)!=stamp or len(source)!=st.st_size:
            return {"status":"changed_during_read"},False
    except OSError:return {"status":"read_error"},False
    content_hash=hashlib.sha256(source).hexdigest()
    with LOCK:
        old=CACHE.get(key) if use_cache else None
        if old and old[0]==content_hash:
            CACHE.move_to_end(key)
            return old[1],True
    try:
        tree=ast.parse(source,filename=p.name)
        visitor=_Visitor()
        visitor.visit(tree)
        symbols=visitor.symbols;imports=visitor.imports
        result={"status":"ok","symbols":symbols[:3000],"imports":imports[:1000],
                "symbols_total":len(symbols),"imports_total":len(imports),"truncated":len(symbols)>3000 or len(imports)>1000}
    except SyntaxError as e:result={"status":"syntax_error","line":e.lineno}
    except (OSError,UnicodeError,ValueError,RecursionError):result={"status":"read_error"}
    try:
        end=p.lstat()
        if reparse(end) or (end.st_mtime_ns,end.st_ctime_ns,end.st_size,end.st_ino)!=stamp:
            return {"status":"changed_during_read"},False
    except OSError:return {"status":"read_error"},False
    with LOCK:
        if result["status"]=="read_error":return result,False
        CACHE[key]=(content_hash,result)
        CACHE.move_to_end(key)
        while len(CACHE)>MAX_CACHE:CACHE.popitem(last=False)
    return result,False

def inspect_project(root,query="",limit=100,max_files=500,use_cache=True):
    if not isinstance(root,str) or not Path(root).is_absolute():raise ValueError("Explicit absolute project path required")
    if not isinstance(query,str) or len(query)>120:raise ValueError("Invalid query")
    if type(limit)!=int or not 1<=limit<=300 or type(max_files)!=int or not 1<=max_files<=1000:raise ValueError("Invalid limits")
    if type(use_cache)!=bool:raise ValueError("Invalid cache option")
    start=time.perf_counter();p=Path(root)
    if not p.is_dir() or p.parent==p:raise ValueError("Select a project directory, not a drive root")
    # Skip links and junctions, including any component of the requested root.
    for parent in [p,*p.parents]:
        if reparse(parent.lstat()):raise ValueError("Linked project roots are not supported")
    p=p.resolve(strict=True)
    todo=[p];files=[];matches=[];imports=[];errors=[];cached=0;parsed=0;dirs=0;entries=0;reason=None;total_matches=0;total_imports=0
    q=query.casefold()
    while todo and not reason:
        folder=todo.pop();dirs+=1
        if dirs>2000:reason="directory_budget";break
        try:
            if reparse(folder.lstat()):continue
            with os.scandir(folder) as it:
                for e in it:
                    entries+=1
                    if entries>30000 or time.perf_counter()-start>5:reason="scan_budget";break
                    if e.name.startswith(".") or e.name.lower() in SKIP:continue
                    try:
                        st=e.stat(follow_symlinks=False)
                        if reparse(st):continue
                        child=Path(e.path)
                        if stat.S_ISDIR(st.st_mode):
                            todo.append(child);continue
                        if not stat.S_ISREG(st.st_mode) or child.suffix.lower()!=".py":continue
                        if len(files)>=max_files:reason="file_budget";break
                        st=child.lstat()
                        if reparse(st) or not stat.S_ISREG(st.st_mode):continue
                        rel=str(child.relative_to(p))
                        r,hit=scan_file(child,st,use_cache)
                        cached+=int(hit);parsed+=int(not hit)
                        files.append({"path":rel,"status":r["status"],"size":st.st_size,"symbols":r.get("symbols_total",0),"imports":r.get("imports_total",0)})
                        if r["status"]!="ok":
                            if len(errors)<50:errors.append({"path":rel,"status":r["status"],"line":r.get("line")})
                            continue
                        if r.get("truncated"):reason="symbol_budget"
                        for sym in r["symbols"]:
                            if not q or q in sym["qualified"].casefold():
                                total_matches+=1
                                if len(matches)<limit:matches.append({"path":rel,**sym})
                        for imp in r["imports"]:
                            if not q or q in imp["module"].casefold():
                                total_imports+=1
                                if len(imports)<limit:imports.append({"path":rel,**imp})
                        if reason:break
                    except OSError:
                        if len(errors)<50:errors.append({"path":e.name,"status":"stat_error"})
        except OSError:
            if len(errors)<50:errors.append({"path":str(folder.relative_to(p)),"status":"directory_error"})
    return {"root":str(p),"files_scanned":len(files),"cache_hits":cached,"files_processed_without_cache":parsed,
            "files":files[:limit],"file_list_truncated":len(files)>limit,"symbols":matches,"symbol_matches":total_matches,
            "imports":imports,"import_matches":total_imports,"errors":errors,"partial":bool(reason or errors),
            "reason":reason,"results_truncated":total_matches>len(matches) or total_imports>len(imports),
            "elapsed_ms":round((time.perf_counter()-start)*1000,2),
            "note":"Python AST only, no source execution. Imports are syntactic names, not resolved dependencies. Cache checks SHA-256 of source bytes on every scan; use_cache=false forces reparse. Concurrent external edits are not an atomic project snapshot. No persistent index. Limits are cooperative."}
