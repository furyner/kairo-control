from kairo_pc_full.ts_index import inspect_ts,MAX_SOURCE_BYTES
from kairo_pc_full.ts_cache import inspect_cached

def test_large_source_coverage(tmp_path):
    p=tmp_path/"large.ts"
    p.write_bytes(b"//"+b"a"*540000+b"\nexport function catalogFixture() {}\n")
    a=inspect_ts(str(tmp_path),"catalogFixture")
    b=inspect_cached(str(tmp_path),"catalogFixture",use_cache=False)
    c=inspect_cached(str(tmp_path),"catalogFixture")
    assert all(r["files_scanned"]==1 and not r["partial"] for r in (a,b,c))
    assert a["symbols"]==b["symbols"]==c["symbols"]
    assert len(a["symbols"])==1 and c["cache_hits"]==1

def test_cached_oversize(tmp_path):
    (tmp_path/"large.ts").write_bytes(b"//"+b"a"*MAX_SOURCE_BYTES)
    r=inspect_cached(str(tmp_path))
    assert r["files_scanned"]==0 and r["partial"]
    assert r["read_errors"][0]["status"]=="oversize"
