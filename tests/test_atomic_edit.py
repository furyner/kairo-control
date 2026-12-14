import hashlib,os
import pytest
from pathlib import Path
from kairo_pc_full.atomic_edit import preview,apply
from kairo_pc_full import atomic_edit

def setup(tmp_path,raw=b"alpha\r\nbeta\r\n"):
    p=tmp_path/"sample.ts";p.write_bytes(raw)
    return p

def test_preview(tmp_path):
    p=setup(tmp_path)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    assert "-beta" in r["diff"] and "+gamma" in r["diff"]
    assert r["before_sha256"]==hashlib.sha256(p.read_bytes()).hexdigest()
    assert len(list(tmp_path.iterdir()))==1

def test_apply_backup_bom_crlf(tmp_path):
    raw=b"\xef\xbb\xbfalpha\r\nbeta\r\n"
    p=setup(tmp_path,raw)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    out=apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert out["verified"] and p.read_bytes()==b"\xef\xbb\xbfalpha\r\ngamma\r\n"
    assert Path(out["backup"]).read_bytes()==raw
    assert not list(tmp_path.glob("*.tmp"))

def test_conflict(tmp_path):
    p=setup(tmp_path)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    p.write_bytes(b"other\r\nbeta\r\n")
    with pytest.raises(RuntimeError,match="hash conflict"):
        apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"other\r\nbeta\r\n"
    assert len(list(tmp_path.iterdir()))==1

@pytest.mark.parametrize("old,new",[("missing","new"),("","new"),("alpha","alpha")])
def test_invalid_replacement(tmp_path,old,new):
    p=setup(tmp_path)
    with pytest.raises(ValueError):preview(str(tmp_path),p.name,old,new)

def test_ambiguous(tmp_path):
    p=setup(tmp_path,b"alpha alpha")
    with pytest.raises(ValueError):preview(str(tmp_path),p.name,"alpha","beta")

@pytest.mark.parametrize("name",["../sample.ts","C:/sample.ts",".env","node_modules/a.ts","a.txt","sample.ts:stream"])
def test_path_scope(tmp_path,name):
    with pytest.raises(ValueError):preview(str(tmp_path),name,"a","b")

def test_failed_replace_preserves_source(tmp_path,monkeypatch):
    p=setup(tmp_path);r=preview(str(tmp_path),p.name,"beta","gamma")
    def fail(*args):raise OSError("simulated replacement failure")
    monkeypatch.setattr(atomic_edit.os,"replace",fail)
    with pytest.raises(OSError):apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    assert len(list(tmp_path.glob("*.bak")))==1 and not list(tmp_path.glob("*.tmp"))

def test_restore_by_reverse_edit(tmp_path):
    p=setup(tmp_path);r=preview(str(tmp_path),p.name,"beta","gamma")
    out=apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    restored=apply(str(tmp_path),p.name,"gamma","beta",out["after_sha256"])
    assert restored["after_sha256"]==r["before_sha256"] and p.read_bytes()==b"alpha\r\nbeta\r\n"

def test_conflict_before_replace(tmp_path,monkeypatch):
    p=setup(tmp_path);r=preview(str(tmp_path),p.name,"beta","gamma")
    original=atomic_edit.write_temp
    def changed(parent,data,metadata=None):
        temp=original(parent,data,metadata)
        p.write_bytes(b"external\r\nchange\r\n")
        return temp
    monkeypatch.setattr(atomic_edit,"write_temp",changed)
    with pytest.raises(RuntimeError,match="changed before replacement"):
        apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"external\r\nchange\r\n"
    assert len(list(tmp_path.glob("*.bak")))==1 and not list(tmp_path.glob("*.tmp"))


def test_overlapping_occurrences(tmp_path):
    p=setup(tmp_path,b"aaa")
    with pytest.raises(ValueError):preview(str(tmp_path),p.name,"aa","b")

def test_profile_scope():
    from kairo_pc_v3_tools import V3_TOOLS,profile_tools
    read={x.__name__ for x in profile_tools(V3_TOOLS,"read")}
    full={x.__name__ for x in profile_tools(V3_TOOLS,"full")}
    assert "pc_atomic_preview" in read
    assert "pc_atomic_apply" not in read and "pc_atomic_apply" in full


def test_preview_short_read_refused(tmp_path,monkeypatch):
    from io import BytesIO
    p=setup(tmp_path)
    original=Path.open
    def short_read(self,*args,**kwargs):
        if self==p and args and args[0]=="rb":
            return BytesIO(b"alpha")
        return original(self,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,"open",short_read)
        with pytest.raises(RuntimeError,match="File changed during read"):
            preview(str(tmp_path),p.name,"alpha","gamma")
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    assert len(list(tmp_path.iterdir()))==1


