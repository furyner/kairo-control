"""Read-only exact pixel template matching for explicitly selected visual references.
No inferred actionability, GUI actions, persistent screen recording or external service."""
from __future__ import annotations
import time
from pathlib import Path
from PIL import Image,ImageGrab
from . import screen_v4 as s

def match_exact(image,template,limit=20,budget_ms=1500,candidate_limit=50000):
    if type(limit)!=int or not 1<=limit<=100:raise ValueError("limit must be 1..100")
    if type(budget_ms)!=int or not 50<=budget_ms<=3000:raise ValueError("Invalid time budget")
    if type(candidate_limit)!=int or not 1<=candidate_limit<=100000:raise ValueError("Invalid candidate limit")
    w,h=image.size;tw,th=template.size
    if not 4<=tw<=512 or not 4<=th<=512:raise ValueError("Template dimensions must be 4..512")
    if w*h>8_500_000:raise ValueError("Search area exceeds pixel budget")
    if tw>w or th>h:return {"matches":[],"candidates_checked":0,"partial":False,"reason":None,"elapsed_ms":0.0}
    start=time.perf_counter()
    # Select a distinctive template row; all candidate matches are then verified byte-for-byte.
    raw=(template if template.mode=="RGB" else template.convert("RGB")).tobytes()
    stride=tw*3
    rows=[raw[i*stride:(i+1)*stride] for i in range(th)]
    def diversity(row):
        return len({row[i:i+3] for i in range(0,len(row),3)})
    anchor=max(range(th),key=lambda i:diversity(rows[i]))
    needle=rows[anchor]
    verify_rows=[(j,r) for j,r in enumerate(rows) if j!=anchor]
    pixels=(image if image.mode=="RGB" else image.convert("RGB")).tobytes();pitch=w*3
    matches=[];checked=0;reason=None
    for y in range(h-th+1):
        if (time.perf_counter()-start)*1000>=budget_ms:reason="time_budget";break
        line=pixels[(y+anchor)*pitch:(y+anchor+1)*pitch]
        start_at=0
        while True:
            pos=line.find(needle,start_at)
            if pos<0:break
            start_at=pos+1
            if pos%3:continue
            x=pos//3
            if x+tw>w:continue
            if checked>=candidate_limit:reason="candidate_budget";break
            if (time.perf_counter()-start)*1000>=budget_ms:reason="time_budget";break
            checked+=1
            if all(pixels[(y+j)*pitch+pos:(y+j)*pitch+pos+stride]==r for j,r in verify_rows):
                if len(matches)>=limit:reason="match_limit";break
                matches.append([x,y,x+tw,y+th])
        if reason:break
    return {"matches":matches,"candidates_checked":checked,"partial":bool(reason),"reason":reason,
            "elapsed_ms":round((time.perf_counter()-start)*1000,2)}

def load_template(path):
    p=Path(path)
    if not p.is_file() or p.suffix.lower()!=".png":raise ValueError("Specify an existing local PNG template")
    if p.stat().st_size>2_000_000:raise ValueError("Template file exceeds budget")
    with Image.open(p,formats=["PNG"]) as im:
        if not 4<=im.width<=512 or not 4<=im.height<=512:raise ValueError("Template dimensions must be 4..512")
        if "A" in im.getbands() or "transparency" in im.info:
            raise ValueError("Use an opaque RGB template captured at actual display size")
        return im.convert("RGB")

def find_active(template_path,region=None,limit=20,budget_ms=1500):
    template=load_template(template_path)
    if region is not None and (not isinstance(region,list) or len(region)!=4 or any(type(v)!=int for v in region)):
        raise ValueError("Region must be four physical desktop coordinates")
    start=time.perf_counter()
    with s.physical_dpi():
        before=s.foreground();bounds=s.virtual_bounds()
        layout=s.display_layout()
        if before["minimized"]:raise RuntimeError("Active window minimized")
        rect=s.intersect(before["rect"],bounds)
        if region is not None:
            if s.intersect(rect,region)!=region:raise ValueError("Region outside active window")
            rect=region
        if (rect[2]-rect[0])*(rect[3]-rect[1])>8_500_000:raise ValueError("Search area exceeds pixel budget")
        im=ImageGrab.grab(bbox=tuple(rect),all_screens=True).convert("RGB")
        after=s.foreground()
        if any(before[k]!=after[k] for k in ("handle","pid","rect","dpi","title","minimized")) or s.virtual_bounds()!=bounds or s.display_layout()!=layout:
            raise RuntimeError("Active window changed during capture")
        if im.size!=(rect[2]-rect[0],rect[3]-rect[1]):raise RuntimeError("Capture size mismatch")
    result=match_exact(im,template,limit,budget_ms)
    l,t=rect[:2]
    result["matches"]=[{"image_rect":r,"desktop_rect":[r[0]+l,r[1]+t,r[2]+l,r[3]+t]} for r in result["matches"]]
    result.update({"capture_rect":rect,"image_size":list(im.size),"template_size":list(template.size),
                   "method":"exact_rgb","total_ms":round((time.perf_counter()-start)*1000,2),
                   "note":"Exact opaque template only; scale, theme, antialiasing or animation changes can prevent matches. Multiple matches are ambiguous; no automatic input."})
    return result
