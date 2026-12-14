"""Optional local dashboard. No server or tunnel dependencies."""
import queue
import json
from pathlib import Path
from datetime import timezone
import math
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog
from datetime import datetime
from kairo_pc_full import v3, queue_v3, core

BG="#111722"
PANEL="#192331"
FG="#e8edf5"
MUTED="#9aabc0"
GREEN="#45c99b"

# Only a bounded summary of the current audit file; no command text, paths,
# arguments, credentials, output or arbitrary event strings are displayed.
AUDIT_BYTES=128*1024
MAX_SNAPSHOT_AGE_S=10.0
AUDIT_EVENTS={"status","read_text","list_dir","find_files","write_text",
              "write_bytes","run","background_start","background_status",
              "queue_submit","queue_cancel","queue_status","screenshot",
              "monitoring","gpu","browser_probe","error","failed",
              "command_started","command_finished","read_bytes","file_action",
              "archive","start_job","launch","kill","ui"}

def summarize_audit(path=None):
    path=Path(core.AUDIT if path is None else path)
    try:
        with path.open("rb") as f:
            size=f.seek(0,2)
            offset=max(0,size-AUDIT_BYTES)
            starts_at_boundary=True
            if offset:
                f.seek(offset-1)
                starts_at_boundary=f.read(1)==b"\n"
            f.seek(offset)
            raw=f.read(AUDIT_BYTES)
    except FileNotFoundError:
        return {"available":False,"reason":"missing","events":[],"sampled":0,
                "malformed":0,"tail_only":False}
    # Detect unfinished trailing records before removing a truncated first line.
    incomplete=bool(raw and not raw.endswith(b"\n"))
    if offset and not starts_at_boundary:
        raw=raw.partition(b"\n")[2]
    if raw and not raw.endswith(b"\n"):
        raw=raw.rpartition(b"\n")[0]
    events=[];malformed=0;failed=0
    for line in raw.splitlines():
        try:
            row=json.loads(line)
            if not isinstance(row,dict):raise ValueError("Invalid event")
            event=row.get("event")
            kind=event if isinstance(event,str) and event in AUDIT_EVENTS else "other"
            stamp=row.get("time")
            if not isinstance(stamp,str) or len(stamp)>40:raise ValueError("Invalid timestamp")
            dt=datetime.fromisoformat(stamp)
            if dt.tzinfo is None:raise ValueError("Missing timezone")
            if kind=="command_finished":
                if any(k in row and type(row[k]) is not bool for k in ("timed_out","cleanup_incomplete")):
                    raise ValueError("Invalid audit diagnostic flag")
                if "exit_code" in row and row["exit_code"] is not None and type(row["exit_code"]) is not int:
                    raise ValueError("Invalid audit exit code")
            event_failed=kind in {"error","failed"} or (kind=="command_finished" and (row.get("timed_out") is True or row.get("cleanup_incomplete") is True or (type(row.get("exit_code")) is int and row["exit_code"]!=0)))
            failed+=int(event_failed)
            events.append({"time":dt.astimezone(timezone.utc).isoformat(),"event":kind,"failed":event_failed})
        except (ValueError,TypeError,UnicodeError,OverflowError):
            malformed+=1
    return {"available":True,"reason":None,"events":events[-5:],
            "sampled":len(events),"malformed":malformed,"failed":failed,
            "tail_only":bool(offset),"incomplete_record":incomplete}


def export_snapshot(snapshot,path):
    if not isinstance(snapshot,dict) or not snapshot.get("captured_at"):
        raise ValueError("No collected snapshot")
    p=Path(path)
    if p.suffix.lower()!=".json":raise ValueError("Use JSON export")
    # Snapshot consists solely of sanitized, validated monitoring metadata.
    payload={"schema_version":1,"snapshot":snapshot,
             "scope":"Local diagnostic snapshot; no raw audit payloads or commands."}
    json.dumps(payload,allow_nan=False)
    v3.atomic_json(p,payload)
    return p


def snapshot_fresh(started,now):
    return (type(started) in (int,float) and type(now) in (int,float)
            and math.isfinite(started) and math.isfinite(now)
            and 0<=now-started<=MAX_SNAPSHOT_AGE_S)


