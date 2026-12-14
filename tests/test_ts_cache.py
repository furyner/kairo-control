import os
import pytest
from kairo_pc_full.ts_cache import inspect_cached

def test_reuse_across_queries(tmp_path):
    (tmp_path/"a.ts").write_text("export function alpha(){}\nexport function beta(){}")
    a=inspect_cached(str(tmp_path),"alpha",use_cache=False)
    b=inspect_cached(str(tmp_path),"beta")
    assert a["files_parsed"]==1 and b["cache_hits"]==1 and b["files_parsed"]==0
    assert a["symbols"][0]["name"]=="alpha" and b["symbols"][0]["name"]=="beta"

def test_same_size_preserved_mtime(tmp_path):
    p=tmp_path/"x.ts";p.write_text("function aaa(){}")
    (tmp_path/"y.ts").write_text("function yyy(){}")
    a=inspect_cached(str(tmp_path),use_cache=False)
    st=p.stat();p.write_text("function bbb(){}");os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
    b=inspect_cached(str(tmp_path))
    assert b["files_parsed"]==1 and b["cache_hits"]==1
    assert {s["name"] for s in b["symbols"]}=={"bbb","yyy"}

def test_add_delete(tmp_path):
    p=tmp_path/"x.ts";p.write_text("function old(){}")
    inspect_cached(str(tmp_path),use_cache=False)
    p.unlink();(tmp_path/"y.ts").write_text("function newName(){}")
    r=inspect_cached(str(tmp_path))
    assert r["files_scanned"]==1 and r["files_parsed"]==1 and r["symbols"][0]["name"]=="newName"

def test_diagnostics(tmp_path):
    (tmp_path/"x.ts").write_text("function broken( {")
    r=inspect_cached(str(tmp_path))
    assert r["partial"] and r["error_count"]>0

def test_skip(tmp_path):
    d=tmp_path/"node_modules";d.mkdir();(d/"x.ts").write_text("function ignored(){}")
    (tmp_path/"x.ts").write_text("throw new Error('never execute'); function good(){}")
    r=inspect_cached(str(tmp_path))
    assert r["files_scanned"]==1 and r["symbols"][0]["name"]=="good"

@pytest.mark.parametrize("kw",[{"limit":0},{"max_files":1001},{"use_cache":1},{"root":"."}])
def test_invalid(tmp_path,kw):
    with pytest.raises(ValueError):inspect_cached(**({"root":str(tmp_path)}|kw))
