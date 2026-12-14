import pytest
import kairo_dashboard as d

@pytest.fixture(autouse=True)
def fixtures(monkeypatch,tmp_path):
    monkeypatch.setattr(d.core,"AUDIT",tmp_path/"audit.jsonl")
    monkeypatch.setattr(d.v3,"monitoring",lambda:{"cpu_percent":5.5,"cpu_logical":16,
        "ram_total":16*1024**3,"ram_available":8*1024**3,"ram_percent":50,
        "disk_percent":20,"disk_free":100*1024**3})
    monkeypatch.setattr(d.v3,"gpu",lambda:{"available":True,"rows":[["GPU","0","100","6144","45"]]})
    monkeypatch.setattr(d.v3,"terminal_status",lambda:{"processes":[{"name":"KAIRO-Terminal.exe"}]})
    monkeypatch.setattr(d.queue_v3,"listing",lambda limit:[{"status":"starting"},{"status":"running"},
        {"status":"queued"},{"status":"interrupted"},{"status":"state_unavailable"},{"status":"completed"}])

def fail(*args):raise OSError("fixture")

def test_snapshot():
    r=d.collect_snapshot()
    assert r["cards"]["cpu"][0]==5.5 and r["cards"]["gpu"][0]==0
    assert r["terminal"]==(True,False)
    assert r["queues"]=={"active":3,"uncertain":2,"sampled":6}
    assert not r["errors"]

def test_queue_error_not_zero(monkeypatch):
    monkeypatch.setattr(d.queue_v3,"listing",fail)
    r=d.collect_snapshot()
    assert r["queues"] is None and r["terminal"]==(True,False)
    assert "Queues: OSError" in r["errors"]

def test_system_error_independent(monkeypatch):
    monkeypatch.setattr(d.v3,"monitoring",fail)
    r=d.collect_snapshot()
    assert r["cards"]["cpu"][0] is None and r["cards"]["gpu"][0]==0
    assert r["queues"]["active"]==3

@pytest.mark.parametrize("value",["N/A","nan","inf","-1","101",None])
def test_bad_gpu_value(monkeypatch,value):
    monkeypatch.setattr(d.v3,"gpu",lambda:{"available":True,"rows":[["GPU",value,"0","6144","45"]]})
    r=d.collect_snapshot()
    assert r["cards"]["gpu"][0] is None and r["cards"]["cpu"][0]==5.5
    assert r["errors"]

def test_terminal_error_independent(monkeypatch):
    monkeypatch.setattr(d.v3,"terminal_status",fail)
    r=d.collect_snapshot()
    assert r["terminal"] is None and r["queues"]["active"]==3

def test_empty_queues_is_distinct(monkeypatch):
    monkeypatch.setattr(d.queue_v3,"listing",lambda limit:[])
    r=d.collect_snapshot()
    assert r["queues"]=={"active":0,"uncertain":0,"sampled":0}
    assert not r["errors"]


def test_uncertain_flag_on_active_and_error_counted(monkeypatch):
    monkeypatch.setattr(d.queue_v3,"listing",lambda limit:[
        {"status":"running","outcome_uncertain":True},
        {"status":"error","outcome_uncertain":True},
        {"status":"interrupted","outcome_uncertain":True},
        {"status":"failed"}])
    r=d.collect_snapshot()
    assert r["queues"]["uncertain"]==3
    assert r["queue_failures"]==2


def test_bad_cpu_does_not_hide_valid_ram_disk(monkeypatch):
    monkeypatch.setattr(d.v3,"monitoring",lambda:{"cpu_percent":float("nan"),"cpu_logical":16,
        "ram_total":16*1024**3,"ram_available":8*1024**3,"ram_percent":50,
        "disk_percent":20,"disk_free":100*1024**3})
    r=d.collect_snapshot()
    assert r["cards"]["cpu"][0] is None
    assert r["cards"]["ram"][0]==50 and r["cards"]["disk"][0]==20


def test_gpu_invalid_memory_is_unavailable(monkeypatch):
    monkeypatch.setattr(d.v3,"gpu",lambda:{"available":True,"rows":[["GPU","5","9999","6144","45"]]})
    r=d.collect_snapshot()
    assert r["cards"]["gpu"][0] is None


def test_worker_failure_produces_result(monkeypatch):
    import queue
    monkeypatch.setattr(d,"collect_snapshot",fail)
    q=queue.Queue()
    d.collect_into(q)
    result=q.get_nowait()
    assert result["snapshot"] is None and result["error"]=="OSError"


def test_audit_summary_and_local_export(tmp_path):
    import json
    path=tmp_path/"audit.jsonl"
    stamp="2026-12-08T17:00:00+00:00"
    entries=[{"time":stamp,"event":"command_finished","exit_code":7,"command":"PRIVATE_MARKER"},
             {"time":stamp,"event":"read_text","path":"PRIVATE_MARKER"},
             {"time":stamp,"event":"PRIVATE_MARKER"}]
    path.write_text("\n".join(map(json.dumps,entries))+"\n{bad\n",encoding="utf-8")
    r=d.collect_snapshot()
    assert r["audit"]["sampled"]==3 and r["audit"]["malformed"]==1
    assert r["audit"]["failed"]==1 and r["audit"]["events"][-1]["event"]=="other"
    dest=tmp_path/"snapshot.json"
    d.export_snapshot(r,dest)
    payload=dest.read_text(encoding="utf-8")
    assert "PRIVATE_MARKER" not in payload
    obj=json.loads(payload)
    assert obj["schema_version"]==1 and obj["snapshot"]["queues"]["active"]==3


