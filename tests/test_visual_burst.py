import pytest
from PIL import Image,ImageDraw
from kairo_pc_full.visual_burst import Accumulator,validate

def images():
    a=Image.new("RGB",(320,200),"black")
    b=a.copy()
    ImageDraw.Draw(b).rectangle((30,40,129,89),fill="white")
    return a,b

def test_transient():
    a,b=images()
    x=Accumulator(a,12,[100,-200])
    x.add(b,100);x.add(a,200)
    r=x.result()
    assert r["sample_count"]==3
    assert r["transitions_with_change"]==2
    assert r["unique_changed_pixels"]==5000
    assert r["repeated_changed_pixels"]==5000
    assert r["first_last_changed_pixels"]==0
    assert r["changed_rect_desktop"]==[130,-160,230,-110]

def test_static():
    a,b=images();x=Accumulator(a,12,[0,0]);x.add(a.copy(),80);x.add(a.copy(),160)
    r=x.result()
    assert r["unique_changed_pixels"]==r["repeated_changed_pixels"]==0
    assert r["changed_rect_desktop"] is None

def test_one_time():
    a,b=images();x=Accumulator(a,12,[0,0]);x.add(b,100);x.add(b.copy(),200)
    r=x.result()
    assert r["unique_changed_pixels"]==r["first_last_changed_pixels"]==5000
    assert r["repeated_changed_pixels"]==0

def test_noise():
    a=Image.new("RGB",(32,32),(0,0,0))
    b=Image.new("RGB",a.size,(10,0,0))
    x=Accumulator(a,10,[0,0]);x.add(b,100)
    assert x.result()["unique_changed_pixels"]==0

@pytest.mark.parametrize("args",[(2,100,None,12),(31,100,None,12),(12,20,None,12),(12,1000,None,12),(5,120,[0,0,0,0],12),(5,120,[1,2],12),(5,120,None,-1),(5,120,None,256)])
def test_invalid(args):
    with pytest.raises(ValueError):validate(*args)


# Diagnostic sampling only; no desktop input or action snapshot integration.
@pytest.fixture
def fake_capture_environment(monkeypatch):
    from contextlib import nullcontext
    from kairo_pc_full import visual_burst as v
    frame=Image.new("RGB",(32,32),"black")
    fg={"handle":1,"pid":2,"rect":[0,0,32,32],"dpi":96,"title":"Fixture","minimized":False}
    monkeypatch.setattr(v.s,"physical_dpi",nullcontext)
    monkeypatch.setattr(v.s,"foreground",lambda:fg.copy())
    monkeypatch.setattr(v.s,"virtual_bounds",lambda:[0,0,32,32])
    monkeypatch.setattr(v.s,"display_layout",lambda:[])
    monkeypatch.setattr(v.time,"sleep",lambda _:None)
    return v,frame

def test_diagnostic_capture_failure(fake_capture_environment,monkeypatch):
    v,frame=fake_capture_environment
    def fail(**kwargs):raise OSError("fixture")
    monkeypatch.setattr(v.ImageGrab,"grab",fail)
    with pytest.raises(RuntimeError,match="Diagnostic frame capture failed"):
        v.sample_active(3,80)

def test_diagnostic_capture_final_timeout(fake_capture_environment,monkeypatch):
    v,frame=fake_capture_environment
    clock=[0.0];calls=[0]
    monkeypatch.setattr(v.time,"perf_counter",lambda:clock[0])
    def grab(**kwargs):
        calls[0]+=1
        if calls[0]==3:clock[0]=9.0
        return frame.copy()
    monkeypatch.setattr(v.ImageGrab,"grab",grab)
    with pytest.raises(TimeoutError,match="wall-clock"):
        v.sample_active(3,80)
    assert calls[0]==3

@pytest.mark.parametrize("changed",[False,True])
def test_diagnostic_sampled_stability(fake_capture_environment,monkeypatch,changed):
    v,frame=fake_capture_environment
    other=Image.new("RGB",frame.size,"white") if changed else frame.copy()
    frames=iter([frame,other,other])
    monkeypatch.setattr(v.ImageGrab,"grab",lambda **kwargs:next(frames).copy())
    result=v.sample_active(3,80,threshold=0)
    assert result["sampling_complete"] is True
    assert result["sampled_stability"]==("changes_observed" if changed else "unchanged_within_threshold")


def test_diagnostic_slow_drift(fake_capture_environment,monkeypatch):
    v,frame=fake_capture_environment
    frames=iter([Image.new("RGB",frame.size,(n,0,0)) for n in (0,8,16)])
    monkeypatch.setattr(v.ImageGrab,"grab",lambda **kwargs:next(frames))
    r=v.sample_active(3,80,threshold=12)
    assert r["transitions_with_change"]==0
    assert r["samples_differing_from_first"]==1
    assert r["sampled_stability"]=="changes_observed"

def test_diagnostic_initial_capture_timeout(fake_capture_environment,monkeypatch):
    v,frame=fake_capture_environment
    clock=[0.0]
    monkeypatch.setattr(v.time,"perf_counter",lambda:clock[0])
    def grab(**kwargs):
        clock[0]=9.0
        return frame.copy()
    monkeypatch.setattr(v.ImageGrab,"grab",grab)
    with pytest.raises(TimeoutError,match="wall-clock"):v.sample_active(3,80)
