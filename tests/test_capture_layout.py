from contextlib import nullcontext
import pytest
from PIL import Image,ImageGrab,ImageDraw,ImageFont
from kairo_pc_full import screen_v4 as s,desktop_v3,visual_diff,visual_burst,ocr_engine

@pytest.fixture
def fixture(monkeypatch):
    window={"handle":1,"pid":2,"title":"Synthetic fixture","rect":[0,0,320,200],"dpi":96,"minimized":False}
    left={"left":0,"top":0,"right":160,"bottom":200,"primary":True}
    right={"left":160,"top":0,"right":320,"bottom":200,"primary":False}
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",lambda:window)
    monkeypatch.setattr(s,"virtual_bounds",lambda:window["rect"])
    monkeypatch.setattr(ImageGrab,"grab",lambda **kw:Image.new("RGB",(320,200),"white"))
    return left,right

@pytest.mark.parametrize("operation",["diff","burst","ocr"])
def test_same_bounds_layout_change_aborts(fixture,monkeypatch,operation):
    a,b=fixture
    calls=0
    def monitors():
        nonlocal calls
        calls+=1
        return [a,b] if calls==1 else [{**a,"primary":False},{**b,"primary":True}]
    monkeypatch.setattr(desktop_v3,"monitors",monitors)
    with pytest.raises(RuntimeError,match="changed"):
        if operation=="diff":visual_diff.compare_active_frames(50)
        elif operation=="burst":visual_burst.sample_active(3,80)
        else:ocr_engine.recognize_region([0,0,320,200],"mixed")

def test_order_is_not_layout_change(fixture,monkeypatch):
    a,b=fixture
    calls=0
    def monitors():
        nonlocal calls
        calls+=1
        return [a,b] if calls%2 else [b,a]
    monkeypatch.setattr(desktop_v3,"monitors",monitors)
    assert visual_diff.compare_active_frames(50)["changed_pixels"]==0
    assert visual_burst.sample_active(3,80)["unique_changed_pixels"]==0

@pytest.mark.skipif(not ocr_engine.TESSERACT.is_file(),reason="Optional local OCR dependency")
def test_mixed_ocr_with_synthetic_capture(fixture,monkeypatch):
    a,b=fixture
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[a,b])
    image=Image.new("RGB",(320,200),"white")
    expected="EURUSD \u0426\u0435\u043d\u0430"
    ImageDraw.Draw(image).text((20,30),expected,font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",28),fill="black")
    monkeypatch.setattr(ImageGrab,"grab",lambda **kw:image.copy())
    r=ocr_engine.recognize_region([0,0,320,200],"mixed")
    assert r["text"]==expected
    assert all(w["desktop_rect"]==w["rect"] for l in r["lines"] for w in l["words"])


@pytest.mark.parametrize("operation",["exact","adaptive"])
def test_template_rejects_layout_change(fixture,monkeypatch,tmp_path,operation):
    from kairo_pc_full import visual_template,visual_adaptive
    a,b=fixture
    monkeypatch.setattr(desktop_v3,"monitors",iter([[a,b],[{**a,"primary":False},{**b,"primary":True}]]).__next__)
    path=tmp_path/"template.png"
    Image.new("RGB",(8,8),"black").save(path)
    module=visual_template if operation=="exact" else visual_adaptive
    with pytest.raises(RuntimeError,match="changed"):
        module.find_active(str(path))

@pytest.mark.parametrize("operation",["observe","exact","adaptive"])
def test_visual_enumeration_order_stable(fixture,monkeypatch,tmp_path,operation):
    from kairo_pc_full import visual_template,visual_adaptive
    a,b=fixture
    monkeypatch.setattr(desktop_v3,"monitors",iter([[a,b],[b,a]]).__next__)
    if operation=="observe":
        r,_=s.observe("active",include_uia=False)
        assert r["consistent_window"] and r["display_layout_consistent"]
    else:
        path=tmp_path/"template.png"
        Image.new("RGB",(8,8),"black").save(path)
        module=visual_template if operation=="exact" else visual_adaptive
        result=module.find_active(str(path))
        assert result["matches"]==[] and not result["partial"]


@pytest.mark.parametrize("rows",[
    [],None,[{}],
    [{"left":100,"top":0,"right":0,"bottom":200,"primary":True}],
    [{"left":0,"top":0,"right":100,"bottom":0,"primary":True}],
    [{"left":False,"top":0,"right":100,"bottom":200,"primary":True}],
    [{"left":0,"top":0,"right":100,"bottom":200,"primary":"true"}],
])
def test_invalid_display_layout_rejected(rows):
    with pytest.raises(ValueError):
        s.normalize_layout(rows)

def test_empty_initial_monitor_layout_refused_before_capture(fixture,monkeypatch):
    monkeypatch.setattr(desktop_v3,"monitors",lambda:[])
    def unexpected(**kw):pytest.fail("Capture attempted without valid layout")
    monkeypatch.setattr(ImageGrab,"grab",unexpected)
    with pytest.raises(ValueError,match="layout unavailable"):
        s.observe("active",include_uia=False)
