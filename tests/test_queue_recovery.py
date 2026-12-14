import subprocess,sys
from pathlib import Path
import psutil
import pytest
from kairo_pc_full import queue_v3,v3

@pytest.fixture
def fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(v3,"ROOT",tmp_path)
    q="d"*32
    folder=tmp_path/"queues"/q
    folder.mkdir(parents=True)
    marker=tmp_path/"marker.txt"
    cmd=[sys.executable,"-c",f"from pathlib import Path; Path({str(marker)!r}).open('a').write('one\\n')"]
    v3.atomic_json(folder/"spec.json",{"argv":[cmd,cmd],"cwd":None})
    v3.atomic_json(folder/"state.json",{"status":"queued","completed":0,"total":2,"progress_percent":0})
    return q,folder,marker

def test_duplicate_worker(fixture):
    q,f,m=fixture
    queue_v3.worker(q);queue_v3.worker(q)
    assert m.read_text().splitlines()==["one","one"]
    assert queue_v3.status(q)["status"]=="completed"

def test_claim_refuses_replay(fixture):
    q,f,m=fixture
    (f/"worker.claim").write_text("fixture")
    queue_v3.worker(q)
    assert not m.exists()

def test_legacy_running_not_replayed(fixture):
    q,f,m=fixture
    v3.atomic_json(f/"state.json",{"status":"running","completed":1,"total":2,"progress_percent":50})
    queue_v3.worker(q)
    assert not m.exists()
    assert queue_v3.status(q)["worker_state"]=="unknown"

def test_pid_reuse(fixture):
    q,f,m=fixture
    p=psutil.Process()
    v3.atomic_json(f/"state.json",{"status":"running","completed":1,"total":2,"progress_percent":50,
                   "worker_identity":{"pid":p.pid,"created":p.create_time()-60}})
    r=queue_v3.status(q)
    assert r["status"]=="interrupted" and r["outcome_uncertain"] and r["completed"]==1
    assert v3.load(f/"state.json")["status"]=="running"

def test_live_identity(fixture):
    q,f,m=fixture
    p=psutil.Process()
    v3.atomic_json(f/"state.json",{"status":"running","completed":1,"total":2,"progress_percent":50,
                   "worker_identity":{"pid":p.pid,"created":p.create_time()}})
    r=queue_v3.status(q)
    assert r["status"]=="running" and r["worker_state"]=="alive"

def test_real_interruption_after_checkpoint(fixture):
    q,f,m=fixture
    code=f"""from pathlib import Path
import os
from kairo_pc_full import v3,queue_v3
v3.ROOT=Path({str(f.parent.parent)!r})
original=v3.atomic_json
def write(path,obj):
    original(path,obj)
    if path.name=='state.json' and obj.get('step_completed') and obj.get('completed')==1:
        os._exit(23)
v3.atomic_json=write
queue_v3.worker({q!r})
"""
    r=subprocess.run([sys.executable,"-c",code],capture_output=True,timeout=10)
    assert r.returncode==23,r.stderr
    state=queue_v3.status(q)
    assert state["status"]=="interrupted" and state["completed"]==1
    assert state["outcome_uncertain"] and state["worker_state"]=="gone"
    queue_v3.worker(q)
    assert m.read_text().splitlines()==["one"]
    assert not (f/"2.stdout.log").exists()
    assert queue_v3.cancel(q)["status"]=="interrupted"


@pytest.mark.parametrize("payload",["{bad","[]",'{"status":"running","completed":3,"total":2,"progress_percent":150}',None])
def test_unavailable_state_never_replayed(fixture,payload):
    q,f,m=fixture
    p=f/"state.json"
    if payload is None:p.unlink()
    else:p.write_text(payload,encoding="utf-8")
    r=queue_v3.status(q)
    assert r["status"]=="state_unavailable" and r["outcome_uncertain"]
    assert r["completed"] is None
    queue_v3.worker(q)
    assert not m.exists()
    assert queue_v3.cancel(q)["status"]=="state_unavailable"
    assert not (f/"cancel").exists()
    assert queue_v3.listing()[0]["status"]=="state_unavailable"
    if payload is not None:assert p.read_text(encoding="utf-8")==payload

