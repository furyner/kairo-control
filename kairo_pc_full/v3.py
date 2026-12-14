"""KAIRO Control v3: bounded transfers, versioned backups and diagnostics."""
from __future__ import annotations
import base64, hashlib, importlib.util, json, os, re, shutil, threading, time, uuid
from pathlib import Path
from . import core

LOCK = threading.RLock()
ROOT = core.APP_HOME / "v3"
EXPORTS = ROOT / "exports"
MAX_CHUNK = 128 * 1024
MAX_FILE = 2 * 1024**3

def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def sha(value):
    if not re.fullmatch(r"[a-fA-F0-9]{64}", value):
        raise ValueError("Expected SHA-256 hex")
    return value.lower()

def ident(value):
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Invalid ID")
    return value

def atomic_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x",encoding="utf-8") as f:
            f.write(json.dumps(obj,ensure_ascii=False));f.flush();os.fsync(f.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

def safe_name(name):
    if not re.fullmatch(r"[\w.-]{1,120}", name) or name in {".", ".."} or name.endswith("."):
        raise ValueError("Use a simple filename, no path")
    if name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]}:
        raise ValueError("Reserved Windows filename")
    return name

def _file_stamp(st):
    # Windows stat and fstat can disagree on legacy ctime semantics.
    # Compare the explicit birth time on Windows; retain ctime elsewhere.
    extra=getattr(st,"st_birthtime_ns",None) if os.name=="nt" else st.st_ctime_ns
    return (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,extra)

def file_manifest(path: str):
    p = core._path(path)
    a = p.stat()
    h = digest(p)
    b = p.stat()
    if _file_stamp(a) != _file_stamp(b):
        raise RuntimeError("File changed during hashing")
    return {"path":str(p),"size":b.st_size,"sha256":h,"mtime_ns":b.st_mtime_ns}

def read_verified(path: str, offset: int, count: int=MAX_CHUNK, mtime_ns: int=0):
    p = core._path(path)
    if offset < 0 or not 1 <= count <= MAX_CHUNK:
        raise ValueError("Invalid range")
    with p.open("rb") as f:
        a = os.fstat(f.fileno())
        if offset > a.st_size or (mtime_ns and a.st_mtime_ns != mtime_ns):
            raise ValueError("File changed or offset invalid")
        f.seek(offset)
        data = f.read(count)
        b = os.fstat(f.fileno())
    if len(data)!=min(count,a.st_size-offset) or _file_stamp(a)!=_file_stamp(b) or _file_stamp(b)!=_file_stamp(p.stat()):
        raise RuntimeError("File changed")
    return {"offset":offset,"next_offset":offset+len(data),"size":b.st_size,
            "eof":offset+len(data)==b.st_size,"sha256":hashlib.sha256(data).hexdigest(),
            "base64":base64.b64encode(data).decode("ascii"),"mtime_ns":b.st_mtime_ns}

def upload_begin(name: str, size: int, sha256: str):
    name = safe_name(name)
    h = sha(sha256)
    if type(size) is not int or not 0 <= size <= MAX_FILE:
        raise ValueError("File size limit: 2 GiB")
    with LOCK:
        folder = ROOT / "uploads" / uuid.uuid4().hex
        folder.mkdir(parents=True)
        (folder/"part").touch()
        atomic_json(folder/"meta.json",{"name":name,"size":size,"sha256":h})
        return {"upload_id":folder.name,"next_offset":0,"max_chunk":MAX_CHUNK}

