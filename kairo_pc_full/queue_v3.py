"""Persistent on-disk batch queue. One worker per submitted batch, serial steps."""
from __future__ import annotations
import subprocess, sys, time, uuid, os, json, math
import psutil
TERMINAL_STATES={"completed","failed","cancelled","error","interrupted","state_unavailable"}
from . import core, v3

def submit(commands: list[str], shell: str="powershell", cwd: str=""):
    if not 1<=len(commands)<=30 or any(not c or len(c)>12000 for c in commands):
        raise ValueError("1-30 nonempty steps, max 12000 characters per step")
    argv=[core._shell_argv(c,shell) for c in commands]
    cwd=core._resolve_cwd(cwd)
    qid=uuid.uuid4().hex
    folder=v3.ROOT/"queues"/qid
    folder.mkdir(parents=True)
    v3.atomic_json(folder/"spec.json",{"argv":argv,"cwd":cwd})
    v3.atomic_json(folder/"state.json",{"status":"queued","completed":0,"total":len(argv),"progress_percent":0})
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    try:
        p=subprocess.Popen([sys.executable,"-m","kairo_pc_full.queue_v3",qid],cwd=str(core.Path(__file__).resolve().parents[1]),
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags)
    except Exception:
        v3.atomic_json(folder/"state.json",{"status":"error","completed":0,"total":len(argv),"progress_percent":0})
        raise
    return {"queue_id":qid,"worker_pid":p.pid,"status":"queued"}

def _worker_alive(identity):
    if not isinstance(identity,dict):
        return None
    pid,created=identity.get("pid"),identity.get("created")
    if (type(pid)!=int or not 0<pid<=0xffffffff
            or type(created) not in (int,float) or not 0<created<253402300800):
        return None
    try:
        proc=psutil.Process(pid)
        return proc.is_running() and proc.create_time()==created
    except psutil.NoSuchProcess:
        return False
    except (psutil.AccessDenied,ValueError,TypeError,OverflowError):
        return None


def status(queue_id: str):
    folder=v3.ROOT/"queues"/v3.ident(queue_id)
    if not folder.is_dir():raise FileNotFoundError("Queue not found")
    try:
        state=v3.load(folder/"state.json")
        if not isinstance(state,dict) or state.get("status") not in TERMINAL_STATES|{"queued","running","starting"}:
            raise ValueError("Invalid queue state")
        if any(k in state for k in ("queue_id","worker_state","cancel_requested","last_persisted_status")):
            raise ValueError("Unexpected derived queue metadata")
        if any(k in state and type(state[k]) is not bool for k in ("outcome_uncertain","process_tree_contained")):
            raise ValueError("Invalid queue diagnostic flag")
        done,total=state.get("completed"),state.get("total")
        if type(done)!=int or type(total)!=int or not 0<=done<=total<=30 or total==0:
            raise ValueError("Invalid queue progress")
        if (state["status"] in ("queued","starting") and done!=0
                or state["status"]=="completed" and done!=total):
            raise ValueError("Inconsistent queue checkpoint")
        if "step" in state:
            step=state["step"]
            if type(step)!=int or not 1<=step<=total:
                raise ValueError("Invalid queue step")
            if state["status"] in ("queued","starting","completed"):
                raise ValueError("Unexpected step checkpoint")
            if state.get("step_completed") is True:
                if state["status"]!="running" or step!=done:
                    raise ValueError("Invalid completed step checkpoint")
            elif step!=done+1:
                raise ValueError("Invalid current step checkpoint")
        if "step_completed" in state and (type(state["step_completed"])!=bool or "step" not in state):
            raise ValueError("Invalid step completion marker")
        percent=state.get("progress_percent")
        if type(percent) not in (int,float) or not 0<=percent<=100 or not math.isfinite(percent) or abs(percent-round(100*done/total,2))>.011:
            raise ValueError("Invalid queue percentage")
    except (OSError,ValueError,TypeError):
        return {"queue_id":queue_id,"status":"state_unavailable","completed":None,"total":None,
                "progress_percent":None,"outcome_uncertain":True,
                "cancel_requested":(folder/"cancel").exists(),
                "note":"Missing, unreadable or invalid state; no progress inferred and no automatic replay."}
    result={"queue_id":queue_id,**state,"cancel_requested":(folder/"cancel").exists()}
    if state["status"] in ("queued","running","starting"):
        identity=state.get("worker_identity")
        claimed=(folder/"worker.claim").exists()
        if state["status"]=="queued" and claimed and identity is None:
            try:
                identity=v3.load(folder/"worker.claim")
            except (OSError,ValueError,TypeError):
                identity=None
        alive=_worker_alive(identity)
        result["worker_state"]="alive" if alive is True else "gone" if alive is False else "unknown"
        if alive is False:
            result.update(status="interrupted",last_persisted_status=state["status"],
                          outcome_uncertain=True,
                          note="Worker no longer matches recorded identity. Current step or child process outcome unknown; no automatic replay.")
        elif alive is None and (claimed or state["status"]!="queued" or identity is not None):
            result.update(outcome_uncertain=True,
                          note="Worker identity cannot be verified; no automatic replay.")
    return result