def collect_into(results):
    try:
        results.put({"snapshot":collect_snapshot(),"error":None})
    except Exception as exc:
        results.put({"snapshot":None,"error":type(exc).__name__})


def collect_snapshot():
    """Overlap independent GPU and CPU observations without caching either."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1,thread_name_prefix="kairo-dashboard-gpu") as pool:
        gpu_result=pool.submit(v3.gpu)
        return _collect_snapshot(gpu_result.result)


def _collect_snapshot(get_gpu):
    """Independent, validated observations; unavailable is never zero."""
    cards={k:(None,"Unavailable") for k in ("cpu","ram","disk","gpu")}
    errors=[]
    captured_at=datetime.now(timezone.utc).isoformat()
    def number(value,low=0,high=None):
        if type(value) not in (int,float) or not math.isfinite(value) or value<low or (high is not None and value>high):
            raise ValueError("Invalid metric")
        return value
    try:
        s=v3.monitoring()
    except Exception as exc:
        errors.append("System: "+type(exc).__name__)
    else:
        try:
            cards["cpu"]=(number(s["cpu_percent"],0,100),f'{number(s["cpu_logical"],1)} logical cores')
        except Exception as exc:errors.append("CPU: "+type(exc).__name__)
        try:
            total=number(s["ram_total"],1);avail=number(s["ram_available"],0,total)
            cards["ram"]=(number(s["ram_percent"],0,100),f'{(total-avail)/1024**3:.1f} / {total/1024**3:.1f} GiB')
        except Exception as exc:errors.append("RAM: "+type(exc).__name__)
        try:
            cards["disk"]=(number(s["disk_percent"],0,100),f'Free {number(s["disk_free"])/1024**3:.0f} GiB')
        except Exception as exc:errors.append("Disk: "+type(exc).__name__)
    try:
        g=get_gpu()
        if not isinstance(g,dict) or type(g.get("available")) is not bool:
            raise ValueError("Invalid GPU availability")
        if g["available"] and g.get("rows"):
            r=g["rows"][0]
            total=number(float(r[3]),1);used=number(float(r[2]),0,total)
            cards["gpu"]=(number(float(r[1]),0,100),f'{number(float(r[4]),0,150):.0f} C | {used:.0f} / {total:.0f} MiB')
        else:errors.append("GPU unavailable")
    except Exception as exc:errors.append("GPU: "+type(exc).__name__)
    terminal=None
    try:
        t=v3.terminal_status()
        names={p["name"].lower() for p in t["processes"]}
        terminal=("kairo-terminal.exe" in names,"terminal64.exe" in names)
    except Exception as exc:errors.append("Terminal: "+type(exc).__name__)
    queues=None; queue_failures=None
    try:
        rows=queue_v3.listing(30)
        if not isinstance(rows,list) or any(not isinstance(r,dict) or r.get("status") not in queue_v3.TERMINAL_STATES|{"queued","starting","running"}
                or ("outcome_uncertain" in r and type(r["outcome_uncertain"]) is not bool) for r in rows):
            raise ValueError("Invalid queue list")
        queues={"active":sum(r["status"] in ("queued","starting","running") for r in rows),
                "uncertain":sum(r["status"] in ("interrupted","state_unavailable") or r.get("outcome_uncertain") is True for r in rows),
                "sampled":len(rows)}
        queue_failures=sum(r["status"] in ("failed","error") for r in rows)
    except Exception as exc:errors.append("Queues: "+type(exc).__name__)
    try:
        audit=summarize_audit()
    except Exception as exc:
        audit=None
        errors.append("Audit: "+type(exc).__name__)
    return {"cards":cards,"terminal":terminal,"queues":queues,"queue_failures":queue_failures,
            "audit":audit,"errors":errors,"captured_at":captured_at}


def main():
    app=tk.Tk()
    app.title("KAIRO Control — мониторинг")
    scale=max(1.0,float(app.tk.call("tk","scaling"))/(4/3))
    screen_w=max(320,app.winfo_screenwidth()-80)
    screen_h=max(240,app.winfo_screenheight()-100)
    app.geometry(f"{min(screen_w,round(760*scale))}x{min(screen_h,round(680*scale))}")
    app.minsize(min(screen_w,round(690*scale)),min(screen_h,480))
    app.configure(bg=BG)
    style=ttk.Style(app)
    style.theme_use("clam")
    style.configure("Kairo.Horizontal.TProgressbar",troughcolor="#273345",background=GREEN,
                    bordercolor=PANEL,lightcolor=GREEN,darkcolor=GREEN)
    def label(parent,text,size=11,color=FG,bg=BG,bold=False):
        return tk.Label(parent,text=text,bg=bg,fg=color,font=("Segoe UI",size,"bold" if bold else "normal"),anchor="w")
    viewport=tk.Frame(app,bg=BG);viewport.pack(fill="both",expand=True)
    canvas=tk.Canvas(viewport,bg=BG,highlightthickness=0)
    scrollbar=ttk.Scrollbar(viewport,orient="vertical",command=canvas.yview)
    scrollbar.pack(side="right",fill="y")
    canvas.pack(side="left",fill="both",expand=True)
    canvas.configure(yscrollcommand=scrollbar.set)
    frame=tk.Frame(canvas,bg=BG,padx=22,pady=20)
    inner=canvas.create_window(0,0,window=frame,anchor="nw")
    def fit(event):
        canvas.itemconfigure(inner,width=event.width)
        for widget in wrap_widgets:
            widget.configure(wraplength=max(100,event.width-50))
    wrap_widgets=[]
    frame.bind("<Configure>",lambda _:canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.bind("<Configure>",fit)
    app.bind("<MouseWheel>",lambda event:canvas.yview_scroll(-int(event.delta/120),"units"))
    label(frame,"KAIRO CONTROL",20,bold=True).pack(anchor="w")
    label(frame,"Дополнительный мониторинг · можно закрыть в любое время",10,MUTED).pack(anchor="w",pady=(3,14))
    grid=tk.Frame(frame,bg=BG);grid.pack(fill="x")
    for i in range(2):grid.columnconfigure(i,weight=1,uniform="cards")
    cards={}
    for idx,(key,title) in enumerate((("cpu","Процессор"),("ram","Оперативная память"),("gpu","Видеокарта"),("disk","Диск"))):
        card=tk.Frame(grid,bg=PANEL,padx=14,pady=10)
        card.grid(row=idx//2,column=idx%2,sticky="nsew",padx=(0,5) if idx%2==0 else (5,0),pady=5)
        label(card,title,10,MUTED,PANEL).pack(fill="x")
        val=label(card,"—",21,FG,PANEL,True);val.pack(fill="x")
        bar=ttk.Progressbar(card,style="Kairo.Horizontal.TProgressbar",maximum=100);bar.pack(fill="x",pady=5)
        sub=label(card,"",10,MUTED,PANEL);sub.pack(fill="x")
        cards[key]=(val,bar,sub)
    info=label(frame,"Терминал: —",11);info.pack(fill="x",pady=(12,2))
    jobs=label(frame,"Очереди: —",11);jobs.pack(fill="x")
    audit_label=label(frame,"Audit: -",10,MUTED);audit_label.pack(fill="x",pady=(10,2))
    wrap_widgets.extend((info,jobs,audit_label))
    event_label=label(frame,"",10,MUTED);event_label.config(wraplength=620,justify="left");event_label.pack(fill="x");wrap_widgets.append(event_label)
    actions=tk.Frame(frame,bg=BG);actions.pack(fill="x",pady=(10,0))
    last_snapshot=None
    last_snapshot_started=None
    export_message=label(actions,"",10,MUTED);export_message.pack(side="left",fill="x",expand=True)
    def export():
        snapshot=last_snapshot
        snapshot_started=last_snapshot_started
        if snapshot is None or not snapshot_fresh(snapshot_started,time.monotonic()):
            export_message.config(text="Snapshot stale; refresh required")
            return
        dest=filedialog.asksaveasfilename(parent=app,defaultextension=".json",
              filetypes=[("JSON","*.json")],initialfile="KAIRO_dashboard_"+datetime.now().strftime("%Y%m%d_%H%M%S")+".json")
        if not dest:return
        try:
            if not snapshot_fresh(snapshot_started,time.monotonic()):
                export_message.config(text="Snapshot expired; refresh and export again")
                return
            export_snapshot(snapshot,dest)
            export_message.config(text="Snapshot saved locally")
        except Exception as exc:export_message.config(text="Export error: "+type(exc).__name__)
    export_button=ttk.Button(actions,text="Export JSON",command=export,state="disabled")
    export_button.pack(side="right")
    status=label(frame,"",10,MUTED);status.config(wraplength=620,justify="left");status.pack(anchor="w",pady=(10,0));wrap_widgets.append(status)
    results=queue.Queue();busy=False;closing=False
    started=0.0;refresh_timer=None;poll_timer=None
    def card(key,percent,detail):
        val,bar,sub=cards[key]
        val.config(text=f"{float(percent):.1f}%" if percent is not None else "—")
        bar["value"]=max(0,min(100,float(percent or 0)))
        sub.config(text=detail)
    def work():
        collect_into(results)
    def refresh():
        nonlocal busy,started,refresh_timer
        if not busy and not closing and app.state()!="iconic":
            busy=True
            started=time.monotonic()
            try:threading.Thread(target=work,daemon=True).start()
            except Exception as exc:
                busy=False
                status.config(text="Stale / refresh error: "+type(exc).__name__)
                export_button.config(state="disabled")
        if not closing:refresh_timer=app.after(5000,refresh)
    def poll():
        nonlocal busy,last_snapshot,last_snapshot_started,poll_timer
        try:
            envelope=results.get_nowait()
            busy=False
            snapshot=envelope["snapshot"]
            if snapshot is None:
                status.config(text="Stale / refresh failed: "+envelope["error"])
                export_button.config(state="disabled")
                return
            if not snapshot_fresh(started,time.monotonic()):
                status.config(text="Stale / collector result expired")
                export_button.config(state="disabled")
                return
            for key,(value,detail) in snapshot["cards"].items():
                card(key,value,detail)
            terminal=snapshot["terminal"]
            info.config(text="KAIRO Terminal / MT5: unavailable" if terminal is None else
                "KAIRO Terminal: "+("running" if terminal[0] else "not running")+
                "   |   MT5: "+("running" if terminal[1] else "not running"))
            q=snapshot["queues"]
            jobs.config(text="Recent queues: unavailable" if q is None else
                f'Recent queues ({q["sampled"]}/30): active {q["active"]} | uncertain {q["uncertain"]} | failed/error {snapshot["queue_failures"]}')
            audit=snapshot["audit"]
            if not audit or not audit["available"]:
                audit_label.config(text="Audit: unavailable")
                event_label.config(text="")
            else:
                audit_label.config(text=f'Audit (current file tail): {audit["sampled"]} events | failed {audit["failed"]} | malformed {audit["malformed"]}'+(" | incomplete record" if audit.get("incomplete_record") else ""))
                event_label.config(text="Recent: "+", ".join(e["event"] for e in audit["events"]))
            errors=snapshot["errors"]
            stamp=datetime.fromisoformat(snapshot["captured_at"]).astimezone().strftime("%H:%M:%S")
            status.config(text="Updated "+stamp+(" | Partial: "+", ".join(errors) if errors else " | Local monitoring"))
            last_snapshot=snapshot
            last_snapshot_started=started
            export_button.config(state="normal")
        except queue.Empty:
            now=time.monotonic()
            if busy and not snapshot_fresh(started,now):
                status.config(text="Stale / collector still running")
                export_button.config(state="disabled")
            elif last_snapshot is not None and not snapshot_fresh(last_snapshot_started,now):
                status.config(text="Stale / waiting for fresh observation")
                export_button.config(state="disabled")
        except Exception as exc:
            busy=False
            status.config(text="Display error: "+type(exc).__name__)
            export_button.config(state="disabled")
        finally:
            if not closing:poll_timer=app.after(200,poll)
    def close():
        nonlocal closing
        closing=True
        for timer in (refresh_timer,poll_timer):
            if timer is not None:
                app.after_cancel(timer)
        app.destroy()
    app.protocol("WM_DELETE_WINDOW",close)
    refresh();poll();app.mainloop()
if __name__=="__main__":main()
