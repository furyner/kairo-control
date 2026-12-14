"""V4.0C read-only image comparison. On-demand; no desktop recording or input."""
from __future__ import annotations
import io, time
from PIL import Image, ImageChops
from . import screen_v4 as s

def compare_images(before,after,threshold=12,tile=64):
    if type(threshold)!=int or not 0<=threshold<=255:raise ValueError("threshold must be 0..255")
    if type(tile)!=int or not 16<=tile<=256:raise ValueError("tile must be 16..256")
    if before.size!=after.size:raise ValueError("Images have different sizes")
    w,h=before.size
    if w<=0 or h<=0:raise ValueError("Images must have positive dimensions")
    if w*h>8_500_000:raise ValueError("Image exceeds pixel budget")
    start=time.perf_counter()
    diff=ImageChops.difference(before if before.mode=="RGB" else before.convert("RGB"),after if after.mode=="RGB" else after.convert("RGB"))
    exact_bounds=diff.getbbox()
    bounds=None
    n=0
    regions=[];total_regions=0
    if exact_bounds and threshold<255:
        ox,oy,rx,by=exact_bounds
        cut=diff if exact_bounds==(0,0,w,h) else diff.crop(exact_bounds)
        r,g,b=cut.split()
        peak=ImageChops.lighter(ImageChops.lighter(r,g),b)
        mask=peak.point([0 if i<=threshold else 255 for i in range(256)])
        local=mask.getbbox()
        if local:
            l,t,rr,bb=local
            bounds=(l+ox,t+oy,rr+ox,bb+oy)
            n=(mask if local==(0,0,mask.width,mask.height) else mask.crop(local)).histogram()[255]
            left,top,right,bottom=bounds
            for y in range(top//tile*tile,bottom,tile):
                for x in range(left//tile*tile,right,tile):
                    box=(x,y,min(x+tile,w),min(y+tile,h))
                    section=mask.crop((max(x,ox)-ox,max(y,oy)-oy,min(box[2],rx)-ox,min(box[3],by)-oy))
                    count=section.histogram()[255] if len(regions)<64 else int(section.getbbox() is not None)
                    if count:
                        total_regions+=1
                        if len(regions)<64:regions.append({"rect":list(box),"changed_pixels":count})
    return {"image_size":[w,h],"threshold":threshold,"changed_pixels":n,
            "exact_rgb_match":exact_bounds is None, "within_threshold":n==0,
            "changed_percent":round(100*n/(w*h),6),"changed_rect":list(bounds) if bounds else None,
            "tiles":regions,"total_changed_tiles":total_regions,"tiles_truncated":total_regions>len(regions),
            "elapsed_ms":round((time.perf_counter()-start)*1000,2),
            "note":"Pixel differences are not semantic UI changes; animation and rendering may cause changes."}

def compare_image_payloads(before,after,threshold=12):
    """Compare two explicitly supplied still-image payloads offline.
    No filesystem access, capture, action integration or image retention.
    Exact match refers to decoded RGB pixels, not encoded bytes or provenance.
    """
    if type(threshold)!=int or not 0<=threshold<=255:
        raise ValueError("threshold must be 0..255")
    def decode(data):
        if type(data)!=bytes or not 1<=len(data)<=8*1024*1024:
            raise ValueError("Expected bounded image bytes")
        try:
            with Image.open(io.BytesIO(data),formats=("PNG","JPEG")) as im:
                if getattr(im,"n_frames",1)!=1 or im.width*im.height>8_500_000:
                    raise ValueError("Expected a bounded still image")
                fmt=im.format
                return im.convert("RGB"),fmt
        except (OSError,Image.DecompressionBombError) as exc:
            raise ValueError("Invalid image payload") from exc
    a,af=decode(before);b,bf=decode(after)
    if a.size!=b.size:
        return {"comparable":False,"reason":"different_dimensions",
                "before_size":list(a.size),"after_size":list(b.size),
                "exact_rgb_match":False,"within_threshold":None}
    result=compare_images(a,b,threshold)
    result.update({"comparable":True,"encoded_bytes_match":before==after,
                   "before_format":af,"after_format":bf})
    return result

def compare_active_frames(interval_ms=250,region=None,threshold=12):
    """Read-only pair of captures within the current active window. No images retained."""
    from PIL import ImageGrab
    if type(interval_ms)!=int or not 50<=interval_ms<=2000:raise ValueError("interval_ms must be 50..2000")
    if type(threshold)!=int or not 0<=threshold<=255:raise ValueError("threshold must be 0..255")
    if region is not None and (not isinstance(region,list) or len(region)!=4 or any(type(v)!=int for v in region)):
        raise ValueError("Region must be four physical desktop coordinates")
    start=time.perf_counter()
    with s.physical_dpi():
        first=s.foreground()
        if first["minimized"]:raise RuntimeError("Active window minimized")
        bounds=s.virtual_bounds()
        layout=s.display_layout()
        rect=s.intersect(first["rect"],bounds)
        if region is not None:
            if s.intersect(region,rect)!=region:raise ValueError("Region outside active window")
            rect=region
        if (rect[2]-rect[0])*(rect[3]-rect[1])>8_500_000:raise ValueError("Region exceeds pixel budget")
        def guard():
            now=s.foreground()
            if any(first[k]!=now[k] for k in ("handle","pid","rect","dpi","title","minimized")) or s.virtual_bounds()!=bounds or s.display_layout()!=layout:
                raise RuntimeError("Window or desktop changed during observation")
        guard()
        a=ImageGrab.grab(bbox=tuple(rect),all_screens=True).convert("RGB")
        t=time.perf_counter()
        time.sleep(interval_ms/1000)
        guard()
        b=ImageGrab.grab(bbox=tuple(rect),all_screens=True).convert("RGB")
        actual_interval=(time.perf_counter()-t)*1000
        guard()
    if a.size!=(rect[2]-rect[0],rect[3]-rect[1]) or b.size!=a.size:raise RuntimeError("Capture dimensions mismatch")
    result=compare_images(a,b,threshold)
    l,t=rect[:2]
    def physical(r):return [r[0]+l,r[1]+t,r[2]+l,r[3]+t]
    result["capture_rect"]=rect
    result["changed_rect_desktop"]=physical(result["changed_rect"]) if result["changed_rect"] else None
    for tile in result["tiles"]:tile["desktop_rect"]=physical(tile["rect"])
    result["actual_interval_ms"]=round(actual_interval,2)
    result["total_ms"]=round((time.perf_counter()-start)*1000,2)
    return result
