"""Guarded single-source-file edits with preview and verified backup.
Local utility; no code execution, multi-file transaction or elevation."""
from __future__ import annotations
import difflib,hashlib,os,re,stat,tempfile,threading,time,uuid
from pathlib import Path
from contextlib import contextmanager
from .project_index import reparse
LOCK=threading.RLock()
MAX=512000
EXT={".py",".ts",".tsx",".js",".jsx",".rs",".css",".html",".md"}

# Serialize cooperating KAIRO atomic editors within one Windows session.
# One shared mutex also avoids filename aliasing between different instances.
MUTEX_NAME=r"Local\KAIRO_Control_Atomic_Edit_v1"


@contextmanager
def edit_lock():
    with LOCK:
        if os.name!="nt":
            yield
            return
        import win32event
        handle=win32event.CreateMutex(None,False,MUTEX_NAME)
        acquired=False
        try:
            result=win32event.WaitForSingleObject(handle,0)
            if result==win32event.WAIT_TIMEOUT:
                raise RuntimeError("Another KAIRO atomic edit is in progress; retry after a fresh preview")
            acquired=result in (win32event.WAIT_OBJECT_0,win32event.WAIT_ABANDONED)
            if result==win32event.WAIT_ABANDONED:
                raise RuntimeError("Previous KAIRO atomic edit interrupted; inspect source and backups before retry")
            if result!=win32event.WAIT_OBJECT_0:
                raise RuntimeError("Unable to acquire KAIRO atomic edit lock")
            yield
        finally:
            try:
                if acquired:win32event.ReleaseMutex(handle)
            finally:handle.Close()


def digest(data):
    return hashlib.sha256(data).hexdigest()

def locate(root,relative):
    if not isinstance(root,str) or not isinstance(relative,str):raise ValueError("Paths must be strings")
    root=Path(root);rel=Path(relative)
    if not root.is_absolute() or root.parent==root or not root.is_dir():raise ValueError("Explicit project directory required")
    if rel.is_absolute() or rel.drive or not rel.parts or any(p in ("..",".") or p.startswith(".") or ":" in p for p in rel.parts):raise ValueError("Use a relative source path inside project")
    if any(p.lower() in {"node_modules","venv","dist","build","target","__pycache__"} for p in rel.parts):raise ValueError("Generated/dependency paths unsupported")
    p=root/rel
    if p.suffix.lower() not in EXT:raise ValueError("Unsupported source file type")
    for a in [p,*p.parents]:
        if reparse(a.lstat()):raise ValueError("Links and reparse points unsupported")
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1:raise ValueError("Regular non-hardlinked file required")
    return p

def revision(st):
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,
            st.st_mode,st.st_nlink,getattr(st,"st_birthtime_ns",None))


def handle_revision(st):
    # On Windows fstat and path lstat may disagree on ctime immediately
    # after rename. Keep full path revision checks and compare the
    # opened handle using identity, size, mtime, mode and link count.
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,
            st.st_mode,st.st_nlink,getattr(st,"st_birthtime_ns",None))


def read(p):
    before=p.lstat()
    if reparse(before) or not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or before.st_size>MAX:raise ValueError("Unsupported file or size")
    with p.open("rb") as f:
        try:opened=os.fstat(f.fileno())
        except (OSError,ValueError) as exc:raise RuntimeError("File changed during read; handle identity unavailable") from exc
        if handle_revision(opened)!=handle_revision(before) or reparse(opened):
            raise RuntimeError("File changed during read; opened handle differs")
        data=f.read(MAX+1)
        closed_stat=os.fstat(f.fileno())
    after=p.lstat()
    if len(data)!=before.st_size or len(data)>MAX or reparse(after) or revision(before)!=revision(after) or handle_revision(opened)!=handle_revision(closed_stat):raise RuntimeError("File changed during read")
    if b"\0" in data:raise ValueError("Binary files unsupported")
    return data,before

