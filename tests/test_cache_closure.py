import os
from concurrent.futures import ThreadPoolExecutor
from kairo_pc_full.project_index import inspect_project
from kairo_pc_full.ts_cache import inspect_cached

def test_python_preserved_metadata(tmp_path):
    p=tmp_path/"a.py"
    p.write_bytes(b"def aaa(): pass\n")
    inspect_project(str(tmp_path),use_cache=False)
    st=p.stat()
    p.write_bytes(b"def bbb(): pass\n")
    os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
    r=inspect_project(str(tmp_path))
    assert r["cache_hits"]==0 and r["symbols"][0]["name"]=="bbb"

def test_python_encoding_cookie(tmp_path):
    (tmp_path/"a.py").write_bytes("# coding: latin-1\r\ndef caf\xe9(): pass\r\n".encode("latin-1"))
    r=inspect_project(str(tmp_path))
    assert not r["partial"] and r["symbols"][0]["name"]=="caf\xe9"
    assert inspect_project(str(tmp_path))["cache_hits"]==1

def test_python_invalid_encoding(tmp_path):
    (tmp_path/"a.py").write_bytes(b"# coding: nonexistent\ndef x(): pass")
    r=inspect_project(str(tmp_path))
    assert r["partial"] and r["errors"]

def test_parallel_python(tmp_path):
    for i in range(32):
        (tmp_path/f"{i}.py").write_text(f"def name_{i}(): pass")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:inspect_project(str(tmp_path)),range(12)))
    assert all(r["files_scanned"]==32 and r["symbol_matches"]==32 and not r["partial"] for r in results)
    assert inspect_project(str(tmp_path))["cache_hits"]==32

def test_parallel_ts(tmp_path):
    for i in range(16):
        (tmp_path/f"{i}.ts").write_text(f"function name_{i}() {{}}")
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda _:inspect_cached(str(tmp_path)),range(6)))
    assert all(r["files_scanned"]==16 and r["symbol_matches"]==16 and not r["partial"] for r in results)
    p=tmp_path/"0.ts";st=p.stat()
    p.write_text("function name_X() {}")
    os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns))
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda _:inspect_cached(str(tmp_path)),range(6)))
    assert all({s["name"] for s in r["symbols"]}==({"name_X"}|{f"name_{i}" for i in range(1,16)}) for r in results)