def test_audit_tail_and_incomplete_record(tmp_path):
    import json
    p=tmp_path/"audit.jsonl"
    line=json.dumps({"time":"2026-12-08T17:00:00+00:00","event":"read_text","payload":"x"*1000})+"\n"
    p.write_text(line*300+"{incomplete",encoding="utf-8")
    r=d.summarize_audit(p)
    assert r["tail_only"] and r["incomplete_record"]
    assert 0<r["sampled"]<300 and len(r["events"])==5
    assert r["malformed"]==0


def test_export_cancel_or_invalid_suffix_preserves_existing(tmp_path):
    p=tmp_path/"existing.txt"
    p.write_text("original")
    with pytest.raises(ValueError):
        d.export_snapshot(d.collect_snapshot(),p)
    assert p.read_text()=="original"


def test_export_failure_keeps_previous_snapshot(tmp_path,monkeypatch):
    p=tmp_path/"existing.json"
    p.write_text("original")
    monkeypatch.setattr(d.v3,"atomic_json",fail)
    with pytest.raises(OSError):d.export_snapshot(d.collect_snapshot(),p)
    assert p.read_text()=="original"


def test_audit_preserves_record_at_exact_tail_boundary(tmp_path,monkeypatch):
    import json
    row=(json.dumps({"time":"2026-12-08T17:00:00+00:00","event":"read_text"})+"\n").encode()
    p=tmp_path/"audit.jsonl"
    p.write_bytes(row*4)
    monkeypatch.setattr(d,"AUDIT_BYTES",len(row)*2)
    r=d.summarize_audit(p)
    assert r["sampled"]==2 and r["tail_only"]


def test_audit_only_incomplete_record_is_flagged(tmp_path,monkeypatch):
    p=tmp_path/"audit.jsonl"
    p.write_bytes(b'{"payload":"'+b"x"*200)
    monkeypatch.setattr(d,"AUDIT_BYTES",100)
    r=d.summarize_audit(p)
    assert r["sampled"]==0 and r["incomplete_record"]


def test_audit_timeout_is_failure(tmp_path):
    import json
    p=tmp_path/"audit.jsonl"
    p.write_text(json.dumps({"time":"2026-12-08T17:00:00+00:00","event":"command_finished","exit_code":0,"timed_out":True})+"\n",encoding="utf-8")
    assert d.summarize_audit(p)["failed"]==1


@pytest.mark.parametrize("available",["false",1,None])
def test_invalid_gpu_availability_not_available(monkeypatch,available):
    monkeypatch.setattr(d.v3,"gpu",lambda:{"available":available,"rows":[["GPU","5","100","6144","45"]]})
    r=d.collect_snapshot()
    assert r["cards"]["gpu"][0] is None and "GPU: ValueError" in r["errors"]
    assert r["cards"]["cpu"][0]==5.5

@pytest.mark.parametrize("flag",["true",1,None])
def test_invalid_queue_uncertainty_not_zero(monkeypatch,flag):
    monkeypatch.setattr(d.queue_v3,"listing",lambda limit:[{"status":"running","outcome_uncertain":flag}])
    r=d.collect_snapshot()
    assert r["queues"] is None and r["queue_failures"] is None
    assert "Queues: ValueError" in r["errors"] and r["cards"]["cpu"][0]==5.5


@pytest.mark.parametrize("extra",[
    {"exit_code":"7"},{"exit_code":True},{"timed_out":"true"},
    {"timed_out":1},{"cleanup_incomplete":1},{"cleanup_incomplete":None},
])
def test_invalid_audit_outcome_is_malformed(tmp_path,extra):
    import json
    p=tmp_path/"audit.jsonl"
    row={"time":"2026-12-09T00:00:00+00:00","event":"command_finished"}
    p.write_text(json.dumps({**row,**extra})+"\n"+json.dumps({**row,"exit_code":7})+"\n",encoding="utf-8")
    result=d.summarize_audit(p)
    assert result["sampled"]==1 and result["malformed"]==1 and result["failed"]==1

@pytest.mark.parametrize("started,now,expected",[
    (1,1,True),(1,11,True),(1,11.001,False),(2,1,False),
    (None,1,False),(1,float("nan"),False),(float("inf"),1,False),
    (True,1,False),
])
def test_snapshot_monotonic_freshness(started,now,expected):
    assert d.snapshot_fresh(started,now) is expected


def test_gpu_and_system_collection_overlap(monkeypatch):
    import threading
    gpu_started=threading.Event()
    system_started=threading.Event()
    original_system=d.v3.monitoring
    original_gpu=d.v3.gpu
    def gpu():
        gpu_started.set()
        assert system_started.wait(2)
        return original_gpu()
    def system():
        system_started.set()
        assert gpu_started.wait(2)
        return original_system()
    monkeypatch.setattr(d.v3,"gpu",gpu)
    monkeypatch.setattr(d.v3,"monitoring",system)
    r=d.collect_snapshot()
    assert not r["errors"] and r["cards"]["cpu"][0]==5.5 and r["cards"]["gpu"][0]==0

def test_parallel_gpu_failure_preserves_system_and_releases_thread(monkeypatch):
    import threading
    monkeypatch.setattr(d.v3,"gpu",fail)
    r=d.collect_snapshot()
    assert r["cards"]["cpu"][0]==5.5 and r["cards"]["gpu"][0] is None
    assert "GPU: OSError" in r["errors"]
    assert not any(t.name.startswith("kairo-dashboard-gpu") for t in threading.enumerate())
