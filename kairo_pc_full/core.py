"""KAIRO PC FULL v2: user-approved, unrestricted *within the Windows account* local operator.

The operator does not add host prompts, path allowlists, or command allowlists. Host
platform approvals, Windows ACLs and UAC still apply. Stdio-only: no public listener.
"""
from __future__ import annotations
import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import threading
import stat
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

APP_HOME = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / ".kairo")) / "KAIRO_PC_FULL"
JOBS = APP_HOME / "jobs"
AUDIT = APP_HOME / "audit.jsonl"
BACKUPS = APP_HOME / "backups"
MAX_INLINE = 250_000  # transport guard only; chunk tools handle larger files
MAX_STDOUT = 100_000
_AUDIT_LOCK = threading.RLock()
_WORKERS: dict[str, subprocess.Popen] = {}  # hold/reap child handles for background jobs


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def _log(event: str, **data: Any) -> None:
    event_data = {"time": _utc(), "event": event, **data}
    line=(json.dumps(event_data, ensure_ascii=False, default=str)+"\n").encode("utf-8")
    with _AUDIT_LOCK:
        AUDIT.parent.mkdir(parents=True,exist_ok=True)
        try:
            size=AUDIT.stat().st_size
        except FileNotFoundError:
            size=0
        if size and size+len(line)>5*1024*1024:
            for i in range(4,1,-1):
                prev=AUDIT.with_name(AUDIT.name+"."+str(i-1))
                if prev.exists():prev.replace(AUDIT.with_name(AUDIT.name+"."+str(i)))
            AUDIT.replace(AUDIT.with_name(AUDIT.name+".1"))
        with AUDIT.open("ab") as f:
            f.write(line)



def _path(v: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(v))).resolve()


def _ensure_opt_in() -> None:
    if os.environ.get("KAIRO_FULL_ACCESS") != "I_ACCEPT_FULL_PC_ACCESS":
        raise PermissionError("One-time opt-in required: KAIRO_FULL_ACCESS=I_ACCEPT_FULL_PC_ACCESS")


def _pwsh_executable() -> str:
    """Resolve only standard installed PowerShell 7 locations, not the job cwd."""
    if os.name != "nt":
        raise OSError("pwsh available on Windows only in this connector")
    candidates = []
    for key in ("ProgramW6432", "ProgramFiles"):
        root = os.environ.get(key)
        if root:
            candidates.append(Path(root) / "PowerShell" / "7" / "pwsh.exe")
    root = os.environ.get("LOCALAPPDATA")
    if root:
        candidates.append(Path(root) / "Microsoft" / "WindowsApps" / "pwsh.exe")
    for path in candidates:
        if path.is_absolute() and path.is_file():
            return str(path)
    raise FileNotFoundError("PowerShell 7 not installed in a supported location")


