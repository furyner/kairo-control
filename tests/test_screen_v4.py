import io
import pytest
from PIL import Image
from kairo_pc_full import screen_v4 as s

def test_mapping_negative_origin():
    m={"capture_rect":[-1920,-100,0,980],"image_size":[960,540]}
    assert s.pixel_to_desktop(m,0,0)==[-1919,-99]
    assert s.pixel_to_desktop(m,959,539)==[-1,979]
    assert s.desktop_to_pixel(m,-960,440)==[480,270]

def test_mapping_native():
    m={"capture_rect":[100,200,500,600],"image_size":[400,400]}
    assert s.pixel_to_desktop(m,0,0)==[100,200]
    assert s.pixel_to_desktop(m,399,399)==[499,599]
    with pytest.raises(ValueError):s.pixel_to_desktop(m,400,399)

def test_intersection():
    assert s.intersect([-8,-8,1928,1088],[0,0,1920,1080])==[0,0,1920,1080]
    with pytest.raises(ValueError):s.intersect([0,0,10,10],[10,10,20,20])

@pytest.mark.parametrize("kwargs",[{"scope":"bad"},{"quality":"bad"},{"max_width":0},{"element_limit":301},{"scope":"region","region":[1,2]}])
def test_invalid(kwargs):
    with pytest.raises(ValueError):s.observe(**kwargs)

def test_live_region():
    with s.physical_dpi():x,y,r,b=s.virtual_bounds()
    m,data=s.observe("region",[x,y,x+320,y+200],quality="hd",include_uia=False)
    assert m["image_size"]==[320,200]
    assert m["capture_rect"]==[x,y,x+320,y+200]
    assert Image.open(io.BytesIO(data)).size==(320,200)
    assert m["uia"]["reason"]=="not_requested"
    assert m["image_bytes"]==len(data)

def test_live_desktop():
    m,data=s.observe("desktop",max_width=640,include_uia=False)
    assert max(m["image_size"])<=640
    assert m["monitors"] and m["foreground"]["pid"]>0
    assert Image.open(io.BytesIO(data)).size==tuple(m["image_size"])
    assert m["format"]=="jpeg"

def test_ui_limit():
    m,_=s.observe(element_limit=1)
    assert len(m["uia"]["elements"])<=1
    assert m["uia"]["partial"] or len(m["uia"]["elements"])==1


@pytest.mark.parametrize("rect,expected",[
    ([1,1,2,2],[0,0,1,1]),
    ([5,5,9,9],[1,1,3,3]),
    ([-1,-1,1,1],[-1,-1,1,1]),
    ([8,8,8,10],[0,0,0,0]),
])
def test_conservative_small_control_mapping(rect,expected,monkeypatch):
    from contextlib import nullcontext
    from PIL import ImageGrab
    from kairo_pc_full import desktop_v3
    fg={"handle":1,"pid":2,"title":"fixture","rect":[0,0,1280,800],"dpi":96,"minimized":False}
    monitor={"left":0,"top":0,"right":1280,"bottom":800,"primary":True}
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",lambda:fg)
    monkeypatch.setattr(s,"virtual_bounds",lambda:fg["rect"])
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[monitor])
    monkeypatch.setattr(ImageGrab,"grab",lambda **kw:Image.new("RGB",(1280,800),"white"))
    monkeypatch.setattr(s,"_tree",lambda *args:{"elements":[{"rect":rect}],"partial":False,"errors":0})
    m,_=s.observe(max_width=320)
    assert m["uia"]["elements"][0]["image_rect"]==expected


@pytest.mark.parametrize("case,expected",[
    ("scaled","resized_preview"),
    ("failed","frame_grab_failed"),
    ("wrong_size","frame_size_changed"),
])
def test_frame_diagnostic_fallback_provenance(case,expected,monkeypatch):
    from contextlib import nullcontext
    from PIL import ImageGrab
    from kairo_pc_full import desktop_v3, action_v4
    fg={"handle":1,"pid":2,"title":"fixture","rect":[0,0,640,480],"dpi":96,"minimized":False}
    monitor={"left":0,"top":0,"right":640,"bottom":480,"primary":True}
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",lambda:fg)
    monkeypatch.setattr(s,"virtual_bounds",lambda:fg["rect"])
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[monitor])
    first=Image.new("RGB",(640,480))
    second=OSError("fixture") if case=="failed" else Image.new("RGB",(320,240) if case=="wrong_size" else first.size)
    seq=iter([first,second])
    def grab(**kwargs):
        item=next(seq)
        if isinstance(item,Exception):raise item
        return item.copy()
    monkeypatch.setattr(ImageGrab,"grab",grab)
    action_v4.CACHE.clear()
    try:
        m,data=s.observe(quality="fast" if case=="scaled" else "hd",max_width=320,include_uia=False)
        assert m["frame_error"]==expected
        assert m["frame_settled"] is False
        assert m["frame_after_uia"] is False
        assert m["frame_captured_utc"]==m["captured_utc"]
        assert m["frame_uia_atomicity_verified"] is False
        assert m["preview_resized"]==(case=="scaled")
        assert Image.open(io.BytesIO(data)).size==tuple(m["image_size"])
    finally:
        action_v4.CACHE.clear()