def upload_status(upload_id: str):
    folder = ROOT/"uploads"/ident(upload_id)
    with LOCK:
        def unique_fields(pairs):
            result={}
            for key,value in pairs:
                if key in result:
                    raise ValueError("Duplicate upload metadata field")
                result[key]=value
            return result
        with (folder/"meta.json").open("rb") as stream:
            raw=stream.read(8193)
        if len(raw)>8192:
            raise ValueError("Upload metadata exceeds budget")
        meta=json.loads(raw.decode("utf-8"),object_pairs_hook=unique_fields)
        if (not isinstance(meta,dict) or set(meta)!={"name","size","sha256"}
                or not isinstance(meta["name"],str)
                or type(meta["size"]) is not int or not 0<=meta["size"]<=MAX_FILE
                or not isinstance(meta["sha256"],str)):
            raise ValueError("Invalid upload metadata")
        safe_name(meta["name"])
        if sha(meta["sha256"])!=meta["sha256"]:
            raise ValueError("Invalid upload metadata checksum")
        part=folder/"part"
        target=EXPORTS/upload_id/meta["name"]
        if not part.exists() and target.is_file():
            size = target.stat().st_size
            if size != meta["size"]:
                raise ValueError("Completed export size mismatch")
            return {**meta,"upload_id":upload_id,"next_offset":size,"completed":True}
        size = part.stat().st_size
        if size > meta["size"]:
            raise ValueError("Partial upload exceeds declared size")
        return {**meta,"upload_id":upload_id,"next_offset":size,"completed":False}

def upload_chunk(upload_id: str, offset: int, data_base64: str, sha256: str):
    if len(data_base64) > (MAX_CHUNK+2)//3*4:
        raise ValueError("Chunk too large")
    data = base64.b64decode(data_base64, validate=True)
    if not data or len(data)>MAX_CHUNK or hashlib.sha256(data).hexdigest()!=sha(sha256):
        raise ValueError("Invalid chunk or checksum")
    folder = ROOT/"uploads"/ident(upload_id)
    with LOCK:
        meta = upload_status(upload_id)
        n = meta["next_offset"]
        if meta.get("completed"): raise ValueError("Upload already completed")
        if offset < 0 or offset+len(data)>meta["size"]:
            raise ValueError("Invalid offset or declared size exceeded")
        # A worker can exit after writing only a prefix of a checked chunk.
        # Retry the original chunk only when all overlapping bytes agree.
        if offset < n:
            overlap=min(n-offset,len(data))
            with (folder/"part").open("rb") as f:
                f.seek(offset)
                if f.read(overlap)!=data[:overlap]:
                    raise ValueError(f"Expected offset {n}; overlapping bytes differ")
            if overlap==len(data):
                return {"next_offset":n,"duplicate":True}
            data=data[overlap:]
            offset=n
        if offset != n:
            raise ValueError(f"Expected offset {n}")
        with (folder/"part").open("ab") as f:
            if f.write(data)!=len(data):raise OSError("Short upload write")
            f.flush(); os.fsync(f.fileno())
        return {"next_offset":n+len(data),"duplicate":False}

def upload_finish(upload_id: str):
    folder = ROOT/"uploads"/ident(upload_id)
    with LOCK:
        meta = upload_status(upload_id)
        part = folder/"part"
        if meta.get("completed"):
            target=EXPORTS/upload_id/meta["name"]
            if target.stat().st_size!=meta["size"] or digest(target)!=meta["sha256"]:
                raise ValueError("Completed export integrity failed")
            return {"path":str(target),"size":meta["size"],"sha256":meta["sha256"]}
        if meta["size"]!=meta["next_offset"] or digest(part)!=meta["sha256"]:
            raise ValueError("Final size or SHA-256 mismatch")
        # Unique per-upload destination, never overwrite any existing file.
        target = EXPORTS / upload_id / meta["name"]
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise FileExistsError(str(target))
        part.replace(target)
        atomic_json(folder/"complete.json",{"path":str(target),"sha256":meta["sha256"]})
        return {"path":str(target),"size":meta["size"],"sha256":meta["sha256"]}

def metadata_fingerprint(metadata):
    if metadata is None:return None
    sddl,streams,_=metadata
    value=[sddl,sorted((name,hashlib.sha256(data).hexdigest()) for name,data in streams.items())]
    return hashlib.sha256(json.dumps(value,ensure_ascii=False).encode("utf-8")).hexdigest()


def copy_backup_data(source,dest,metadata):
    from .atomic_edit import prepare_secured,copy_named_streams
    # Do not put file content in a destination before its DACL is checked.
    with dest.open("xb"):pass
    prepare_secured(dest,metadata)
    shutil.copy2(source,dest)
    copy_named_streams(dest,metadata)


