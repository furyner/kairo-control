import pytest
from PIL import Image,ImageDraw,ImageFont
from kairo_pc_full.visual_map import build_map
from kairo_pc_full.ocr_engine import recognize_image
from tests.test_visual_map import meta,element,words

def test_omitted_overlap_not_assigned():
    r=build_map(meta([element(1,[0,0,100,50]),element(2,[10,10,50,40])]),words(("OK",[20,20,30,30])),limit=1)
    assert not r["controls"][0]["ocr_words"]
    assert r["ambiguous_words"]==1 and r["words_matching_omitted_controls"]==1
    assert r["unassigned_text"][0]["ambiguous"] and r["unassigned_text"][0]["matches_omitted_control"]

def test_omitted_single_match_distinct_from_unknown():
    r=build_map(meta([element(1,[0,0,20,20]),element(2,[40,40,80,80])]),words(("A",[45,45,55,55]),("B",[120,50,135,60])),limit=1)
    assert r["unassigned_text"][0]["matches_omitted_control"]
    assert not r["unassigned_text"][0]["ambiguous"]
    assert not r["unassigned_text"][1]["matches_omitted_control"]

def test_password_after_limit():
    r=build_map(meta([element(1,[0,0,20,20]),element(2,[40,40,80,80],password=True)]),words(("secret",[45,45,55,55])),limit=1)
    assert r["ocr_words_redacted"]==1 and not r["unassigned_text"]

def test_bilingual_ocr_real():
    im=Image.new("RGB",(1000,160),"white")
    ImageDraw.Draw(im).text((25,30),"KAIRO Control 2026 / \u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 123",font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",40),fill="black")
    r=recognize_image(im,"ru+en-US")
    assert r["text"] is None and r["lines"]==[]
    a,b=r["alternatives"]
    assert a["language"]=="ru" and b["language"]=="en-US"
    assert "\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430" in a["text"]
    assert "KAIRO Control 2026" in b["text"]
    assert r["transcriptions_agree"]==(a["text"]==b["text"])
    assert all(z["image_size"]==[1000,160] and z["lines"] for z in (a,b))

def test_bilingual_blank():
    r=recognize_image(Image.new("RGB",(320,160),"white"),"ru+en-US")
    assert r["transcriptions_agree"] and all(not x["text"] for x in r["alternatives"])
    assert r["text"] is None


@pytest.mark.parametrize("changed",["bounds","monitors","minimized","none"])
def test_observation_consistency(changed,monkeypatch):
    from contextlib import nullcontext
    from PIL import ImageGrab
    from kairo_pc_full import screen_v4 as s,desktop_v3
    first={"handle":1,"pid":2,"title":"Fixture","rect":[-320,0,0,200],"dpi":144,"minimized":False}
    last={**first,"minimized":changed=="minimized"}
    bounds=[-320,0,320,200]
    displays=[{"left":-320,"top":0,"right":0,"bottom":200,"primary":False},
              {"left":0,"top":0,"right":320,"bottom":200,"primary":True}]
    monkeypatch.setattr(s,"physical_dpi",nullcontext)
    monkeypatch.setattr(s,"foreground",iter([first,last]).__next__)
    monkeypatch.setattr(s,"virtual_bounds",iter([bounds,[-640,0,320,200] if changed=="bounds" else bounds]).__next__)
    monkeypatch.setattr(desktop_v3,"monitors",iter([displays,displays[:1] if changed=="monitors" else displays]).__next__)
    monkeypatch.setattr(ImageGrab,"grab",lambda **kw:Image.new("RGB",(320,200),"white"))
    r,_=s.observe("active",include_uia=False)
    assert r["consistent_window"]==(changed=="none")
    assert r["display_layout_consistent"]==(changed not in ("bounds","monitors"))
    assert s.pixel_to_desktop(r,0,0)==[-320,0]