def test_apply_short_read_refused(tmp_path,monkeypatch):
    from io import BytesIO
    p=setup(tmp_path)
    original=Path.open
    def short_read(self,*args,**kwargs):
        if self==p and args and args[0]=="rb":
            return BytesIO(b"alpha")
        return original(self,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,"open",short_read)
        with pytest.raises(RuntimeError,match="File changed during read"):
            apply(str(tmp_path),p.name,"alpha","gamma",hashlib.sha256(b"alpha").hexdigest())
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    assert len(list(tmp_path.iterdir()))==1

@pytest.mark.skipif(os.name!="nt",reason="Windows NTFS metadata")
def test_ntfs_metadata_preserved_apply_restore(tmp_path):
    import win32security as sec
    from kairo_pc_full.atomic_edit import restore,metadata_snapshot,metadata_matches
    p=setup(tmp_path)
    Path(str(p)+":KAIROFixture").write_bytes(b"fixture stream")
    mask=sec.DACL_SECURITY_INFORMATION
    sd=sec.GetFileSecurity(str(p),mask)
    acl=sd.GetSecurityDescriptorDacl()
    acl.AddAccessAllowedAce(sec.ACL_REVISION,1,sec.CreateWellKnownSid(sec.WinWorldSid,None))
    sd.SetSecurityDescriptorDacl(1,acl,0)
    sec.SetFileSecurity(str(p),mask,sd)
    meta=metadata_snapshot(p)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    a=apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert metadata_matches(meta,metadata_snapshot(p))
    assert metadata_matches(meta,metadata_snapshot(Path(a["backup"])))
    rr=restore(str(tmp_path),p.name,Path(a["backup"]).name,a["after_sha256"],a["before_sha256"])
    assert rr["verified"] and metadata_matches(meta,metadata_snapshot(p))
    assert metadata_matches(meta,metadata_snapshot(Path(rr["backup"])))

@pytest.mark.skipif(os.name!="nt",reason="Windows sharing semantics")
def test_existing_write_handle_refused(tmp_path):
    import win32file,win32con
    p=setup(tmp_path);r=preview(str(tmp_path),p.name,"beta","gamma")
    h=win32file.CreateFile(str(p),win32con.GENERIC_WRITE,win32con.FILE_SHARE_READ|win32con.FILE_SHARE_WRITE|win32con.FILE_SHARE_DELETE,None,win32con.OPEN_EXISTING,0,None)
    try:
        with pytest.raises(Exception):
            apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
        assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    finally:h.Close()


@pytest.mark.skipif(os.name!="nt",reason="Windows NTFS")
def test_external_metadata_change_before_replace(tmp_path,monkeypatch):
    p=setup(tmp_path)
    stream=Path(str(p)+":KAIROFixture");stream.write_bytes(b"before")
    r=preview(str(tmp_path),p.name,"beta","gamma")
    original=atomic_edit.write_temp
    def changed(parent,data,metadata=None):
        result=original(parent,data,metadata)
        stream.write_bytes(b"external change")
        return result
    monkeypatch.setattr(atomic_edit,"write_temp",changed)
    with pytest.raises(RuntimeError,match="changed before replacement"):
        apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"
    assert stream.read_bytes()==b"external change"
    assert len(list(tmp_path.glob("*.bak")))==1
    assert not list(tmp_path.glob("*.tmp"))


def test_external_same_bytes_replacement_refused(tmp_path,monkeypatch):
    p=setup(tmp_path)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    original=atomic_edit.write_temp
    before=p.stat()
    def swapped(parent,data,metadata=None):
        temp=original(parent,data,metadata)
        other=p.with_name("external.py")
        other.write_bytes(p.read_bytes())
        os.utime(other,ns=(before.st_atime_ns,before.st_mtime_ns))
        os.replace(other,p)
        assert p.stat().st_ino!=before.st_ino
        return temp
    monkeypatch.setattr(atomic_edit,"write_temp",swapped)
    with pytest.raises(RuntimeError,match="changed before replacement"):
        apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"

def test_external_same_bytes_revision_change_refused(tmp_path,monkeypatch):
    p=setup(tmp_path)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    original=atomic_edit.write_temp
    def touched(parent,data,metadata=None):
        temp=original(parent,data,metadata)
        st=p.stat()
        os.utime(p,ns=(st.st_atime_ns,st.st_mtime_ns+2_000_000_000))
        return temp
    monkeypatch.setattr(atomic_edit,"write_temp",touched)
    with pytest.raises(RuntimeError,match="changed before replacement"):
        apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert p.read_bytes()==b"alpha\r\nbeta\r\n"

