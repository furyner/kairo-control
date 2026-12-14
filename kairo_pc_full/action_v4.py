"""V4.0B: short, explicitly requested GUI sequences bound to a recent observation.
No automatic retries of input; no background execution. Screen/UIA data is untrusted.

Frame contract:
  The action frame is captured AFTER the UIA walk, so the window had time to
  repaint, and it is only accepted once two consecutive grabs agree.
  meta["frame_after_uia"] records capture provenance; meta["frame_settled"] records the
  settle outcome and meta["frame_error"] the reason when settling failed.
  A pixel step is refused outright on an unsettled frame; element steps still
  re-resolve by selector and compare the live rectangle.
"""
from __future__ import annotations
import copy, threading, time
from collections import OrderedDict
from datetime import datetime, timezone
from . import screen_v4 as s
from .desktop_v3 import GUI_LOCK

TTL=90
MAX_SNAPSHOTS=3
CACHE=OrderedDict()
LOCK=threading.RLock()

def _settled(meta,im):
    """Return (frame, settled, error). Never silently upgrades a bad frame."""
    box=meta.get("capture_rect")
    if not box:return im,False,"no_geometry"
    from PIL import ImageGrab
    box=tuple(box);frame=im;end=time.monotonic()+0.6
    while True:
        try:now=ImageGrab.grab(bbox=box,all_screens=True).convert("RGB")
        except OSError:return frame,False,"settle_grab_failed"
        if now.size!=frame.size:return frame,False,"settle_size_changed"
        identical=now.tobytes()==frame.tobytes()
        if time.monotonic()>=end:return frame,False,"settle_timeout"
        if identical:return now,True,None
        frame=now
        if time.monotonic()>=end:return frame,False,"settle_timeout"
        time.sleep(.05)

def remember(meta,im,settled=True,error=None,*,after_uia=True):
    # Provenance is always published, even when the frame is not stored.
    meta["frame_after_uia"]=bool(after_uia)
    meta["frame_settled"]=False
    meta["frame_action_usable"]=False
    meta["frame_error"]=error
    # Fallback is the original preview, not a newly captured frame.
    meta["frame_captured_utc"]=(datetime.now(timezone.utc).isoformat() if after_uia
                                else meta.get("captured_utc"))
    meta["frame_uia_atomicity_verified"]=False
    if not meta["consistent_window"]:
        meta["frame_error"]=error or "inconsistent_window"
        return
    if im.width*im.height>8_500_000:
        meta["frame_error"]=error or "frame_too_large"
        return
    if settled:im,settled,error=_settled(meta,im)
    meta["frame_settled"]=bool(settled)
    meta["frame_action_usable"]=bool(settled)
    meta["frame_error"]=error
    with LOCK:
        now=time.monotonic()
        for k in list(CACHE):
            if now-CACHE[k][0]>TTL:del CACHE[k]
        CACHE[meta["snapshot_id"]]=(now,copy.deepcopy(meta),im)
        while len(CACHE)>MAX_SNAPSHOTS:CACHE.popitem(last=False)

def lookup(snapshot_id):
    with LOCK:
        item=CACHE.get(snapshot_id)
        if item is None or time.monotonic()-item[0]>TTL:
            CACHE.pop(snapshot_id,None)
            raise ValueError("Snapshot expired or unknown; obtain a new observation")
        return item

def _descendants(root,criteria):
    """pywinauto 0.6.9 build_condition() has no auto_id keyword.
    Fall back to a supported condition plus exact Python-side filtering."""
    try:
        return list(root.descendants(**criteria))
    except TypeError:
        base={k:v for k,v in criteria.items() if k in ("control_type","title")}
        rows=list(root.descendants(**base))
        auto=criteria.get("auto_id")
        if auto is not None:rows=[w for w in rows if str(w.element_info.automation_id or "")==auto]
        return rows

def _same_window(a,b):
    return all(a[k]==b[k] for k in ("handle","pid","rect","dpi","title")) and not b["minimized"]

def _guard(meta):
    if not _same_window(meta["foreground"],s.foreground()):
        raise RuntimeError("Foreground window or geometry changed; re-observe")
    if meta["virtual_bounds"]!=s.virtual_bounds():
        raise RuntimeError("Display geometry changed; re-observe")

