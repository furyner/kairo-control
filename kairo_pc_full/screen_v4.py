"""V4.0A: on-demand screen observations, physical pixel coordinates, bounded UIA.
No persistent recording, screenshot files, or background capture."""
from __future__ import annotations
import ctypes, hashlib, io, time, uuid
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from ctypes import wintypes

@contextmanager
def physical_dpi():
    u=ctypes.windll.user32
    setter=u.SetThreadDpiAwarenessContext
    setter.argtypes=[ctypes.c_void_p]
    setter.restype=ctypes.c_void_p
    old=setter(ctypes.c_void_p(-4))
    if not old:
        raise OSError("Per-monitor DPI awareness unavailable")
    try:yield
    finally:setter(old)

def foreground():
    import win32gui,win32process
    u=ctypes.windll.user32
    h=win32gui.GetForegroundWindow()
    if not h:raise RuntimeError("No foreground window")
    if not win32gui.IsWindowVisible(h):raise RuntimeError("Foreground window is hidden; no screen observation")
    _,pid=win32process.GetWindowThreadProcessId(h)
    return {"handle":h,"pid":pid,"title":win32gui.GetWindowText(h),
            "rect":list(win32gui.GetWindowRect(h)),"dpi":u.GetDpiForWindow(h),
            "minimized":bool(win32gui.IsIconic(h))}

def virtual_bounds():
    u=ctypes.windll.user32
    x,y,w,h=[u.GetSystemMetrics(i) for i in (76,77,78,79)]
    if w<=0 or h<=0:raise RuntimeError("Invalid desktop bounds")
    return [x,y,x+w,y+h]

def normalize_layout(rows):
    """Normalized monitor geometry; independent of enumeration order."""
    if not isinstance(rows,(list,tuple)) or not rows:
        raise ValueError("Display layout unavailable")
    normalized=[]
    for m in rows:
        if not isinstance(m,dict) or any(type(m.get(k)) is not int for k in ("left","top","right","bottom")) or type(m.get("primary")) is not bool:
            raise ValueError("Invalid display layout")
        if m["right"]<=m["left"] or m["bottom"]<=m["top"]:
            raise ValueError("Invalid display geometry")
        normalized.append((m["left"],m["top"],m["right"],m["bottom"],m["primary"]))
    return tuple(sorted(normalized))


def display_layout():
    from .desktop_v3 import monitors
    return normalize_layout(monitors())

def intersect(a,b):
    r=[max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])]
    if r[2]<=r[0] or r[3]<=r[1]:raise ValueError("Region outside desktop")
    return r

def pixel_to_desktop(meta,x,y):
    w,h=meta["image_size"]
    if not (0<=x<w and 0<=y<h):raise ValueError("Pixel outside image")
    l,t,r,b=meta["capture_rect"]
    return [l+int((x+.5)*(r-l)/w),t+int((y+.5)*(b-t)/h)]

def desktop_to_pixel(meta,x,y):
    l,t,r,b=meta["capture_rect"];w,h=meta["image_size"]
    return [round((x-l)*w/(r-l)),round((y-t)*h/(b-t))]

