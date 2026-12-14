import pytest
from kairo_pc_full.ts_index import inspect_ts
from kairo_pc_full.ts_cache import inspect_cached

@pytest.mark.parametrize("query,expected_symbols,expected_imports",[
    ("strasse",0,0),("stra\u00dfe",1,0),("needle",0,1),("nested",1,0)
])
def test_index_parity(tmp_path,query,expected_symbols,expected_imports):
    (tmp_path/"example.ts").write_text(
        "export function Stra\u00dfe() {}\nimport './"+"x"*245+"needle';\nclass A"+"z"*205+" { nested() {} }",encoding="utf-8")
    a=inspect_ts(str(tmp_path),query)
    b=inspect_cached(str(tmp_path),query,use_cache=False)
    c=inspect_cached(str(tmp_path),query)
    for k in ("symbols","imports","symbol_matches","import_matches","error_count"):
        assert a[k]==b[k]==c[k],k
    assert a["symbol_matches"]==expected_symbols
    assert a["import_matches"]==expected_imports
    assert c["cache_hits"]==1
    assert all(len(x["module"])<=240 for x in b["imports"])


@pytest.mark.parametrize("indexer",[inspect_ts,inspect_cached])
def test_short_source_read_is_not_complete(tmp_path,monkeypatch,indexer):
    from pathlib import Path
    from io import BytesIO
    p=tmp_path/"fixture.ts"
    p.write_bytes(b"function alpha(){}\nfunction beta(){}\n")
    original=Path.open
    def short_read(self,*args,**kwargs):
        if self==p and args and args[0]=="rb":
            return BytesIO(b"function alpha(){}\n")
        return original(self,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,"open",short_read)
        r=indexer(str(tmp_path))
        assert r["partial"] and r["files_scanned"]==0
        assert r["read_error_count"]==1
    r=indexer(str(tmp_path))
    assert not r["partial"] and r["files_scanned"]==1
    assert {s["name"] for s in r["symbols"]}=={"alpha","beta"}


@pytest.mark.parametrize("indexer",[inspect_ts,inspect_cached])
def test_ts_type_and_import_equals_dependencies(tmp_path,indexer):
    (tmp_path/"fixture.ts").write_text(
        'import fs = require("node:fs");\n'
        'type T = import("./types").T;\n'
        'type V = typeof import("./values");\n'
        'const x = import("./dynamic");\n'
        'import Alias = Namespace.Member;\n',encoding="utf-8")
    r=indexer(str(tmp_path))
    assert not r["partial"]
    assert r["import_matches"]==4
    assert [(x["module"],x["line"]) for x in r["imports"]]==[
        ("node:fs",1),("./types",2),("./values",3),("./dynamic",4)]