def cancel(queue_id: str):
    folder=v3.ROOT/"queues"/v3.ident(queue_id)
    state=status(queue_id)
    if state["status"] in TERMINAL_STATES:
        return state
    (folder/"cancel").touch()
    return status(queue_id)

def listing(limit: int=30):
    root=v3.ROOT/"queues"
    if not root.exists(): return []
    folders=[]
    for f in root.iterdir():
        try:
            v3.ident(f.name)
            if f.is_dir():folders.append((f.stat().st_mtime,f.name))
        except (ValueError,OSError):continue
    folders.sort(reverse=True)
    result=[]
    for _,qid in folders[:max(1,min(limit,100))]:
        try:result.append(status(qid))
        except FileNotFoundError:continue
    return result

def _kill(p):
    import psutil
    try:
        parent=psutil.Process(p.pid)
        children=parent.children(recursive=True)
        for child in children:
            try: child.terminate()
            except psutil.NoSuchProcess: pass
        try: parent.terminate()
        except psutil.NoSuchProcess: pass
        _,alive=psutil.wait_procs([*children,parent],timeout=3)
        for proc in alive:
            try: proc.kill()
            except psutil.NoSuchProcess: pass
    except psutil.NoSuchProcess:
        pass
    p.wait(timeout=5)

def _contain_dedicated_worker():
    """Join an unnamed, non-inheritable Windows job before spawning children.

    This is for the dedicated queue process only, never the MCP server or
    an in-process caller. The OS closes its sole job handle on process exit.
    No breakaway flags, privilege changes, process discovery or PID-based
    termination of unrelated applications.
    """
    if sys.platform!="win32":
        raise RuntimeError("Windows queue containment unavailable")
    import ctypes
    from ctypes import wintypes
    import win32api, win32job
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    create=kernel.CreateJobObjectW
    create.argtypes=[ctypes.c_void_p,wintypes.LPCWSTR]
    create.restype=wintypes.HANDLE
    close=kernel.CloseHandle
    close.argtypes=[wintypes.HANDLE]
    close.restype=wintypes.BOOL
    job=create(None,None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        limits=win32job.QueryInformationJobObject(job,win32job.JobObjectExtendedLimitInformation)
        limits["BasicLimitInformation"]["LimitFlags"]=win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        win32job.SetInformationJobObject(job,win32job.JobObjectExtendedLimitInformation,limits)
        win32job.AssignProcessToJobObject(job,win32api.GetCurrentProcess())
    except BaseException:
        close(job)
        raise
    # Intentionally retained by the dedicated worker until OS process exit.
    # Closing this handle here would terminate the worker itself.
    return job


def worker(queue_id, *, contain_process_tree=False):
    folder=v3.ROOT/"queues"/v3.ident(queue_id)
    # A claimed queue is never replayed, including after interruption.
    # Legacy running/finished queues are also refused.
    # Missing/invalid checkpoints must never cause a fresh execution.
    old=status(queue_id)
    if old["status"]!="queued":return
    proc=psutil.Process()
    identity={"pid":proc.pid,"created":proc.create_time()}
    try:
        with (folder/"worker.claim").open("x",encoding="utf-8") as f:
            f.write(json.dumps(identity));f.flush();os.fsync(f.fileno())
    except FileExistsError:
        return
    total=old["total"]; done=0
    execution_uncertain=False
    containment=None
    def state(kind,**extra):
        v3.atomic_json(folder/"state.json",{"status":kind,"completed":done,"total":total,
            "progress_percent":round(100*done/total,2),"updated":core._utc(),"worker_identity":identity,
            "process_tree_contained":containment is not None,**extra})
    try:
        spec=v3.load(folder/"spec.json")
        if (not isinstance(spec,dict) or not isinstance(spec.get("argv"),list)
                or len(spec["argv"])!=total
                or any(not isinstance(argv,list) or not argv
                       or any(not isinstance(arg,str) for arg in argv)
                       or not argv[0] for argv in spec["argv"])
                or "cwd" not in spec or (spec["cwd"] is not None and not isinstance(spec["cwd"],str))):
            raise ValueError("Invalid queue specification")
        if contain_process_tree:
            containment=_contain_dedicated_worker()
        state("starting")
        for i,argv in enumerate(spec["argv"]):
            if (folder/"cancel").exists():
                state("cancelled"); return
            state("running",step=i+1)
            with (folder/f"{i+1}.stdout.log").open("wb") as out,(folder/f"{i+1}.stderr.log").open("wb") as err:
                execution_uncertain=True
                p=subprocess.Popen(argv,cwd=spec["cwd"],stdin=subprocess.DEVNULL,stdout=out,stderr=err)
                while p.poll() is None:
                    if (folder/"cancel").exists():
                        _kill(p); state("cancelled",step=i+1); return
                    time.sleep(.15)
            if p.returncode:
                state("failed",step=i+1,exit_code=p.returncode); return
            done+=1
            try:
                state("running",step=i+1,step_completed=True)
            except Exception:
                done-=1
                raise
            execution_uncertain=False
        state("completed",exit_code=0)
    except Exception as exc:
        state("error",error=type(exc).__name__,outcome_uncertain=execution_uncertain)

if __name__=="__main__":
    worker(sys.argv[1],contain_process_tree=True)
