import base64, hashlib, os, sys, time
from pathlib import Path
import pytest
from kairo_pc_full import v3, queue_v3, desktop_v3
from kairo_pc_v3_tools import profile_tools, V3_TOOLS
from kairo_pc_tools import PC_TOOLS

def h(x):return hashlib.sha256(x).hexdigest()
def enc(x):return base64.b64encode(x).decode()
@pytest.fixture
def isolated(tmp_path,monkeypatch):
    root=tmp_path/"v3"
    monkeypatch.setattr(v3,"ROOT",root)
    monkeypatch.setattr(v3,"EXPORTS",root/"exports")
    return root

def test_upload_resume_and_integrity(isolated):
    a,b=b"hello",b"world"
    q=v3.upload_begin("file.txt",10,h(a+b))["upload_id"]
    assert v3.upload_chunk(q,0,enc(a),h(a))["next_offset"]==5
    assert v3.upload_chunk(q,0,enc(a),h(a))["duplicate"]
    with pytest.raises(ValueError):v3.upload_chunk(q,4,enc(b),h(b))
    with pytest.raises(ValueError):v3.upload_chunk(q,5,enc(b),h(a))
    with pytest.raises(ValueError):v3.upload_finish(q)
    assert v3.upload_status(q)["next_offset"]==5
    v3.upload_chunk(q,5,enc(b),h(b))
    result=v3.upload_finish(q)
    assert Path(result["path"]).read_bytes()==a+b
    assert result["sha256"]==h(a+b)
    assert v3.upload_finish(q)==result
    assert v3.upload_status(q)["completed"]

@pytest.mark.parametrize("name",["../x","C:\\x","CON","foo.","a/b"])
def test_reject_path(isolated,name):
    with pytest.raises(ValueError):v3.upload_begin(name,0,h(b""))

def test_wrong_final_hash(isolated):
    q=v3.upload_begin("x.txt",1,h(b"x"))["upload_id"]
    v3.upload_chunk(q,0,enc(b"y"),h(b"y"))
    with pytest.raises(ValueError):v3.upload_finish(q)

def test_verified_download(tmp_path):
    p=tmp_path/"file";p.write_bytes(b"abcdef")
    meta=v3.file_manifest(str(p))
    assert meta["sha256"]==h(b"abcdef")
    part=v3.read_verified(str(p),3,3,meta["mtime_ns"])
    assert part["eof"] and part["sha256"]==h(b"def")
    with pytest.raises(ValueError):v3.read_verified(str(p),0,3,meta["mtime_ns"]+1)

def test_backup_versions(isolated,tmp_path):
    p=tmp_path/"source.txt";p.write_text("first")
    a=v3.backup_create(str(p))
    p.write_text("second")
    b=v3.backup_create(str(p))
    assert len(v3.backup_list(str(p)))==2
    assert Path(v3.backup_restore(a["version_id"])["restored_copy"]).read_text()=="first"
    assert p.read_text()=="second"
    (isolated/"versions"/b["version_id"]/"content").write_text("corrupted")
    with pytest.raises(ValueError):v3.backup_restore(b["version_id"])

def test_profiles():
    all_tools=PC_TOOLS+V3_TOOLS
    assert len(profile_tools(all_tools,"full"))==67
    assert profile_tools(all_tools,"off")==()
    for level in ("read","observe"):
        names={f.__name__ for f in profile_tools(all_tools,level)}
        assert not names.intersection({"pc_command","pc_powershell","pc_queue_submit","pc_write_text","pc_drag","pc_ui_invoke","pc_terminate"})
    with pytest.raises(ValueError):profile_tools(all_tools,"bad")

def test_queue_worker(isolated):
    q="a"*32;folder=isolated/"queues"/q;folder.mkdir(parents=True)
    v3.atomic_json(folder/"spec.json",{"argv":[[sys.executable,"-c","print(42)"],[sys.executable,"-c","print(43)"]],"cwd":None})
    v3.atomic_json(folder/"state.json",{"status":"queued","completed":0,"total":2,"progress_percent":0})
    queue_v3.worker(q)
    state=queue_v3.status(q)
    assert state["status"]=="completed" and state["progress_percent"]==100
    assert (folder/"2.stdout.log").read_text().strip()=="43"

def test_queue_cancel_before_start(isolated):
    q="b"*32;folder=isolated/"queues"/q;folder.mkdir(parents=True)
    v3.atomic_json(folder/"spec.json",{"argv":[[sys.executable,"-c","raise Exception()"]],"cwd":None})
    v3.atomic_json(folder/"state.json",{"status":"queued","completed":0,"total":1,"progress_percent":0})
    queue_v3.cancel(q);queue_v3.worker(q)
    assert queue_v3.status(q)["status"]=="cancelled"

def test_queue_failure(isolated):
    q="c"*32;folder=isolated/"queues"/q;folder.mkdir(parents=True)
    v3.atomic_json(folder/"spec.json",{"argv":[[sys.executable,"-c","raise SystemExit(7)"],[sys.executable,"-c","print(1)"]],"cwd":None})
    v3.atomic_json(folder/"state.json",{"status":"queued","completed":0,"total":2,"progress_percent":0})
    queue_v3.worker(q)
    assert queue_v3.status(q)["exit_code"]==7
    assert not (folder/"2.stdout.log").exists()

def test_real_monitors():
    assert desktop_v3.monitors()
    assert all(r["right"]>r["left"] for r in desktop_v3.monitors())

