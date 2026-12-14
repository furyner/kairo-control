from contextlib import nullcontext
import pytest
from PIL import Image, ImageGrab
from kairo_pc_full import screen_v4 as s, visual_diff, ocr_engine
from kairo_pc_full.visual_map import build_map
from tests.test_visual_map import meta,element,words

def test_partial_tree_does_not_claim_unique_association():
    m=meta([element(1,[10,10,50,50])])
    m["uia"]["partial"]=True
    r=build_map(m,words(("Apply",[20,20,40,30])))
    assert not r["controls"][0]["ocr_words"]
    assert r["unassigned_text"][0]["association_uncertain"]
    assert r["unassigned_text"][0]["uia_match_count"]==1

def test_partial_tree_keeps_known_password_redaction():
    m=meta([element(1,[10,10,50,50],password=True)])
    m["uia"]["partial"]=True
    r=build_map(m,words(("fixture",[20,20,40,30])))
    assert r["ocr_words_redacted"]==1 and not r["unassigned_text"]

def test_invalid_ocr_zero_area_rejected(monkeypatch):
    import json
    from types import SimpleNamespace
    payload={"image_size":[100,100],"lines":[{"words":[{"text":"test","rect":[10,10,10,20]}]}]}
    monkeypatch.setattr(ocr_engine.subprocess,"run",lambda *a,**k:SimpleNamespace(returncode=0,stdout=json.dumps(payload).encode()))
    with pytest.raises(RuntimeError,match="OCR box"):
        ocr_engine.recognize_image(Image.new("RGB",(100,100)),"en-US")

@pytest.mark.parametrize("stage",["before_second","after_second"])
def test_diff_focus_change_rejected(monkeypatch,stage):
    a={"handle":1,"pid":2,"title":"Fixture A","rect":[0,0,320,200],"dpi":96,"minimized":False}
    b={**a,"handle":3,"title":"Fixture B"}
    states=[a,a,b] if stage=="before_second" else [a,a,a,b]
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",iter(states).__next__)
    monkeypatch.setattr(s,"virtual_bounds",lambda:[0,0,320,200])
    monkeypatch.setattr(s,"display_layout",lambda:((0,0,320,200,True),))
    monkeypatch.setattr(ImageGrab,"grab",lambda **kw:Image.new("RGB",(320,200)))
    monkeypatch.setattr(visual_diff.time,"sleep",lambda _:None)
    with pytest.raises(RuntimeError,match="changed"):visual_diff.compare_active_frames(50)

def test_invalid_physical_control_geometry_does_not_influence_association():
    a=element(1,[10,10,50,50])
    b=element(2,[10,10,50,50]);b["rect"]=[0,0,0,0]
    r=build_map(meta([a,b]),words(("Apply",[20,20,40,30])))
    assert r["control_count"]==1 and r["controls"][0]["ocr_words"][0]["text"]=="Apply"

def test_hidden_foreground_rejected(monkeypatch):
    import win32gui,win32process
    monkeypatch.setattr(win32gui,"GetForegroundWindow",lambda:123)
    monkeypatch.setattr(win32gui,"IsWindowVisible",lambda _:False)
    monkeypatch.setattr(win32process,"GetWindowThreadProcessId",lambda _:(1,2))
    monkeypatch.setattr(win32gui,"GetWindowText",lambda _:"Fixture")
    monkeypatch.setattr(win32gui,"GetWindowRect",lambda _:(0,0,320,200))
    monkeypatch.setattr(win32gui,"IsIconic",lambda _:False)
    with pytest.raises(RuntimeError,match="hidden"):s.foreground()
