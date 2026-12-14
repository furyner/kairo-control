"""Short on-demand diagnostic sampling. No screenshots persisted or returned."""
from __future__ import annotations
import time, statistics
from PIL import ImageGrab, ImageChops
from . import screen_v4 as s

def validate(samples,interval_ms,region,threshold):
    if type(samples)!=int or not 3<=samples<=30:raise ValueError("samples must be 3..30")
    if type(interval_ms)!=int or not 80<=interval_ms<=1000:raise ValueError("interval_ms must be 80..1000")
    if (samples-1)*interval_ms>5000:raise ValueError("Sampling window exceeds 5 seconds")
    if type(threshold)!=int or not 0<=threshold<=255:raise ValueError("threshold must be 0..255")
    if region is not None and (not isinstance(region,list) or len(region)!=4 or any(type(v)!=int for v in region) or region[2]<=region[0] or region[3]<=region[1]):
        raise ValueError("Invalid physical region")

def mask_difference(a,b,threshold):
    if a.size!=b.size:raise ValueError("Frame size changed")
    r,g,b=ImageChops.difference(a,b).split()
    return ImageChops.lighter(ImageChops.lighter(r,g),b).point([0 if i<=threshold else 255 for i in range(256)])

class Accumulator:
    def __init__(self,first,threshold,origin):
        from PIL import Image
        self.first=first;self.previous=first;self.threshold=threshold;self.origin=origin
        self.union=Image.new("L",first.size,0)
        self.repeated=Image.new("L",first.size,0)
        self.rows=[]
        self.baseline_excursions=0
    def physical(self,box):
        if not box:return None
        x,y=self.origin
        return [box[0]+x,box[1]+y,box[2]+x,box[3]+y]
    def add(self,frame,elapsed_ms):
        mask=mask_difference(self.previous,frame,self.threshold)
        n=mask.histogram()[255]
        baseline_changed=mask_difference(self.first,frame,self.threshold).getbbox() is not None
        self.baseline_excursions+=int(baseline_changed)
        self.repeated=ImageChops.lighter(self.repeated,ImageChops.darker(self.union,mask))
        self.union=ImageChops.lighter(self.union,mask)
        self.rows.append({"sample":len(self.rows)+2,"elapsed_ms":round(elapsed_ms,2),
                          "changed_pixels":n,"changed_rect_desktop":self.physical(mask.getbbox())})
        self.previous=frame
    def result(self):
        final=mask_difference(self.first,self.previous,self.threshold)
        total=self.first.width*self.first.height
        unique=self.union.histogram()[255]
        repeated=self.repeated.histogram()[255]
        return {"sample_count":len(self.rows)+1,"transitions_with_change":sum(r["changed_pixels"]>0 for r in self.rows),
                "samples_differing_from_first":self.baseline_excursions,
                "unique_changed_pixels":unique,"unique_changed_percent":round(100*unique/total,6),
                "repeated_changed_pixels":repeated,"first_last_changed_pixels":final.histogram()[255],
                "changed_rect_desktop":self.physical(self.union.getbbox()),
                "repeated_rect_desktop":self.physical(self.repeated.getbbox()),"transitions":self.rows,
                "note":"Repeated pixel changes can be animation, scrolling, or flicker; not proof of a bug. Changes between sample times can be missed."}

def sample_active(samples=12,interval_ms=150,region=None,threshold=12):
    validate(samples,interval_ms,region,threshold)
    start=time.perf_counter()
    with s.physical_dpi():
        first=s.foreground();bounds=s.virtual_bounds()
        layout=s.display_layout()
        if first["minimized"]:raise RuntimeError("Active window minimized")
        rect=s.intersect(first["rect"],bounds)
        if region is not None:
            if s.intersect(region,rect)!=region:raise ValueError("Region outside active window")
            rect=region
        width,height=rect[2]-rect[0],rect[3]-rect[1]
        if width*height>8_500_000:raise ValueError("Region exceeds pixel budget")
        def guard():
            now=s.foreground()
            if any(first[k]!=now[k] for k in ("handle","pid","rect","dpi","title","minimized")) or s.virtual_bounds()!=bounds or s.display_layout()!=layout:
                raise RuntimeError("Window or desktop changed; sampling aborted")
        def capture():
            guard()
            try:
                im=ImageGrab.grab(bbox=tuple(rect),all_screens=True).convert("RGB")
            except OSError as exc:
                raise RuntimeError("Diagnostic frame capture failed") from exc
            guard()
            if im.size!=(width,height):raise RuntimeError("Capture dimensions mismatch")
            return im
        t=time.perf_counter();initial=capture();capture_times=[(time.perf_counter()-t)*1000]
        anchor=time.perf_counter()
        if anchor-start>8:raise TimeoutError("Sampling exceeded wall-clock budget")
        times=[0.0];analyses=[];acc=Accumulator(initial,threshold,rect[:2])
        for i in range(1,samples):
            deadline=anchor+i*interval_ms/1000
            delay=deadline-time.perf_counter()
            if delay>0:time.sleep(delay)
            if time.perf_counter()-start>8:raise TimeoutError("Sampling exceeded wall-clock budget")
            t=time.perf_counter();frame=capture();captured=time.perf_counter()
            if captured-start>8:raise TimeoutError("Sampling exceeded wall-clock budget")
            capture_times.append((captured-t)*1000)
            times.append((captured-anchor)*1000)
            t=time.perf_counter();acc.add(frame,times[-1]);analyses.append((time.perf_counter()-t)*1000)
        guard();result=acc.result()
        if time.perf_counter()-start>8:raise TimeoutError("Sampling exceeded wall-clock budget")
    result["sampled_stability"] = ("unchanged_within_threshold" if result["transitions_with_change"]==0 and result["samples_differing_from_first"]==0
                                   else "changes_observed")
    result["sampling_complete"] = result["sample_count"]==samples
    gaps=[b-a for a,b in zip(times,times[1:])]
    result.update({"capture_rect":rect,"image_size":[width,height],"threshold":threshold,
                   "requested_interval_ms":interval_ms,"actual_interval_median_ms":round(statistics.median(gaps),2),
                   "actual_interval_max_ms":round(max(gaps),2),"capture_median_ms":round(statistics.median(capture_times),2),
                   "analysis_median_ms":round(statistics.median(analyses),2),
                   "total_ms":round((time.perf_counter()-start)*1000,2)})
    return result