def test_listing_survives_corrupt_neighbor(fixture):
    q,f,m=fixture
    other=f.parent/("a"*32);other.mkdir()
    (other/"state.json").write_text("{bad")
    (f.parent/"not-a-queue").mkdir()
    result={r["queue_id"]:r["status"] for r in queue_v3.listing()}
    assert result=={q:"queued","a"*32:"state_unavailable"}


@pytest.mark.parametrize("kind,done,percent",[("queued",1,50),("starting",1,50),("completed",1,50)])
def test_inconsistent_checkpoint_refused(fixture,kind,done,percent):
    q,f,m=fixture
    v3.atomic_json(f/"state.json",{"status":kind,"completed":done,"total":2,"progress_percent":percent})
    assert queue_v3.status(q)["status"]=="state_unavailable"
    queue_v3.worker(q)
    assert not m.exists()

@pytest.mark.parametrize("payload",["{bad","[]","{}",None,"mismatch"])
def test_invalid_spec_no_execution(fixture,payload):
    q,f,m=fixture
    p=f/"spec.json"
    if payload is None:p.unlink()
    elif payload=="mismatch":
        spec=v3.load(p);spec["argv"]=spec["argv"][:1];v3.atomic_json(p,spec)
    else:p.write_text(payload,encoding="utf-8")
    queue_v3.worker(q)
    state=queue_v3.status(q)
    assert state["status"]=="error" and state["completed"]==0 and state["total"]==2
    assert not m.exists()
    queue_v3.worker(q)
    assert not m.exists()


def test_claimed_queue_with_dead_identity_is_interrupted(fixture):
    q,f,m=fixture
    p=psutil.Process()
    v3.atomic_json(f/"worker.claim",{"pid":p.pid,"created":p.create_time()-60})
    r=queue_v3.status(q)
    assert r["status"]=="interrupted" and r["outcome_uncertain"]
    assert r["completed"]==0
    queue_v3.worker(q)
    assert not m.exists()


def test_legacy_claim_reports_uncertain(fixture):
    q,f,m=fixture
    (f/"worker.claim").write_text("12345",encoding="utf-8")
    r=queue_v3.status(q)
    assert r["worker_state"]=="unknown" and r["outcome_uncertain"]
    queue_v3.worker(q)
    assert not m.exists()


@pytest.mark.parametrize("identity",[
    {"pid":True,"created":1.0},
    {"pid":-1,"created":1.0},
    {"pid":1,"created":"invalid"},
    {"pid":1,"created":float("nan")},
])
def test_invalid_worker_identity_is_not_proof_of_death(fixture,identity):
    q,f,m=fixture
    v3.atomic_json(f/"state.json",{"status":"running","completed":0,"total":2,
        "progress_percent":0,"worker_identity":identity})
    r=queue_v3.status(q)
    assert r["worker_state"]=="unknown" and r["outcome_uncertain"]
    assert r["status"]=="running"


@pytest.mark.parametrize("extra",[
    {"step":0},
    {"step":3},
    {"step":2,"step_completed":True},
    {"step":1,"step_completed":"yes"},
])
def test_invalid_step_checkpoint_is_unavailable(fixture,extra):
    q,f,m=fixture
    v3.atomic_json(f/"state.json",{"status":"running","completed":0,"total":2,
        "progress_percent":0,**extra})
    r=queue_v3.status(q)
    assert r["status"]=="state_unavailable" and r["outcome_uncertain"]


def test_queue_failure_during_checkpoint_has_uncertain_outcome(fixture,monkeypatch):
    q,f,m=fixture
    original=v3.atomic_json
    def fail_checkpoint(path,obj):
        if path.name=="state.json" and obj.get("step_completed"):
            raise OSError("fixture checkpoint failure")
        original(path,obj)
    monkeypatch.setattr(v3,"atomic_json",fail_checkpoint)
    queue_v3.worker(q)
    r=queue_v3.status(q)
    assert r["status"]=="error" and r["outcome_uncertain"]
    assert m.read_text().splitlines()==["one"]
    queue_v3.worker(q)
    assert m.read_text().splitlines()==["one"]


