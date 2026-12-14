import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from kairo_pc_full import core
from kairo_pc_full.batch import inspect_batch

@pytest.fixture(autouse=True)
def isolated(monkeypatch,tmp_path):
    monkeypatch.setenv("KAIRO_FULL_ACCESS","I_ACCEPT_FULL_PC_ACCESS")
    monkeypatch.setattr(core,"AUDIT",tmp_path/"audit.jsonl")

def test_batch_exact_results(tmp_path):
    p=tmp_path/"sample.txt";p.write_text("hello"*20)
    req=[{"op":"status"},{"op":"read_text","path":str(p),"max_chars":12},
         {"op":"list_directory","path":str(tmp_path),"limit":30},
         {"op":"find_files","path":str(tmp_path),"glob":"sample.txt"}]
    b=inspect_batch(req)
    assert b["all_ok"] and b["count"]==4
    assert b["results"][0]["result"]==core.status()
    assert b["results"][1]["result"]==core.read_text(str(p),12)
    assert b["results"][1]["result"]["truncated"]
    assert b["results"][3]["result"]==core.find_files(str(tmp_path),"sample.txt")
    assert [r["index"] for r in b["results"]]==list(range(4))

def test_batch_error_not_skipped(tmp_path):
    p=tmp_path/"exists";p.write_text("ok")
    b=inspect_batch([{"op":"read_text","path":str(tmp_path/"missing")},
                     {"op":"read_text","path":str(p)}])
    assert b["count"]==2 and b["succeeded"]==1 and not b["all_ok"]
    assert b["results"][0]["error_type"]=="FileNotFoundError"
    assert b["results"][1]["result"]["text"]=="ok"

@pytest.mark.parametrize("req",[
    [],[{"op":"command","command":"print(1)"}],[{"op":"status","foo":1}],
    [{"op":"read_text","path":"a","max_chars":50001}],
    [{"op":"read_text","path":"a","max_chars":50000}]*4,
    [{"op":"list_directory","path":"a","recursive":"false"}],
    [{"op":"status"}]*21])
def test_batch_reject_invalid(req):
    with pytest.raises(ValueError):inspect_batch(req)

def test_list_complete(tmp_path):
    d=tmp_path/"tree";d.mkdir()
    for i in range(10):
        sub=d/str(i);sub.mkdir()
        for j in range(10):(sub/f"{j}.txt").write_text("abc")
    result=core.list_dir(str(d),True,5000)
    assert not result["errors"] and not result["truncated"]
    assert len(result["items"])==110
    assert sum(x["is_dir"] for x in result["items"])==10
    assert all(x["size"]==3 for x in result["items"] if not x["is_dir"])
    assert core.list_dir(str(d),True,5)["truncated"]
    assert len(core.list_dir(str(d),False,5000)["items"])==10

def test_audit_concurrent_exact():
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda i:core._log("test",index=i),range(300)))
    rows=[json.loads(line) for line in core.AUDIT.read_text(encoding="utf-8").splitlines()]
    assert sorted(x["index"] for x in rows)==list(range(300))

def test_rotation_no_lost_events():
    for i in range(7):core._log("test",index=i,payload="x"*1024*1024)
    paths=[core.AUDIT,*core.AUDIT.parent.glob("audit.jsonl.*")]
    rows=[json.loads(line) for p in paths for line in p.read_text(encoding="utf-8").splitlines()]
    assert sorted(x["index"] for x in rows)==list(range(7))