def backup_create(path: str):
    p = core._path(path)
    with LOCK:
        folder = ROOT/"versions"/uuid.uuid4().hex
        folder.mkdir(parents=True)
        try:
            from .atomic_edit import metadata_snapshot,metadata_matches
            before = file_manifest(str(p))
            metadata=metadata_snapshot(p)
            copy_backup_data(p,folder/"content",metadata)
            copied = file_manifest(str(folder/"content"))
            after = file_manifest(str(p))
            if not metadata_matches(metadata,metadata_snapshot(p)):
                raise RuntimeError("Source changed during backup: metadata")
            if (before["size"],before["mtime_ns"],before["sha256"]) != (after["size"],after["mtime_ns"],after["sha256"]):
                raise RuntimeError("Source changed during backup")
            if (copied["size"],copied["sha256"]) != (before["size"],before["sha256"]):
                raise RuntimeError("Backup copy integrity failed")
            meta={"version_id":folder.name,"original":str(p),"created":core._utc(),
                  "size":before["size"],"sha256":before["sha256"],
                  "metadata_sha256":metadata_fingerprint(metadata)}
            atomic_json(folder/"meta.json",meta)
            return meta
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise

def backup_list(path: str="", limit: int=50):
    root = ROOT/"versions"
    p = str(core._path(path)) if path else ""
    rows=[]
    if root.exists():
        for f in root.glob("*/meta.json"):
            obj=load(f)
            if not p or os.path.normcase(obj["original"])==os.path.normcase(p):
                rows.append(obj)
    return sorted(rows,key=lambda x:x["created"],reverse=True)[:max(1,min(limit,200))]

def backup_restore(version_id: str):
    # Restore to a new export, not over the original.
    folder=ROOT/"versions"/ident(version_id)
    with LOCK:
        meta=load(folder/"meta.json")
        source=folder/"content"
        if source.stat().st_size!=meta["size"] or digest(source)!=meta["sha256"]:
            raise ValueError("Backup integrity failed")
        dest=EXPORTS/uuid.uuid4().hex/Path(meta["original"]).name
        dest.parent.mkdir(parents=True)
        try:
            from .atomic_edit import metadata_snapshot,metadata_matches
            metadata=metadata_snapshot(source)
            if "metadata_sha256" in meta and metadata_fingerprint(metadata)!=meta["metadata_sha256"]:
                raise ValueError("Backup metadata integrity failed")
            copy_backup_data(source,dest,metadata)
            if not metadata_matches(metadata,metadata_snapshot(source)):
                raise RuntimeError("Backup metadata changed during restore")
            if dest.stat().st_size!=meta["size"] or digest(dest)!=meta["sha256"]:
                raise RuntimeError("Restored copy integrity failed")
            return {**meta,"restored_copy":str(dest)}
        except Exception:
            shutil.rmtree(dest.parent,ignore_errors=True)
            raise

def monitoring():
    import psutil
    ram=psutil.virtual_memory()
    disk=psutil.disk_usage(str(ROOT.anchor or Path.home().anchor))
    return {"cpu_percent":psutil.cpu_percent(interval=.2),"cpu_logical":psutil.cpu_count(),
            "ram_percent":ram.percent,"ram_total":ram.total,"ram_available":ram.available,
            "disk_percent":disk.percent,"disk_free":disk.free,"boot_time":psutil.boot_time()}

def diagnostics():
    import sys, subprocess
    deps={n:bool(importlib.util.find_spec(n)) for n in ("mcp","psutil","PIL","pyautogui","pywinauto","playwright","tkinter","pytest")}
    ROOT.mkdir(parents=True,exist_ok=True)
    result=subprocess.run([sys.executable,"-m","pip","check"],capture_output=True,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=20)
    return {"version":"4.3c-maintenance14","python":sys.version.split()[0],"dependencies":deps,
            "pip_check_ok":result.returncode==0,"pip_check":result.stdout.strip()[:2000],
            "access_profile":os.environ.get("KAIRO_PC_PROFILE","off"),
            "storage_writable":os.access(ROOT,os.W_OK)}