def test_metrics():
    assert 0<=v3.monitoring()["cpu_percent"]<=100

def test_mcp_schema():
    import asyncio,server
    names={t.name for t in asyncio.run(server.mcp.list_tools())}
    assert len(names)==67
    assert {"pc_export_prepare","pc_queue_cancel","pc_ui_find","pc_upload_finish","pc_dep_graph","pc_action_sequence"}.issubset(names)


@pytest.mark.parametrize("damaged", [b"x", b"hello world"])
def test_upload_status_rejects_wrong_completed_size(isolated,damaged):
    data=b"hello"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    v3.upload_chunk(uid,0,enc(data),h(data))
    target=Path(v3.upload_finish(uid)["path"])
    target.write_bytes(damaged)
    with pytest.raises(ValueError,match="Completed export size mismatch"):
        v3.upload_status(uid)
    with pytest.raises(ValueError,match="Completed export size mismatch"):
        v3.upload_finish(uid)
    assert target.read_bytes()==damaged


def test_upload_status_rejects_oversized_partial(isolated):
    data=b"hello"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    part=isolated/"uploads"/uid/"part"
    part.write_bytes(b"oversize")
    with pytest.raises(ValueError,match="Partial upload exceeds declared size"):
        v3.upload_status(uid)
    with pytest.raises(ValueError,match="Partial upload exceeds declared size"):
        v3.upload_chunk(uid,0,enc(data),h(data))
    assert part.read_bytes()==b"oversize"


def test_upload_finish_rejects_same_size_corruption(isolated):
    data=b"hello"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    v3.upload_chunk(uid,0,enc(data),h(data))
    target=Path(v3.upload_finish(uid)["path"])
    target.write_bytes(b"world")
    # Offset status is deliberately cheap; finish rechecks the complete SHA-256.
    assert v3.upload_status(uid)["completed"]
    with pytest.raises(ValueError,match="Completed export integrity failed"):
        v3.upload_finish(uid)


@pytest.mark.parametrize("prefix",[1,3,10])
def test_retry_partial_chunk(isolated,prefix):
    data=b"hello world"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    part=isolated/"uploads"/uid/"part"
    part.write_bytes(data[:prefix])
    assert v3.upload_status(uid)["next_offset"]==prefix
    r=v3.upload_chunk(uid,0,enc(data),h(data))
    assert r["next_offset"]==len(data) and not r["duplicate"]
    assert Path(v3.upload_finish(uid)["path"]).read_bytes()==data

def test_retry_partial_chunk_conflicting_prefix(isolated):
    data=b"hello world"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    part=isolated/"uploads"/uid/"part"
    part.write_bytes(b"bad")
    with pytest.raises(ValueError,match="overlapping bytes differ"):
        v3.upload_chunk(uid,0,enc(data),h(data))
    assert part.read_bytes()==b"bad"


def test_killed_worker_mid_chunk(isolated):
    import subprocess,sys,time
    data=b"0123456789"*1000
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    ready=isolated/"partial-written"
    code=r"""
from pathlib import Path
from kairo_pc_full import v3
import base64,hashlib,sys,time,os
v3.ROOT=Path(sys.argv[1]);v3.EXPORTS=v3.ROOT/"exports"
uid=sys.argv[2];ready=Path(sys.argv[3])
data=b"0123456789"*1000
part=v3.ROOT/"uploads"/uid/"part"
original=Path.open
class InterruptedWriter:
    def __enter__(self):
        self.f=original(part,"ab")
        return self
    def __exit__(self,*args):self.f.close()
    def write(self,data):
        self.f.write(data[:3073]);self.f.flush();os.fsync(self.f.fileno())
        ready.write_text("partial")
        time.sleep(30)
        raise RuntimeError("fixture timeout")
def patched(self,*args,**kwargs):
    if self==part and args and args[0]=="ab":return InterruptedWriter()
    return original(self,*args,**kwargs)
Path.open=patched
v3.upload_chunk(uid,0,base64.b64encode(data).decode(),hashlib.sha256(data).hexdigest())
"""
    worker=subprocess.Popen([sys.executable,"-c",code,str(isolated),uid,str(ready)])
    try:
        deadline=time.monotonic()+8
        while not ready.exists() and worker.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert ready.exists() and worker.poll() is None
        worker.kill();worker.wait(timeout=5)
        assert v3.upload_status(uid)["next_offset"]==3073
        assert v3.upload_chunk(uid,0,enc(data),h(data))["next_offset"]==len(data)
        assert Path(v3.upload_finish(uid)["path"]).read_bytes()==data
    finally:
        if worker.poll() is None:worker.kill();worker.wait(timeout=5)

def test_finish_recovery_after_publish_before_marker(isolated,monkeypatch):
    data=b"fixture"
    uid=v3.upload_begin("fixture.bin",len(data),h(data))["upload_id"]
    v3.upload_chunk(uid,0,enc(data),h(data))
    original=v3.atomic_json
    def interrupt(path,obj):
        if path.name=="complete.json":raise OSError("simulated failure after publication")
        return original(path,obj)
    with monkeypatch.context() as m:
        m.setattr(v3,"atomic_json",interrupt)
        with pytest.raises(OSError,match="after publication"):v3.upload_finish(uid)
    assert v3.upload_status(uid)["completed"]
    r=v3.upload_finish(uid)
    assert Path(r["path"]).read_bytes()==data and r["sha256"]==h(data)