@pytest.mark.skipif(os.name!="nt",reason="Windows cross-process mutex")
def test_concurrent_kairo_edit_refused(tmp_path):
    import subprocess,sys,time
    p=setup(tmp_path)
    preview_result=preview(str(tmp_path),p.name,"beta","gamma")
    ready=tmp_path/"ready";release=tmp_path/"release"
    code=r"""
from pathlib import Path
import sys,time
from kairo_pc_full import atomic_edit as a
root=Path(sys.argv[1]);ready=root/"ready";release=root/"release"
original=a._commit
def delayed(*args,**kwargs):
    ready.touch()
    deadline=time.monotonic()+10
    while not release.exists() and time.monotonic()<deadline:time.sleep(.02)
    if not release.exists():raise RuntimeError("fixture timeout")
    return original(*args,**kwargs)
a._commit=delayed
a.apply(str(root),"sample.ts","beta","gamma",sys.argv[2])
"""
    worker=subprocess.Popen([sys.executable,"-c",code,str(tmp_path),preview_result["before_sha256"]])
    try:
        deadline=time.monotonic()+5
        while not ready.exists() and worker.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert ready.exists() and worker.poll() is None
        with pytest.raises(RuntimeError,match="Another KAIRO atomic edit"):
            apply(str(tmp_path),p.name,"beta","delta",preview_result["before_sha256"])
        assert p.read_bytes()==b"alpha\r\nbeta\r\n"
        release.touch()
        assert worker.wait(timeout=5)==0
        assert p.read_bytes()==b"alpha\r\ngamma\r\n"
        with pytest.raises(RuntimeError,match="Source hash conflict"):
            apply(str(tmp_path),p.name,"beta","delta",preview_result["before_sha256"])
        assert len(list(tmp_path.glob("*.bak")))==1
    finally:
        if worker.poll() is None:worker.kill();worker.wait(timeout=5)

@pytest.mark.skipif(os.name!="nt",reason="Windows cross-process mutex")
def test_abandoned_kairo_edit_refused(tmp_path):
    import subprocess,sys,time,win32event
    p=setup(tmp_path);r=preview(str(tmp_path),p.name,"beta","gamma")
    ready=tmp_path/"ready"
    keeper=win32event.CreateMutex(None,False,atomic_edit.MUTEX_NAME)
    code=r"""
from pathlib import Path
import sys,time
from kairo_pc_full.atomic_edit import edit_lock
with edit_lock():
    Path(sys.argv[1]).touch()
    time.sleep(30)
"""
    worker=subprocess.Popen([sys.executable,"-c",code,str(ready)])
    try:
        deadline=time.monotonic()+5
        while not ready.exists() and worker.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert ready.exists() and worker.poll() is None
        worker.kill();worker.wait(timeout=5)
        with pytest.raises(RuntimeError,match="Previous KAIRO atomic edit interrupted"):
            apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
        assert p.read_bytes()==b"alpha\r\nbeta\r\n"
        assert not list(tmp_path.glob("*.bak"))
        fresh=preview(str(tmp_path),p.name,"beta","gamma")
        assert apply(str(tmp_path),p.name,"beta","gamma",fresh["before_sha256"])["verified"]
    finally:
        if worker.poll() is None:worker.kill();worker.wait(timeout=5)
        keeper.Close()


@pytest.mark.skipif(os.name!="nt",reason="Windows sharing semantics")
def test_independent_process_write_handle_conflict(tmp_path):
    import subprocess,sys,time
    p=setup(tmp_path)
    r=preview(str(tmp_path),p.name,"beta","gamma")
    ready=tmp_path/"writer-ready"
    child_code=(
        "import sys,time,win32file,win32con;from pathlib import Path;"
        "h=win32file.CreateFile(sys.argv[1],win32con.GENERIC_WRITE,"
        "win32con.FILE_SHARE_READ|win32con.FILE_SHARE_WRITE|win32con.FILE_SHARE_DELETE,"
        "None,win32con.OPEN_EXISTING,0,None);"
        "Path(sys.argv[2]).write_text('ready');"
        "time.sleep(10);h.Close()"
    )
    child=subprocess.Popen([sys.executable,"-c",child_code,str(p),str(ready)],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+5
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:
            time.sleep(.02)
        assert ready.exists() and child.poll() is None
        with pytest.raises(Exception):
            apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
        assert p.read_bytes()==b"alpha\r\nbeta\r\n"
        assert child.poll() is None
        assert not list(tmp_path.glob("*.tmp"))
    finally:
        if child.poll() is None:child.terminate()
        child.wait(timeout=5)
    result=apply(str(tmp_path),p.name,"beta","gamma",r["before_sha256"])
    assert result["verified"] and p.read_bytes()==b"alpha\r\ngamma\r\n"


def test_different_open_handle_identity_refused(tmp_path,monkeypatch):
    p=setup(tmp_path,b"alpha")
    other=tmp_path/"other.ts"
    other.write_bytes(b"other")
    original=Path.open
    def swapped(self,*args,**kwargs):
        return original(other if self==p else self,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(Path,"open",swapped)
        with pytest.raises(RuntimeError,match="opened handle differs"):
            atomic_edit.read(p)
    assert p.read_bytes()==b"alpha" and other.read_bytes()==b"other"