def gpu():
    import csv,math,subprocess
    columns=["name","utilization_percent","memory_used_mib","memory_total_mib","temperature_c"]
    def unavailable(reason):
        return {"available":False,"reason":reason,"columns":columns,"rows":[]}
    exe=shutil.which("nvidia-smi")
    if not exe:
        return unavailable("nvidia-smi unavailable")
    try:
        result=subprocess.run([exe,"--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu","--format=csv,noheader,nounits"],capture_output=True,text=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=5)
    except subprocess.TimeoutExpired:
        return unavailable("GPU query timed out")
    except (OSError,UnicodeError):
        return unavailable("GPU query failed")
    if result.returncode!=0:
        return unavailable("GPU query exited unsuccessfully")
    try:
        if len(result.stdout)>65536:
            return unavailable("GPU response exceeds budget")
        rows=[[cell.strip() for cell in row] for row in csv.reader(result.stdout.splitlines(),skipinitialspace=True,strict=True)]
        if not 1<=len(rows)<=64:
            raise ValueError("Invalid GPU count")
        for row in rows:
            if len(row)!=5 or not row[0] or len(row[0])>256:
                raise ValueError("Invalid GPU row")
            # Unsupported metrics are explicit, not zero. Preserve driver precision.
            values=[]
            for cell in row[1:]:
                if cell in ("N/A","[N/A]","[Not Supported]"):
                    values.append(None)
                else:
                    value=float(cell)
                    if not math.isfinite(value) or value<0:
                        raise ValueError("Invalid GPU metric")
                    values.append(value)
            utilization,used,total,temperature=values
            if (utilization is not None and utilization>100
                    or total is not None and total<=0
                    or used is not None and total is not None and used>total
                    or temperature is not None and temperature>150):
                raise ValueError("Inconsistent GPU metric")
    except (csv.Error,ValueError):
        return unavailable("Invalid GPU response")
    return {"available":True,"columns":columns,"rows":rows}

def terminal_status():
    import psutil
    root=Path(os.environ.get("KAIRO_TERMINAL_ROOT", str(Path(__file__).resolve().parents[2]/"KAIRO_Terminal")))
    names=[]
    for p in psutil.process_iter(["name"]):
        n=p.info.get("name") or ""
        if "kairo" in n.lower() or "terminal64" in n.lower():
            names.append({"pid":p.pid,"name":n})
    return {"project_exists":root.is_dir(),"project":str(root),
            "dist_exists":(root/"dist").is_dir(),"processes":names}


MEDIA_TYPES={".png",".jpg",".jpeg",".webp",".pdf",".txt",".csv",".zip",".mp4",".mp3",".wav"}
def prepare_export(path: str):
    p=core._path(path)
    if p.suffix.lower() not in MEDIA_TYPES or not p.is_file() or p.stat().st_size>50*1024**2:
        raise ValueError("Unsupported export file or exceeds 50 MiB")
    name=safe_name(p.name)
    folder=EXPORTS/uuid.uuid4().hex
    folder.mkdir(parents=True)
    dest=folder/name
    try:
        before=file_manifest(str(p))
        if before["size"]>50*1024**2:raise ValueError("Export exceeds 50 MiB")
        shutil.copy2(p,dest)
        copied=file_manifest(str(dest))
        after=file_manifest(str(p))
        fields=("size","sha256","mtime_ns")
        if any(before[k]!=after[k] for k in fields):
            raise ValueError("Source changed during export")
        if any(before[k]!=copied[k] for k in ("size","sha256")):
            raise ValueError("Export integrity failed")
        return copied
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise


def media_info(path: str):
    import mimetypes, wave
    p=core._path(path)
    if not p.is_relative_to(EXPORTS.resolve()) or not p.is_file():
        raise ValueError("Only explicitly prepared export files")
    result={**file_manifest(str(p)),"mime":mimetypes.guess_type(str(p))[0]}
    if p.suffix.lower() in {".png",".jpg",".jpeg",".webp"}:
        from PIL import Image
        with Image.open(p) as im:
            result.update({"width":im.width,"height":im.height,"format":im.format})
    elif p.suffix.lower()==".wav":
        with wave.open(str(p),"rb") as w:
            result.update({"duration_seconds":w.getnframes()/w.getframerate(),"channels":w.getnchannels()})
    return result