def _point(meta,x,y):
    import win32gui,win32con
    h=win32gui.WindowFromPoint((x,y))
    if not h or win32gui.GetAncestor(h,win32con.GA_ROOT)!=meta["foreground"]["handle"]:
        raise RuntimeError("Target point is not in the expected foreground window")
    if not any(m["left"]<=x<m["right"] and m["top"]<=y<m["bottom"] for m in meta["monitors"]):
        raise RuntimeError("Point outside monitor")

def _fresh_patch(meta,im,x,y):
    from PIL import ImageGrab
    l,t,r,b=meta["capture_rect"]
    box=s.intersect([x-12,y-12,x+13,y+13],[l,t,r,b])
    old=im.crop((box[0]-l,box[1]-t,box[2]-l,box[3]-t))
    # A repaint can lag the UIA update; allow a short bounded settle, still fail closed.
    end=time.monotonic()+0.3
    while True:
        try:now=ImageGrab.grab(bbox=tuple(box),all_screens=True).convert("RGB")
        except OSError as e:raise RuntimeError("Frame capture failed at target") from e
        if old.size==now.size and old.tobytes()==now.tobytes():return
        if time.monotonic()>=end:
            raise RuntimeError("Pixels at target changed; obtain new observation")
        time.sleep(.04)

def _element(meta,element_id):
    from pywinauto import Desktop
    matches=[e for e in meta["uia"]["elements"] if e["id"]==element_id]
    if len(matches)!=1:raise ValueError("Unknown snapshot element")
    target=matches[0]
    if target["password"] or not target["enabled"] or not target["visible"]:
        raise ValueError("Element unavailable or password field")
    if not target["automation_id"] and not target["name"]:
        raise ValueError("Element has no stable selector; use verified pixel coordinates")
    root=Desktop(backend="uia").window(handle=meta["foreground"]["handle"])
    criteria={"control_type":target["type"]}
    if target["automation_id"]:criteria["auto_id"]=target["automation_id"]
    if target["name"]:criteria["title"]=target["name"]
    rows=_descendants(root,criteria)
    if len(rows)!=1:raise RuntimeError("Element missing or ambiguous")
    w=rows[0];r=w.rectangle()
    if [r.left,r.top,r.right,r.bottom]!=target["rect"] or not w.is_enabled() or not w.is_visible() or w.element_info.element.CurrentIsPassword:
        raise RuntimeError("Element changed; re-observe")
    return w,target

def _wait(meta,step):
    from pywinauto import Desktop
    end=time.monotonic()+step.get("timeout_ms",2000)/1000
    while True:
        _guard(meta)
        root=Desktop(backend="uia").window(handle=meta["foreground"]["handle"])
        criteria={"title":step["name"]} if "name" in step else {"auto_id":step["automation_id"]}
        if "control_type" in step:criteria["control_type"]=step["control_type"]
        rows=[w for w in _descendants(root,criteria) if w.is_visible()]
        if step["action"]=="wait_present" and len(rows)==1:return
        if step["action"]=="wait_absent" and not rows:return
        if time.monotonic()>=end:raise TimeoutError("Expected UIA state not observed")
        time.sleep(.08)

def validate(steps):
    if not isinstance(steps,list) or not 1<=len(steps)<=12:raise ValueError("Expected 1-12 steps")
    for st in steps:
        if not isinstance(st,dict):raise ValueError("Invalid step")
        op=st.get("action")
        fields={"click_pixel":{"x","y"},"click_element":{"element_id"},"invoke_element":{"element_id"},
                "type_text":{"text","element_id"},"wait_present":{"name","automation_id","control_type","timeout_ms"},
                "wait_absent":{"name","automation_id","control_type","timeout_ms"}}
        if op not in fields or set(st)-fields[op]-{"action"}:raise ValueError("Unsupported step or fields")
        if op=="click_pixel" and any(type(st.get(k))!=int for k in ("x","y")):raise ValueError("Integer pixel coordinates required")
        if op in ("click_element","invoke_element","type_text") and (type(st.get("element_id"))!=int or st["element_id"]<1):raise ValueError("Valid element ID required")
        if op=="type_text" and (not isinstance(st.get("text"),str) or not 1<=len(st["text"])<=4000 or any(ord(c)<32 for c in st["text"])):raise ValueError("Invalid text")
        if op.startswith("wait_"):
            if ("name" in st)==("automation_id" in st):raise ValueError("Exactly one wait selector required")
            if any(not isinstance(st[k],str) or not st[k] or len(st[k])>200 for k in ("name","automation_id","control_type") if k in st):raise ValueError("Invalid selector")
            if type(st.get("timeout_ms",2000))!=int or not 100<=st.get("timeout_ms",2000)<=5000:raise ValueError("Invalid timeout")
    if sum(st.get("timeout_ms",2000) for st in steps if st["action"].startswith("wait_"))>15000:raise ValueError("Total wait budget exceeded")
    if steps[-1]["action"] not in ("wait_present","wait_absent","type_text"):raise ValueError("Final explicit verification required")

