import pytest
from kairo_pc_full.ts_index import inspect_ts,MAX_SOURCE_BYTES

def test_real_parser(tmp_path):
    (tmp_path/"app.tsx").write_text('import {x} from "./core";\ninterface Props {name:string}\nclass Engine { run(){return 1;} }\nconst View = () => <div>Hello</div>;\nexport type Mode = "live" | "replay";\n',encoding="utf-8")
    (tmp_path/"lib.js").write_text('throw new Error("must never execute");\nfunction run() {}\nconst lazy = () => import("./lazy");',encoding="utf-8")
    r=inspect_ts(str(tmp_path))
    assert r["files_scanned"]==2 and not r["partial"],r
    names={s["qualified"] for s in r["symbols"]}
    assert {"Props","Engine","Engine.run","View","Mode","run","lazy"}<=names
    assert {x["module"] for x in r["imports"]}=={"./core","./lazy"}

def test_syntax_and_skip(tmp_path):
    (tmp_path/"bad.ts").write_text("function broken( {")
    p=tmp_path/"node_modules";p.mkdir();(p/"ignored.ts").write_text("function ignored() {}")
    r=inspect_ts(str(tmp_path))
    assert r["files_scanned"]==1 and r["partial"] and r["error_count"]>0

def test_limit_query(tmp_path):
    (tmp_path/"a.ts").write_text("function replay(){}\nfunction replayOther(){}")
    r=inspect_ts(str(tmp_path),"replay",limit=1)
    assert r["symbol_matches"]==2 and len(r["symbols"])==1 and r["results_truncated"]

def test_size(tmp_path):
    (tmp_path/"big.ts").write_bytes(b"//"+b"a"*MAX_SOURCE_BYTES)
    r=inspect_ts(str(tmp_path))
    assert r["files_scanned"]==0 and r["partial"] and r["read_errors"][0]["status"]=="oversize"

@pytest.mark.parametrize("kw",[{"root":"."},{"limit":0},{"max_files":1001},{"query":"a"*121}])
def test_invalid(tmp_path,kw):
    with pytest.raises(ValueError):inspect_ts(**({"root":str(tmp_path)}|kw))