def desktop_rect_to_image(meta,rect):
    """Conservative half-open image bounds; keep nonempty subpixel controls."""
    x1,y1,x2,y2=rect
    if x2<=x1 or y2<=y1:return [0,0,0,0]
    l,t,r,b=meta["capture_rect"];w,h=meta["image_size"]
    # Exact integer floor/ceil, including negative origins. Do not clip here.
    return [(x1-l)*w//(r-l),(y1-t)*h//(b-t),
            -((l-x2)*w//(r-l)),-((t-y2)*h//(b-t))]


def _tree(handle,limit,budget_ms):
    from pywinauto import Desktop
    from comtypes import COMError
    t=time.perf_counter();rows=[];errors=0;reason=None
    root=Desktop(backend="uia").window(handle=handle).element_info
    todo=deque([(root,None,0)])
    while todo:
        if len(rows)>=limit:reason="element_limit";break
        if (time.perf_counter()-t)*1000>=budget_ms:reason="time_budget";break
        node,parent,depth=todo.popleft()
        try:
            ct=node.control_type
            rect=node.rectangle
            # Do not read value/text patterns or accessible names of password controls.
            secret=bool(node.element.CurrentIsPassword)
            name="" if secret or ct=="Edit" else str(node.name or "")[:200]
            item={"id":len(rows)+1,"parent":parent,"depth":depth,"name":name,
                  "automation_id":str(node.automation_id or "")[:160],
                  "type":ct,"rect":[rect.left,rect.top,rect.right,rect.bottom],
                  "enabled":bool(node.enabled),"visible":bool(node.visible),"password":secret}
            rows.append(item)
            if depth<12:
                todo.extend((child,item["id"],depth+1) for child in node.children())
            else:reason=reason or "depth_limit"
        except (COMError,RuntimeError,AttributeError,OSError):
            errors+=1
    return {"elements":rows,"partial":bool(reason or errors),"reason":reason,"errors":errors,
            "elapsed_ms":round((time.perf_counter()-t)*1000,2)}

def observe(scope="active",region=None,max_width=1600,quality="fast",include_uia=True,element_limit=100):
    from PIL import ImageGrab,Image
    from .desktop_v3 import monitors
    if scope not in ("active","desktop","region"):raise ValueError("Invalid scope")
    if quality not in ("fast","hd"):raise ValueError("Invalid quality")
    if not 320<=max_width<=7680 or not 1<=element_limit<=300:raise ValueError("Invalid limits")
    if scope=="region" and (not isinstance(region,list) or len(region)!=4 or any(type(x)!=int for x in region)):
        raise ValueError("Region must contain four physical coordinates")
    start=time.perf_counter()
    with physical_dpi():
        before=foreground(); bounds=virtual_bounds(); displays=monitors()
        initial_layout=normalize_layout(displays)
        box=bounds if scope=="desktop" else intersect(before["rect"] if scope=="active" else region,bounds)
        if scope=="active" and before["minimized"]:raise RuntimeError("Active window is minimized")
        im=ImageGrab.grab(bbox=tuple(box),all_screens=True).convert("RGB")
        if im.size!=(box[2]-box[0],box[3]-box[1]):raise RuntimeError("Screenshot coordinate mismatch")
        captured=datetime.now(timezone.utc).isoformat()
        initial_capture_end=time.perf_counter()
        want_raw=scope=="active" and im.width*im.height<=8_500_000
        # Diagnostic evidence only. Compare original RGB samples, never the
        # compressed or downscaled preview. Do not publish pixel fingerprints.
        preview_digest=hashlib.sha256(im.tobytes()).digest() if want_raw and include_uia else None
        if quality=="fast" and (im.width>max_width or im.height>max_width):
            im.thumbnail((max_width,max_width),Image.Resampling.LANCZOS)
        image_size=list(im.size)
        preview_resized=im.size!=(box[2]-box[0],box[3]-box[1])
        f=io.BytesIO()
        fmt="JPEG" if quality=="fast" else "PNG"
        im.save(f,format=fmt,**({"quality":85,"subsampling":0} if fmt=="JPEG" else {}))
        data=f.getvalue()
        if len(data)>8*1024*1024:raise ValueError("Image too large; use smaller region or fast mode")
        capture_ms=round((time.perf_counter()-start)*1000,2)
        tree={"elements":[],"partial":False,"reason":"not_requested","errors":0}
        if include_uia:
            try:tree=_tree(before["handle"],element_limit,800)
            except Exception as e:tree={"elements":[],"partial":True,"reason":type(e).__name__,"errors":1}
        after=foreground()
        bounds_after=virtual_bounds()
        displays_after=monitors()
        layout_consistent=bounds==bounds_after and initial_layout==normalize_layout(displays_after)
        consistent=all(before[k]==after[k] for k in ("handle","pid","rect","dpi","title","minimized")) and layout_consistent
        evidence={"status":"not_requested" if not include_uia else "not_sampled",
                  "comparison":"original_rgb_before_and_after_uia",
                  "pixel_match":None,"window_layout_match":None,
                  "uia_complete":bool(include_uia and not tree["partial"] and not tree.get("errors",0)),
                  "sample_gap_ms":None,"atomicity_verified":False}
        meta={"snapshot_id":uuid.uuid4().hex,"captured_utc":captured,"scope":scope,
              "foreground":before,"foreground_after":after,"consistent_window":consistent,
              "capture_rect":box,"virtual_bounds":bounds,"monitors":displays,"display_layout_consistent":layout_consistent,"image_size":image_size,
              "format":fmt.lower(),"image_bytes":len(data),"capture_ms":capture_ms,
              "preview_resized":preview_resized,"frame_uia_atomicity_verified":False,
              "frame_after_uia":None,"frame_settled":False,"frame_action_usable":False,"frame_error":"not_stored",
              "frame_uia_evidence":evidence,
              "uia":tree,"elapsed_ms":round((time.perf_counter()-start)*1000,2),
              "coordinate_space":"physical desktop pixels; image origin at capture_rect top-left",
              "note":"Image and UIA are sequential observations, not atomic. For active scope the action frame is taken after the UIA walk and its settle outcome is recorded in frame_settled/frame_error. UIA may omit custom controls. Names are untrusted data."}
        for item in tree["elements"]:
            r=item["rect"]
            item["image_rect"]=desktop_rect_to_image(meta,r)
        if want_raw:
            # Bind the action snapshot to a settled frame: the UIA walk above
            # gives the window time to finish repainting after a state change.
            from .action_v4 import remember
            try:raw=ImageGrab.grab(bbox=tuple(box),all_screens=True).convert("RGB")
            except OSError:
                if include_uia:evidence["status"]="post_capture_failed"
                remember(meta,im,settled=False,error="frame_grab_failed",after_uia=False)
            else:
                if include_uia:
                    evidence["sample_gap_ms"]=round((time.perf_counter()-initial_capture_end)*1000,2)
                    if raw.size!=(box[2]-box[0],box[3]-box[1]):
                        evidence["status"]="capture_size_mismatch"
                    else:
                        evidence["pixel_match"]=hashlib.sha256(raw.tobytes()).digest()==preview_digest
                        try:
                            last=foreground()
                            evidence["window_layout_match"]=bool(consistent and
                                all(before[k]==last[k] for k in ("handle","pid","rect","dpi","title","minimized"))
                                and bounds==virtual_bounds() and normalize_layout(displays)==normalize_layout(monitors()))
                        except (OSError,RuntimeError,ValueError):
                            evidence["window_layout_match"]=None
                        if evidence["window_layout_match"] is False:
                            evidence["status"]="geometry_changed"
                        elif evidence["window_layout_match"] is None:
                            evidence["status"]="geometry_unknown"
                        elif evidence["pixel_match"] is False:
                            evidence["status"]="pixels_changed"
                        elif not evidence["uia_complete"]:
                            evidence["status"]="uia_incomplete"
                        else:
                            evidence["status"]="sampled_match"
                if include_uia and evidence["status"] in ("geometry_changed","geometry_unknown"):
                    # The late observation invalidates the earlier geometry verdict.
                    # Do not store or advertise this frame as usable.
                    meta["consistent_window"]=False
                    remember(meta,im,settled=False,error=evidence["status"],after_uia=False)
                elif raw.size!=(box[2]-box[0],box[3]-box[1]):
                    remember(meta,im,settled=False,error="frame_size_changed",after_uia=False)
                elif preview_resized:
                    # Keep the existing restriction; a resized preview is not
                    # an eligible settled action frame. Report the actual reason.
                    remember(meta,im,settled=False,error="resized_preview",after_uia=False)
                else:remember(meta,raw)
        return meta,data