def _shell_argv(command: str, shell: str) -> list[str]:
    if shell == "powershell":
        if os.name != "nt":
            raise OSError("powershell available on Windows only")
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    if shell == "pwsh":
        # Console encoding may be inherited from a legacy Windows host.
        # Keep the command at top level so the shell's exit status is preserved.
        # Full scripts with leading using/param declarations should be invoked
        # as script files via the call operator, rather than pasted inline.
        utf8_init = "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false); $OutputEncoding=[Console]::OutputEncoding; "
        return [_pwsh_executable(), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", utf8_init + command]
    if shell == "cmd":
        if os.name != "nt":
            raise OSError("cmd available on Windows only")
        return ["cmd.exe", "/d", "/s", "/c", command]
    if shell == "python":
        return [sys.executable, "-c", command]
    if shell == "bash":
        if os.name == "nt":
            raise OSError("bash mode is for non-Windows testing")
        return ["/bin/bash", "-lc", command]
    raise ValueError("shell must be powershell, pwsh, cmd, python, or bash")


def _resolve_cwd(cwd: str) -> str | None:
    if not cwd:
        return None
    path = _path(cwd)
    if not path.is_dir():
        raise NotADirectoryError(str(path))
    return str(path)


def status() -> dict:
    _ensure_opt_in()
    desktop = Path.home() / "Desktop"
    return {
        "version": "4.3c-maintenance14", "mode": os.environ.get("KAIRO_PC_PROFILE", "off"), "no_local_confirmations": True,
        "platform": platform.platform(), "python": sys.version.split()[0],
        "current_user": os.environ.get("USERNAME") or os.environ.get("USER") or "unknown",
        "home": str(Path.home()), "desktop": str(desktop), "cwd": os.getcwd(),
        "audit": str(AUDIT), "jobs": str(JOBS),
        "note": "ChatGPT host approvals, Windows UAC and account permissions are not bypassed.",
    }


def run(command: str, shell: str = "powershell", cwd: str = "", timeout: int = 120, max_output: int = 20000) -> dict:
    _ensure_opt_in()
    if timeout < 1 or timeout > 1800:
        raise ValueError("timeout must be 1..1800 seconds; use start_job for longer tasks")
    argv = _shell_argv(command, shell)
    workdir = _resolve_cwd(cwd)
    _log("command_started", shell=shell, cwd=workdir, command_length=len(command))
    started = time.monotonic()
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    p = subprocess.Popen(argv, cwd=workdir, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, **kwargs)
    timed_out = False
    cleanup_incomplete = False
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            else:
                import signal
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        except (OSError, subprocess.TimeoutExpired):
            cleanup_incomplete = True
        # A detached descendant may retain an inherited pipe after its parent
        # exits. Never join the Windows pipe reader indefinitely in that case.
        try:
            out, err = p.communicate(timeout=5)
        except subprocess.TimeoutExpired as exc:
            cleanup_incomplete = True
            out, err = exc.output or b"", exc.stderr or b""
        p.poll()
    enc = "utf-8"
    limit = max(1000, min(int(max_output), MAX_STDOUT))
    result = {
        "exit_code": p.returncode, "timed_out": timed_out,
        "cleanup_incomplete": cleanup_incomplete,
        "duration_seconds": round(time.monotonic() - started, 3),
        "stdout": out.decode(enc, errors="replace")[-limit:],
        "stderr": err.decode(enc, errors="replace")[-limit:],
        "stdout_bytes": len(out), "stderr_bytes": len(err),
        "output_truncated": len(out) > limit or len(err) > limit,
    }
    _log("command_finished", shell=shell, exit_code=p.returncode,
         timed_out=timed_out, duration=result["duration_seconds"])
    return result


def list_dir(path: str, recursive: bool = False, limit: int = 200) -> dict:
    _ensure_opt_in()
    root = _path(path)
    limit = max(1, min(int(limit), 5000))
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    items: list[dict] = []
    errors: list[str] = []
    if recursive:
        def onerror(e):
            errors.append(str(e))
        for folder, dirs, files in os.walk(root, onerror=onerror):
            for name in dirs + files:
                p = Path(folder) / name
                try:
                    st = p.stat()
                    items.append({"path": str(p), "is_dir": stat.S_ISDIR(st.st_mode), "size": st.st_size})
                except OSError as e:
                    errors.append(str(e))
                if len(items) >= limit:
                    return {"root": str(root), "items": items, "truncated": True, "errors": errors[:10]}
    else:
        with os.scandir(root) as entries:
            for entry in entries:
                try:
                    st=entry.stat()
                    items.append({"path":entry.path,"is_dir":stat.S_ISDIR(st.st_mode),"size":st.st_size})
                except OSError as e:
                    errors.append(str(e))
                if len(items)>=limit:
                    return {"root":str(root),"items":items,"truncated":True,"errors":errors[:10]}
    _log("list_dir", path=str(root), recursive=recursive)
    return {"root": str(root), "items": items, "truncated": False, "errors": errors[:10]}


def find_files(path: str, glob: str = "*", recursive: bool = True, limit: int = 200) -> dict:
    _ensure_opt_in()
    root = _path(path)
    if not root.is_dir():
        raise NotADirectoryError(str(root))
    limit = max(1, min(int(limit), 1000))
    found = []
    # Includes hidden items and files. Supports ** globs in patterns.
    iterator = root.rglob(glob) if recursive else root.glob(glob)
    for p in iterator:
        found.append(str(p))
        if len(found) >= limit:
            break
    _log("find_files", path=str(root), pattern=glob)
    return {"paths": found, "limit_reached": len(found) >= limit}


def read_text(path: str, max_chars: int = 50000, encoding: str = "utf-8") -> dict:
    _ensure_opt_in()
    p = _path(path)
    # Stream read rather than reading arbitrarily large files into memory.
    max_chars = max(1, min(int(max_chars), 250000))
    with p.open("r", encoding=encoding, errors="replace") as f:
        body = f.read(max_chars + 1)
    _log("read_text", path=str(p), chars=min(len(body), max_chars))
    return {"path": str(p), "text": body[:max_chars], "truncated": len(body) > max_chars}


def _backup(path: Path) -> str | None:
    if path.is_file():
        BACKUPS.mkdir(parents=True, exist_ok=True)
        dest = BACKUPS / (uuid.uuid4().hex + "-" + path.name)
        shutil.copy2(path, dest)
        return str(dest)
    return None


def write_text(path: str, text: str, append: bool = False, encoding: str = "utf-8") -> dict:
    _ensure_opt_in()
    p = _path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    bak = _backup(p) if not append else None
    with p.open("a" if append else "w", encoding=encoding) as f:
        f.write(text)
    _log("write_text", path=str(p), chars=len(text), append=append, backup=bak)
    return {"path": str(p), "chars_written": len(text), "backup": bak}


def write_bytes(path: str, data_base64: str, append: bool = False) -> dict:
    _ensure_opt_in()
    p = _path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = base64.b64decode(data_base64, validate=True)
    if len(data) > MAX_INLINE:
        raise ValueError("Chunk >250KB, send smaller chunks via append")
    bak = _backup(p) if not append else None
    with p.open("ab" if append else "wb") as f:
        f.write(data)
    _log("write_bytes", path=str(p), count=len(data), append=append, backup=bak)
    return {"path": str(p), "bytes_written": len(data), "backup": bak}


def read_bytes(path: str, offset: int = 0, count: int = 60000) -> dict:
    _ensure_opt_in()
    p = _path(path)
    count = max(1, min(int(count), MAX_INLINE))
    with p.open("rb") as f:
        f.seek(max(int(offset), 0))
        pos = f.tell()
        data = f.read(count)
        total = f.seek(0, os.SEEK_END)
    _log("read_bytes", path=str(p), offset=pos, count=len(data))
    return {"path": str(p), "offset": pos, "size": total, "next_offset": pos + len(data),
            "eof": pos + len(data) >= total, "base64": base64.b64encode(data).decode("ascii")}


def file_action(action: str, source: str, dest: str = "") -> dict:
    _ensure_opt_in()
    src = _path(source)
    dst = _path(dest) if dest else None
    if action == "mkdir":
        src.mkdir(parents=True, exist_ok=True)
    elif action == "delete":
        # Prevent catastrophic typos such as deleting C:\ or /, regardless of user access level.
        if src == Path(src.anchor):
            raise ValueError("Refusing to delete the filesystem root")
        if src.is_dir() and not src.is_symlink():
            shutil.rmtree(src)
        else:
            src.unlink()
    elif action in ("copy", "move"):
        if dst is None:
            raise ValueError("dest required")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if action == "copy":
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(src, dst)
        else:
            shutil.move(str(src), str(dst))
    else:
        raise ValueError("action must be mkdir, delete, copy, move")
    _log("file_action", action=action, source=str(src), dest=str(dst) if dst else "")
    return {"action": action, "source": str(src), "dest": str(dst) if dst else "", "success": True}


def archive(paths: list[str], target_zip: str) -> dict:
    _ensure_opt_in()
    dst = _path(target_zip)
    dst.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
        for src_value in paths:
            src = _path(src_value)
            if src == dst:
                continue
            if src.is_file():
                z.write(src, arcname=src.name)
                count += 1
            elif src.is_dir():
                for p in src.rglob("*"):
                    if p.is_file() and p != dst:
                        z.write(p, arcname=str(Path(src.name) / p.relative_to(src)))
                        count += 1
            else:
                raise FileNotFoundError(str(src))
    _log("archive", path=str(dst), files=count)
    return {"zip": str(dst), "files": count, "size_bytes": dst.stat().st_size}


def start_job(command: str, shell: str = "powershell", cwd: str = "") -> dict:
    _ensure_opt_in()
    argv = _shell_argv(command, shell)
    workdir = _resolve_cwd(cwd)
    JOBS.mkdir(parents=True, exist_ok=True)
    job_id = uuid.uuid4().hex
    folder = JOBS / job_id
    folder.mkdir()
    spec = {"argv": argv, "cwd": workdir, "created": _utc(), "id": job_id}
    (folder / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
    kwargs: dict = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.Popen([sys.executable, "-m", "kairo_pc_full.worker", str(folder)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, cwd=str(Path(__file__).resolve().parent.parent),
                         close_fds=True, **kwargs)
    _WORKERS[job_id] = p
    _log("start_job", job_id=job_id, shell=shell, worker_pid=p.pid)
    return {"job_id": job_id, "worker_pid": p.pid, "status": "submitted", "log_folder": str(folder)}


def job_status(job_id: str, tail_chars: int = 15000) -> dict:
    _ensure_opt_in()
    if not job_id or any(c not in "0123456789abcdef" for c in job_id) or len(job_id) != 32:
        raise ValueError("Invalid job id")
    folder = JOBS / job_id
    if not folder.is_dir():
        raise FileNotFoundError(job_id)
    statefile = folder / "state.json"
    state = json.loads(statefile.read_text(encoding="utf-8")) if statefile.exists() else {"status": "starting"}
    max_chars = max(1000, min(int(tail_chars), 100000))
    for name in ("stdout", "stderr"):
        p = folder / (name + ".log")
        if p.is_file():
            with p.open("rb") as f:
                size = f.seek(0, 2)
                f.seek(max(0, size - max_chars * 4))
                state[name] = f.read().decode("utf-8", errors="replace")[-max_chars:]
        else:
            state[name] = ""
    state["job_id"] = job_id
    worker = _WORKERS.get(job_id)
    if worker is not None and worker.poll() is not None:
        _WORKERS.pop(job_id, None)
    return state


def launch(executable: str, args: list[str] | None = None, cwd: str = "") -> dict:
    _ensure_opt_in()
    command = [str(_path(executable)) if ("/" in executable or "\\" in executable) else executable] + (args or [])
    workdir = _resolve_cwd(cwd)
    # Visible GUI launch from current interactive user session.
    p = subprocess.Popen(command, cwd=workdir, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True)
    _log("launch", executable=executable, pid=p.pid)
    return {"pid": p.pid, "executable": executable, "args": args or [], "started": True}


def processes(query: str = "", limit: int = 100) -> dict:
    _ensure_opt_in()
    import psutil
    found = []
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            d = p.info
            if query.lower() in ((d.get("name") or "") + " " + (d.get("exe") or "")).lower():
                found.append(d)
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            pass
        if len(found) >= max(1, min(int(limit), 2000)):
            break
    return {"processes": found}


def kill(pid: int, tree: bool = True) -> dict:
    _ensure_opt_in()
    import psutil
    p = psutil.Process(int(pid))
    children = p.children(recursive=True) if tree else []
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    try:
        p.terminate()
    except psutil.NoSuchProcess:
        pass
    _log("kill", pid=pid, tree=tree)
    return {"pid": pid, "terminate_requested": True, "child_count": len(children)}


def screenshot(save_path: str = "") -> str:
    _ensure_opt_in()
    from PIL import ImageGrab
    dest = _path(save_path) if save_path else APP_HOME / ("screenshot-" + uuid.uuid4().hex + ".png")
    dest.parent.mkdir(parents=True, exist_ok=True)
    image = ImageGrab.grab(all_screens=True)
    image.save(dest)
    _log("screenshot", path=str(dest))
    return str(dest)


def ui(action: str, x: int = 0, y: int = 0, text: str = "", key: str = "", seconds: float = 0.2) -> dict:
    _ensure_opt_in()
    import pyautogui as pag
    # pyautogui failsafe is deliberately left enabled (move mouse to top-left corner).
    if action == "click":
        pag.click(x=x, y=y)
    elif action == "double_click":
        pag.doubleClick(x=x, y=y, interval=seconds)
    elif action == "move":
        pag.moveTo(x, y, duration=max(0.0, min(seconds, 5.0)))
    elif action == "type":
        if os.name == "nt":
            if text and len(text)<=4000 and all(ord(c)>=32 for c in text):
                from .native_input import type_unicode
                import win32gui
                type_unicode(text, win32gui.GetForegroundWindow())
            else:
                # Preserve clipboard semantics for multiline and longer text.
                import pyperclip
                pyperclip.copy(text)
                pag.hotkey("ctrl", "v")
        else:
            pag.write(text, interval=max(0.0, min(seconds, 1.0)))
    elif action == "hotkey":
        keys=key.split("+")
        if os.name=="nt":
            from .native_input import shortcut_vks, send_shortcut
            vks=shortcut_vks(keys)
        else:
            vks=None
        if vks is None:
            pag.hotkey(*keys)
        else:
            import win32gui
            pag.failSafeCheck()
            send_shortcut(vks,win32gui.GetForegroundWindow())
    elif action == "press":
        pag.press(key)
    elif action == "scroll":
        pag.scroll(int(y))
    else:
        raise ValueError("action: click, double_click, move, type, hotkey, press, scroll")
    _log("ui", action=action)
    return {"success": True, "action": action}


def history(limit: int = 50) -> dict:
    _ensure_opt_in()
    if not AUDIT.exists():
        return {"events": []}
    from collections import deque
    with AUDIT.open(encoding="utf-8") as f:
        rows = list(deque(f, maxlen=max(1, min(int(limit), 1000))))
    events=[]
    for line in rows:
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return {"events": events}
