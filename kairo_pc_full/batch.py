"""Bounded, explicit read-only batch requests. No shell, writes, GUI or external sends."""
from __future__ import annotations
from . import core

def inspect_batch(requests: list[dict]) -> dict:
    if not 1 <= len(requests) <= 20:
        raise ValueError("Expected 1-20 operations")
    # Validate all operations before doing any reads. Fixed per-item and total limits.
    specs=[]
    budget=0
    for r in requests:
        if not isinstance(r,dict):
            raise ValueError("Each operation must be an object")
        op=r.get("op")
        fields={
            "status":set(),
            "read_text":{"path","max_chars","encoding"},
            "list_directory":{"path","recursive","limit"},
            "find_files":{"path","glob","recursive","limit"},
        }
        if op not in fields or set(r)-fields[op]-{"op"}:
            raise ValueError("Unknown operation or arguments")
        a={k:v for k,v in r.items() if k!="op"}
        if op!="status" and (not isinstance(a.get("path"),str) or not a["path"]):
            raise ValueError("Explicit path required")
        if op=="read_text":
            n=a.setdefault("max_chars",12000)
            if type(n) is not int or not 1<=n<=50000:raise ValueError("Invalid max_chars")
            if "encoding" in a and not isinstance(a["encoding"],str):raise ValueError("Invalid encoding")
            budget+=n
        elif op in ("list_directory","find_files"):
            n=a.setdefault("limit",100)
            if type(n) is not int or not 1<=n<=500:raise ValueError("Invalid limit")
            if "recursive" in a and type(a["recursive"]) is not bool:raise ValueError("Invalid recursive")
            if "glob" in a and not isinstance(a["glob"],str):raise ValueError("Invalid glob")
            budget+=n*100
        else:budget+=1000
        specs.append((op,a))
    if budget>180000:
        raise ValueError("Batch output budget exceeded; split request")
    mapping={"status":core.status,"read_text":core.read_text,"list_directory":core.list_dir,"find_files":core.find_files}
    rows=[]
    for i,(op,a) in enumerate(specs):
        try:rows.append({"index":i,"op":op,"ok":True,"result":mapping[op](**a)})
        except Exception as e:
            rows.append({"index":i,"op":op,"ok":False,"error_type":type(e).__name__,"error":str(e)[:1000]})
    return {"count":len(rows),"succeeded":sum(r["ok"] for r in rows),"results":rows,
            "all_ok":all(r["ok"] for r in rows)}