def _note():
    return ("Only explicit postconditions are verified. outcome=verified requires every "
            "step to run and the final postcondition to pass with no uncertain step. "
            "Never retry uncertain input automatically. Obtain a fresh snapshot.")

def execute(snapshot_id,steps):
    import pyautogui as pag
    from .native_input import type_unicode
    validate(steps)
    start=time.perf_counter()
    with GUI_LOCK,s.physical_dpi():
        created,meta,im=lookup(snapshot_id)
        if meta["scope"]!="active":raise ValueError("Use an active-window snapshot for actions")
        if not meta["consistent_window"]:raise ValueError("Inconsistent snapshot")
        # Consume once, even on failure: prevents replay after uncertain input.
        with LOCK:CACHE.pop(snapshot_id,None)
        settled=bool(meta.get("frame_settled"))
        if not settled and any(st["action"]=="click_pixel" for st in steps):
            return {"ok":False,"outcome":"blocked","blocked_reason":meta.get("frame_error") or "frame_unsettled",
                    "frame_settled":False,"frame_action_usable":False,"frame_error":meta.get("frame_error"),
                    "results":[],"planned":len(steps),"not_run":len(steps),
                    "elapsed_ms":round((time.perf_counter()-start)*1000,2),"note":_note()}
        results=[]
        for i,st in enumerate(steps):
            t=time.perf_counter();op=st["action"];sent=False
            try:
                if time.monotonic()-created>TTL:raise RuntimeError("Snapshot expired")
                _guard(meta)
                if op=="click_pixel":
                    x,y=s.pixel_to_desktop(meta,st["x"],st["y"])
                    _point(meta,x,y);_fresh_patch(meta,im,x,y);_guard(meta)
                    sent=True;pag.click(x,y)
                elif op in ("click_element","invoke_element","type_text"):
                    w,target=_element(meta,st["element_id"])
                    r=target["rect"];x=(r[0]+r[2])//2;y=(r[1]+r[3])//2
                    _point(meta,x,y);_guard(meta)
                    if op=="click_element":
                        sent=True;pag.click(x,y)
                    elif op=="invoke_element":
                        sent=True;w.invoke()
                    else:
                        if target["type"]!="Edit" or not w.has_keyboard_focus():raise RuntimeError("Expected edit is not focused")
                        # Verify exact append to an existing empty edit. Never return field value.
                        if w.iface_value.CurrentValue!="":raise RuntimeError("Edit must be empty; re-observe")
                        sent=True;type_unicode(st["text"],meta["foreground"]["handle"])
                        end=time.monotonic()+2
                        while True:
                            _guard(meta)
                            if w.iface_value.CurrentValue==st["text"]:break
                            if time.monotonic()>=end:raise TimeoutError("Input equality not observed")
                            time.sleep(.05)
                else:_wait(meta,st)
                results.append({"index":i,"action":op,"status":"verified" if op.startswith("wait_") or op=="type_text" else "sent","ms":round((time.perf_counter()-t)*1000,2)})
            except Exception as e:
                results.append({"index":i,"action":op,"status":"uncertain" if sent else "failed","error_type":type(e).__name__,"error":str(e)[:300] if op!="type_text" else "Input not verified; re-observe","ms":round((time.perf_counter()-t)*1000,2)})
                break
        uncertain=any(r["status"]=="uncertain" for r in results)
        complete=len(results)==len(steps)
        last_verified=bool(results) and results[-1]["status"]=="verified"
        ok=complete and last_verified and not uncertain
        outcome="verified" if ok else ("uncertain" if uncertain else "failed")
        return {"ok":ok,"outcome":outcome,"frame_settled":settled,"frame_action_usable":settled,"frame_error":meta.get("frame_error"),
                "results":results,"planned":len(steps),"not_run":len(steps)-len(results),
                "elapsed_ms":round((time.perf_counter()-start)*1000,2),"note":_note()}
