"""Bounded, read-only approximate reference matching. Not a semantic classifier."""
from __future__ import annotations
import time
from PIL import Image, ImageChops, ImageGrab
from . import screen_v4 as s
from .visual_template import load_template

def validate(scales,tolerance,limit,budget_ms):
    if not isinstance(scales,list) or not 1<=len(scales)<=5 or any(type(v) not in (int,float) or not .75<=v<=1.5 for v in scales):
        raise ValueError("Provide 1..5 scales in 0.75..1.5")
    if type(tolerance)!=int or not 0<=tolerance<=40:raise ValueError("Tolerance must be 0..40")
    if type(limit)!=int or not 1<=limit<=50:raise ValueError("Limit must be 1..50")
    if type(budget_ms)!=int or not 100<=budget_ms<=3000:raise ValueError("Budget must be 100..3000 ms")

def anchors(t):
    w,h=t.size
    # Choose at most eight rare, spatially separated colors on a small grid.
    counts={color:n for n,color in t.getcolors(maxcolors=w*h)}
    pts=[(x,y,t.getpixel((x,y))) for y in range(0,h,max(1,h//16)) for x in range(0,w,max(1,w//16))]
    pts.sort(key=lambda p:counts[p[2]])
    selected=[]
    for x,y,c in pts:
        if all(abs(x-a)+abs(y-b)>=max(2,min(w,h)//5) for a,b,_ in selected):
            selected.append((x,y,c))
            if len(selected)>=8:break
    return selected

def match_adaptive(image,template,scales=None,tolerance=12,limit=20,budget_ms=1500):
    scales=[1.0] if scales is None else scales
    validate(scales,tolerance,limit,budget_ms)
    w,h=image.size
    if w*h>8_500_000:raise ValueError("Image exceeds pixel budget")
    if not 4<=template.width<=512 or not 4<=template.height<=512:raise ValueError("Invalid template dimensions")
    start=time.perf_counter()
    image=image.convert("RGB");channels=image.split();template=template.convert("RGB")
    matches=[];checked=0;reason=None;completed=[];sizes=set()
    def expired():return (time.perf_counter()-start)*1000>=budget_ms
    for scale in scales:
        tw,th=max(4,round(template.width*scale)),max(4,round(template.height*scale))
        if (tw,th) in sizes:continue
        sizes.add((tw,th))
        if tw>w or th>h:completed.append(scale);continue
        if tw>768 or th>768:raise ValueError("Scaled template too large")
        t=template.resize((tw,th),Image.Resampling.BILINEAR)
        cw,ch=w-tw+1,h-th+1
        mask=None
        for ax,ay,rgb in anchors(t):
            if expired():reason="time_budget";break
            layer=None
            for c,v in zip(channels,rgb):
                lut=[255 if abs(i-v)<=tolerance else 0 for i in range(256)]
                m=c.crop((ax,ay,ax+cw,ay+ch)).point(lut)
                layer=m if layer is None else ImageChops.darker(layer,m)
            mask=layer if mask is None else ImageChops.darker(mask,layer)
            if not mask.getbbox():break
        if reason:break
        if mask is None or not mask.getbbox():completed.append(scale);continue
        bits=mask.tobytes();pos=0
        while True:
            at=bits.find(b"\xff",pos)
            if at<0:break
            pos=at+1
            if expired():reason="time_budget";break
            if checked>=15000:reason="candidate_budget";break
            checked+=1
            y,x=divmod(at,cw)
            diff=ImageChops.difference(image.crop((x,y,x+tw,y+th)),t)
            r,g,b=diff.split()
            peak=ImageChops.lighter(ImageChops.lighter(r,g),b)
            hist=peak.histogram()
            fraction=sum(hist[:tolerance+1])/(tw*th)
            # Score is pixel agreement, not a statistical confidence.
            if fraction>=.98:
                if len(matches)>=limit:reason="match_limit";break
                matches.append({"image_rect":[x,y,x+tw,y+th],"scale":scale,"pixel_agreement":round(fraction,6),
                    "mean_max_channel_error":round(sum(i*n for i,n in enumerate(hist))/(tw*th),3)})
        if reason:break
        completed.append(scale)
    matches.sort(key=lambda m:(-m["pixel_agreement"],m["mean_max_channel_error"],m["image_rect"]))
    return {"matches":matches,"scales_completed":completed,"partial":bool(reason),"reason":reason,
            "candidates_checked":checked,"elapsed_ms":round((time.perf_counter()-start)*1000,2),
            "method":"anchor_filtered_rgb","exhaustive":False,
            "note":"Heuristic anchor filter can miss matches with changed anchor pixels. Scores are pixel agreement, not probability. Only explicitly requested scales; overlapping matches may be ambiguous. No automatic input."}

def find_active(template_path,region=None,scales=None,tolerance=12,limit=20,budget_ms=1500):
    validate([1.0] if scales is None else scales,tolerance,limit,budget_ms)
    if region is not None and (not isinstance(region,list) or len(region)!=4 or any(type(v)!=int for v in region)):
        raise ValueError("Region must contain four physical coordinates")
    start=time.perf_counter();template=load_template(template_path)
    with s.physical_dpi():
        before=s.foreground();bounds=s.virtual_bounds()
        layout=s.display_layout()
        if before["minimized"]:raise RuntimeError("Active window minimized")
        rect=s.intersect(before["rect"],bounds)
        if region is not None:
            if s.intersect(rect,region)!=region:raise ValueError("Region outside active window")
            rect=region
        if (rect[2]-rect[0])*(rect[3]-rect[1])>8_500_000:raise ValueError("Region exceeds budget")
        im=ImageGrab.grab(bbox=tuple(rect),all_screens=True).convert("RGB")
        after=s.foreground()
        if any(before[k]!=after[k] for k in ("handle","pid","rect","dpi","title","minimized")) or s.virtual_bounds()!=bounds or s.display_layout()!=layout:
            raise RuntimeError("Window changed during capture")
        if im.size!=(rect[2]-rect[0],rect[3]-rect[1]):raise RuntimeError("Capture size mismatch")
    result=match_adaptive(im,template,scales,tolerance,limit,budget_ms)
    l,t=rect[:2]
    for m in result["matches"]:
        x,y,r,b=m["image_rect"];m["desktop_rect"]=[x+l,y+t,r+l,b+t]
    result.update({"capture_rect":rect,"image_size":list(im.size),"template_size":list(template.size),
                   "tolerance":tolerance,"total_ms":round((time.perf_counter()-start)*1000,2)})
    return result