def prepare(root,relative,old,new,expected_sha256=None):
    if not isinstance(old,str) or not old or not isinstance(new,str) or "\0" in old or "\0" in new:raise ValueError("Nonempty old text and text replacement required")
    if len(old)>MAX or len(new)>MAX:raise ValueError("Replacement exceeds budget")
    p=locate(root,relative)
    raw,st=read(p);original=digest(raw)
    if expected_sha256 is not None and expected_sha256!=original:raise RuntimeError("Source hash conflict")
    bom=raw.startswith(b"\xef\xbb\xbf")
    text=raw.decode("utf-8-sig")
    first=text.find(old)
    if first<0 or text.find(old,first+1)>=0:raise ValueError("Old text must match exactly once")
    updated=text.replace(old,new,1)
    out=(b"\xef\xbb\xbf" if bom else b"")+updated.encode("utf-8")
    if len(out)>MAX:raise ValueError("Output exceeds budget")
    if out==raw:raise ValueError("No change")
    diff="".join(difflib.unified_diff(text.splitlines(keepends=True),updated.splitlines(keepends=True),fromfile=relative,tofile=relative, n=3))
    info={"path":relative,"before_sha256":original,"after_sha256":digest(out),"before_bytes":len(raw),"after_bytes":len(out),"diff":diff[:16000],"diff_truncated":len(diff)>16000}
    return p,raw,out,st,info

def preview(root,relative,old,new):
    return prepare(root,relative,old,new)[-1]

def metadata_snapshot(p):
    """Bounded Windows owner/group/DACL and named $DATA stream snapshot.
    No privilege escalation or SACL manipulation. Unsupported metadata fails closed.
    """
    if os.name!="nt":return None
    import win32file,win32security as sec
    mask=sec.OWNER_SECURITY_INFORMATION|sec.GROUP_SECURITY_INFORMATION|sec.DACL_SECURITY_INFORMATION
    sd=sec.GetFileSecurity(str(p),mask)
    sddl=sec.ConvertSecurityDescriptorToStringSecurityDescriptor(sd,sec.SDDL_REVISION_1,mask)
    streams={};total=0
    for size,name in win32file.FindStreams(str(p)):
        if name=="::$DATA":continue
        if not name.startswith(":") or not name.endswith(":$DATA"):
            raise ValueError("Unsupported named stream")
        total+=size
        if total>MAX or len(streams)>=64:raise ValueError("Named stream metadata exceeds budget")
        with Path(str(p)+name).open("rb") as f:data=f.read(size+1)
        if len(data)!=size:raise RuntimeError("Named stream changed during read")
        streams[name]=data
    return sddl,streams,sd


def metadata_matches(a,b):
    return a is None and b is None or a is not None and b is not None and a[:2]==b[:2]


def prepare_secured(p,metadata):
    if metadata is not None:
        import win32security as sec
        sddl,streams,sd=metadata
        if metadata_snapshot(p)[0]!=sddl:
            flags=sec.DACL_SECURITY_INFORMATION
            control=sd.GetSecurityDescriptorControl()[0]
            if control&0x1000:flags|=0x80000000  # PROTECTED_DACL_SECURITY_INFORMATION
            sec.SetFileSecurity(str(p),flags,sd)
        # Check owner/group and DACL before writing any source contents.
        if metadata_snapshot(p)[0]!=sddl:
            raise RuntimeError("Cannot preserve source security descriptor")
def copy_named_streams(p,metadata):
    if metadata is not None:
        for name,content in metadata[1].items():
            with Path(str(p)+name).open("wb") as f:
                if f.write(content)!=len(content):raise OSError("Short named stream write")
                f.flush();os.fsync(f.fileno())
        if not metadata_matches(metadata,metadata_snapshot(p)):
            raise RuntimeError("Source metadata copy verification failed")


def write_secured(p,data,metadata):
    prepare_secured(p,metadata)
    with p.open("r+b") as f:
        if f.write(data)!=len(data):raise OSError("Short source write")
        f.truncate();f.flush();os.fsync(f.fileno())
    copy_named_streams(p,metadata)


def write_temp(parent,data,metadata=None):
    fd,name=tempfile.mkstemp(prefix=".kairo-edit-",suffix=".tmp",dir=parent)
    p=Path(name);os.close(fd)
    try:
        write_secured(p,data,metadata)
        return p
    except BaseException:
        p.unlink(missing_ok=True);raise