def test_real_interruption_before_first_checkpoint(fixture):
    q,f,m=fixture
    code=f"""from pathlib import Path
import os
from kairo_pc_full import v3,queue_v3
v3.ROOT=Path({str(f.parent.parent)!r})
original=v3.atomic_json
def write(path,obj):
    if path.name=='state.json' and obj.get('status')=='starting':
        os._exit(24)
    original(path,obj)
v3.atomic_json=write
queue_v3.worker({q!r})
"""
    r=subprocess.run([sys.executable,"-c",code],capture_output=True,timeout=10)
    assert r.returncode==24,r.stderr
    assert v3.load(f/"state.json")["status"]=="queued"
    s=queue_v3.status(q)
    assert s["status"]=="interrupted" and s["worker_state"]=="gone"
    assert s["outcome_uncertain"] and s["completed"]==0
    queue_v3.worker(q)
    assert not m.exists()


def test_claim_with_live_identity_is_not_interrupted(fixture):
    q,f,m=fixture
    p=psutil.Process()
    v3.atomic_json(f/"worker.claim",{"pid":p.pid,"created":p.create_time()})
    s=queue_v3.status(q)
    assert s["status"]=="queued" and s["worker_state"]=="alive"
    queue_v3.worker(q)
    assert not m.exists()