@pytest.mark.parametrize("case,expected",[
    ("same","sampled_match"),("changed","pixels_changed"),
    ("partial","uia_incomplete"),("geometry","geometry_changed"),
    ("geometry_unknown","geometry_unknown"),("failed","post_capture_failed"),
    ("wrong_size","capture_size_mismatch"),("no_uia","not_requested"),
    ("scaled","sampled_match"),
])
def test_uia_observation_evidence(case,expected,monkeypatch):
    from contextlib import nullcontext
    from PIL import ImageGrab
    from kairo_pc_full import desktop_v3,action_v4
    fg={"handle":1,"pid":2,"title":"fixture","rect":[0,0,640,480],"dpi":96,"minimized":False}
    monitor={"left":0,"top":0,"right":640,"bottom":480,"primary":True}
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    count=[0]
    def foreground():
        count[0]+=1
        if count[0]>=3 and case=="geometry_unknown":raise RuntimeError("fixture")
        return dict(fg,title="changed") if count[0]>=3 and case=="geometry" else fg.copy()
    monkeypatch.setattr(s,"foreground",foreground)
    monkeypatch.setattr(s,"virtual_bounds",lambda:fg["rect"])
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[monitor])
    monkeypatch.setattr(s,"_tree",lambda *args:{"elements":[],"partial":case=="partial","errors":0})
    first=Image.new("RGB",(640,480),"black")
    second=OSError("fixture") if case=="failed" else Image.new("RGB",(320,240) if case=="wrong_size" else first.size,"white" if case=="changed" else "black")
    grabs=[0]
    def grab(**kwargs):
        grabs[0]+=1
        item=first if grabs[0]==1 else second
        if isinstance(item,Exception):raise item
        return item.copy()
    monkeypatch.setattr(ImageGrab,"grab",grab)
    # This is a read-only observation test: isolate the existing action cache.
    monkeypatch.setattr(action_v4,"remember",lambda *args,**kwargs:None)
    m,data=s.observe(quality="fast" if case=="scaled" else "hd",max_width=320,include_uia=case!="no_uia")
    e=m["frame_uia_evidence"]
    assert e["status"]==expected
    assert e["atomicity_verified"] is False and m["frame_uia_atomicity_verified"] is False
    assert e["pixel_match"] is (None if case in ("no_uia","failed","wrong_size") else case!="changed")
    assert e["uia_complete"] is (case not in ("partial","no_uia"))
    assert Image.open(io.BytesIO(data)).size==tuple(m["image_size"])
    assert "digest" not in e


@pytest.mark.parametrize("case",["changed","unknown","unknown_pixels_changed"])
def test_late_geometry_never_advertises_usable_frame(case,monkeypatch):
    from contextlib import nullcontext
    from PIL import ImageGrab
    from kairo_pc_full import desktop_v3,action_v4
    fg={"handle":1,"pid":2,"title":"fixture","rect":[0,0,640,480],"dpi":96,"minimized":False}
    monitor={"left":0,"top":0,"right":640,"bottom":480,"primary":True}
    count=[0]
    def foreground():
        count[0]+=1
        if count[0]>=3:
            if case.startswith("unknown"):raise RuntimeError("fixture")
            return dict(fg,title="changed")
        return fg.copy()
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",foreground)
    monkeypatch.setattr(s,"virtual_bounds",lambda:fg["rect"])
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[monitor])
    monkeypatch.setattr(s,"_tree",lambda *args:{"elements":[],"partial":False,"errors":0})
    before=Image.new("RGB",(640,480),"black")
    after=Image.new("RGB",before.size,"white" if case=="unknown_pixels_changed" else "black")
    frames=iter([before,after])
    monkeypatch.setattr(ImageGrab,"grab",lambda **kwargs:next(frames).copy())
    action_v4.CACHE.clear()
    try:
        m,_=s.observe(quality="hd")
        expected="geometry_changed" if case=="changed" else "geometry_unknown"
        assert m["frame_uia_evidence"]["status"]==expected
        assert m["frame_error"]==expected
        assert m["consistent_window"] is False
        assert m["frame_action_usable"] is False
        assert m["frame_settled"] is False
        assert m["snapshot_id"] not in action_v4.CACHE
    finally:
        action_v4.CACHE.clear()