def _commit(root,relative,p,raw,out,st,info,start):
    expected_sha256=info["before_sha256"]
    backup=p.with_name(p.name+".kairo-backup-"+uuid.uuid4().hex+".bak")
    metadata=metadata_snapshot(p)
    def check_source():
        current,current_stat=read(p)
        if (revision(current_stat)!=revision(st) or digest(current)!=expected_sha256
                or not metadata_matches(metadata,metadata_snapshot(p))):
            raise RuntimeError("Source changed before replacement; backup retained")
    with backup.open("xb"):pass
    try:
        write_secured(backup,raw,metadata)
        if digest(read(backup)[0])!=expected_sha256 or not metadata_matches(metadata,metadata_snapshot(backup)):
            raise RuntimeError("Backup verification failed")
    except BaseException:
        backup.unlink(missing_ok=True);raise
    temp=write_temp(p.parent,out,metadata)
    try:
        os.chmod(temp,stat.S_IMODE(st.st_mode))
        if locate(root,relative)!=p:raise RuntimeError("Source changed before replacement; backup retained")
        def check_prepared():
            if digest(read(temp)[0])!=info["after_sha256"] or not metadata_matches(metadata,metadata_snapshot(temp)):
                raise RuntimeError("Prepared replacement changed; source not replaced")
            if digest(read(backup)[0])!=expected_sha256 or not metadata_matches(metadata,metadata_snapshot(backup)):
                raise RuntimeError("Backup changed; source not replaced")
        check_prepared()
        check_source()
        # A preflight read handle denies concurrent write access. Windows cannot
        # guarantee path replacement with this handle open; release before replace.
        # The remaining external rename/write race is explicitly not eliminated.
        if os.name=="nt":
            import win32file,win32con
            guard=win32file.CreateFile(str(p),win32con.GENERIC_READ,win32con.FILE_SHARE_READ|win32con.FILE_SHARE_DELETE,None,win32con.OPEN_EXISTING,0,None)
            try:
                check_prepared()
                check_source()
            finally:guard.Close()
        os.replace(temp,p)
    finally:temp.unlink(missing_ok=True)
    if digest(read(p)[0])!=info["after_sha256"] or not metadata_matches(metadata,metadata_snapshot(p)):
        raise RuntimeError("Post-write verification failed; backup retained")
    info.update({"backup":str(backup),"verified":True,"elapsed_ms":round((time.perf_counter()-start)*1000,2),
                 "note":"Single-file same-filesystem replacement; cooperating KAIRO edits serialized within Windows session; arbitrary external writer race remains; verified Windows owner/group/DACL and bounded named streams; SACL and crash durability not guaranteed. Pre-change backup retained."})
    return info

def apply(root,relative,old,new,expected_sha256):
    if not isinstance(expected_sha256,str) or len(expected_sha256)!=64:raise ValueError("Expected SHA-256 from preview required")
    start=time.perf_counter()
    with edit_lock():
        p,raw,out,st,info=prepare(root,relative,old,new,expected_sha256)
        return _commit(root,relative,p,raw,out,st,info,start)

def restore(root,relative,backup_name,expected_current_sha256,expected_backup_sha256):
    """Restore an existing adjacent backup of this exact source; retain current version too."""
    if any(not isinstance(v,str) or not re.fullmatch("[0-9a-f]{64}",v) for v in (expected_current_sha256,expected_backup_sha256)):
        raise ValueError("Two explicit SHA-256 hashes required")
    start=time.perf_counter()
    with edit_lock():
        p=locate(root,relative)
        if not isinstance(backup_name,str) or not re.fullmatch(re.escape(p.name)+r"\.kairo-backup-[0-9a-f]{32}\.bak",backup_name):
            raise ValueError("Expected adjacent backup filename for this source")
        b=p.with_name(backup_name)
        raw,st=read(p)
        if digest(raw)!=expected_current_sha256:raise RuntimeError("Current source hash conflict")
        out,_=read(b)
        if digest(out)!=expected_backup_sha256:raise RuntimeError("Backup hash conflict")
        out.decode("utf-8-sig")
        if out==raw:raise ValueError("No change")
        info={"path":relative,"restored_from":backup_name,"before_sha256":expected_current_sha256,
              "after_sha256":expected_backup_sha256,"before_bytes":len(raw),"after_bytes":len(out)}
        return _commit(root,relative,p,raw,out,st,info,start)