def test_real_cancel_during_isolated_step(fixture):
    import time
    q,f,m=fixture
    spec=v3.load(f/"spec.json")
    started=f.parent.parent/"child-started.txt"
    spec["argv"][0]=[sys.executable,"-c",
        f"from pathlib import Path; import time; Path({str(started)!r}).write_text('started'); time.sleep(15)"]
    v3.atomic_json(f/"spec.json",spec)
    code=f"from pathlib import Path; import runpy,sys; from kairo_pc_full import v3; v3.ROOT=Path({str(f.parent.parent)!r}); sys.argv=['queue_v3',{q!r}]; runpy.run_module('kairo_pc_full.queue_v3',run_name='__main__')"
    proc=subprocess.Popen([sys.executable,"-c",code],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+8
        while not started.exists() and proc.poll() is None and time.monotonic()<deadline:
            time.sleep(.02)
        assert started.exists()
        children=psutil.Process(proc.pid).children(recursive=True)
        assert children
        t=time.monotonic()
        queue_v3.cancel(q)
        proc.wait(timeout=8)
        s=queue_v3.status(q)
        assert s["status"]=="cancelled" and s["completed"]==0
        assert s["process_tree_contained"] is True
        assert not (f/"2.stdout.log").exists() and not m.exists()
        assert all(not c.is_running() for c in children)
        print("cancel fixture elapsed ms",round((time.monotonic()-t)*1000,2))
    finally:
        if proc.poll() is None:
            # Request cancellation of our own fixture rather than touching other jobs.
            queue_v3.cancel(q)
            proc.wait(timeout=20)


@pytest.mark.skipif(sys.platform!="win32",reason="Windows Job Object contract")
def test_worker_crash_cleans_owned_child_tree(fixture):
    import time
    q,f,m=fixture
    ready=f.parent.parent/"tree-ready.txt"
    child_code=f"""import subprocess,sys,time,os
from pathlib import Path
g=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"])
Path({str(ready)!r}).write_text(str(os.getpid())+","+str(g.pid))
time.sleep(30)
"""
    spec=v3.load(f/"spec.json")
    spec["argv"][0]=[sys.executable,"-c",child_code]
    v3.atomic_json(f/"spec.json",spec)
    code=f"""from pathlib import Path
import runpy,sys
from kairo_pc_full import v3
v3.ROOT=Path({str(f.parent.parent)!r})
sys.argv=['queue_v3',{q!r}]
runpy.run_module('kairo_pc_full.queue_v3',run_name='__main__')
"""
    worker=subprocess.Popen([sys.executable,"-c",code],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    owned=[]
    sentinel=subprocess.Popen([getattr(sys,"_base_executable",sys.executable),"-c","import time; time.sleep(30)"])
    try:
        deadline=time.monotonic()+8
        while not ready.exists() and worker.poll() is None and time.monotonic()<deadline:
            time.sleep(.02)
        assert ready.exists()
        identity=v3.load(f/"state.json")["worker_identity"]
        real_worker=psutil.Process(identity["pid"])
        assert real_worker.create_time()==identity["created"]
        assert real_worker.pid==worker.pid or real_worker.pid in {x.pid for x in psutil.Process(worker.pid).children(recursive=True)}
        owned=real_worker.children(recursive=True)
        assert len(owned)>=2
        assert set(map(int,ready.read_text().split(",")))<={x.pid for x in owned}
        started=time.monotonic()
        real_worker.kill()
        worker.wait(timeout=5)
        _,alive=psutil.wait_procs(owned,timeout=3)
        print("crash cleanup ms",round((time.monotonic()-started)*1000,2),"remaining",len(alive))
        assert not alive
        assert sentinel.poll() is None
        s=queue_v3.status(q)
        assert s["status"]=="interrupted" and s["completed"]==0 and s["outcome_uncertain"]
        queue_v3.worker(q)
        assert not m.exists() and not (f/"2.stdout.log").exists()
    finally:
        if worker.poll() is None:
            try: owned.extend(psutil.Process(worker.pid).children(recursive=True))
            except psutil.NoSuchProcess: pass
            worker.kill()
            worker.wait(timeout=5)
        for c in owned:
            try:
                if c.is_running(): c.terminate()
            except psutil.NoSuchProcess: pass
        psutil.wait_procs(owned,timeout=5)
        sentinel.terminate()
        sentinel.wait(timeout=5)


@pytest.mark.skipif(sys.platform!="win32",reason="Windows Job Object contract")
@pytest.mark.parametrize("fail",[False,True])
def test_dedicated_contained_worker_normal_exit(fixture,fail):
    q,f,m=fixture
    if fail:
        spec=v3.load(f/"spec.json")
        spec["argv"][0]=[sys.executable,"-c","raise SystemExit(7)"]
        v3.atomic_json(f/"spec.json",spec)
    code=f"""from pathlib import Path
import runpy,sys
from kairo_pc_full import v3
v3.ROOT=Path({str(f.parent.parent)!r})
sys.argv=['queue_v3',{q!r}]
runpy.run_module('kairo_pc_full.queue_v3',run_name='__main__')
"""
    p=subprocess.run([sys.executable,"-c",code],capture_output=True,timeout=10)
    assert p.returncode==0,p.stderr
    s=queue_v3.status(q)
    assert s["process_tree_contained"] is True
    assert s["status"]==("failed" if fail else "completed")
    assert s["completed"]==(0 if fail else 2)
    if fail: assert s["exit_code"]==7 and not m.exists()
    else: assert m.read_text().splitlines()==["one","one"]


def test_containment_setup_failure_does_not_run_command(fixture,monkeypatch):
    q,f,m=fixture
    def fail(): raise OSError("fixture containment failure")
    monkeypatch.setattr(queue_v3,"_contain_dedicated_worker",fail)
    queue_v3.worker(q,contain_process_tree=True)
    s=queue_v3.status(q)
    assert s["status"]=="error" and s["completed"]==0
    assert not s["process_tree_contained"] and not s["outcome_uncertain"]
    assert not m.exists()


@pytest.mark.parametrize("extra",[
    {"queue_id":"wrong"},{"worker_state":"alive"},{"cancel_requested":False},
    {"last_persisted_status":"completed"},{"outcome_uncertain":"false"},
    {"process_tree_contained":1},
])
def test_corrupt_derived_state_metadata_refused(fixture,extra):
    q,f,m=fixture
    state={"status":"completed","completed":2,"total":2,"progress_percent":100,**extra}
    v3.atomic_json(f/"state.json",state)
    r=queue_v3.status(q)
    assert r["queue_id"]==q and r["status"]=="state_unavailable"
    assert r["outcome_uncertain"] is True and r["completed"] is None
    assert v3.load(f/"state.json")==state and not m.exists()
