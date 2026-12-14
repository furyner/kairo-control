import pytest
from PIL import Image,ImageDraw
from kairo_pc_full.visual_adaptive import match_adaptive
from kairo_pc_full.visual_template import match_exact

def icon():
    a=Image.new("RGB",(32,32),(35,47,60));d=ImageDraw.Draw(a)
    d.line((4,26,13,5,27,26),fill=(82,230,150),width=4)
    d.rectangle((12,13,18,20),fill=(225,200,150))
    return a

def changed(t):
    return t.point([min(255,v+8) for v in range(256)]*3)

def test_color():
    t=icon();a=Image.new("RGB",(200,120),"black");a.paste(changed(t),(45,30))
    assert not match_exact(a,t)["matches"]
    r=match_adaptive(a,t,tolerance=10)
    assert r["matches"][0]["image_rect"]==[45,30,77,62]
    assert r["matches"][0]["pixel_agreement"]==1

def test_scale():
    t=icon();a=Image.new("RGB",(200,120),"black");a.paste(t.resize((40,40),Image.Resampling.BILINEAR),(95,60))
    r=match_adaptive(a,t,[1,1.25])
    assert r["matches"][0]["image_rect"]==[95,60,135,100]
    assert r["matches"][0]["scale"]==1.25

def test_absence():
    assert not match_adaptive(Image.new("RGB",(150,100),"black"),icon())["matches"]

def test_duplicate():
    t=icon();a=Image.new("RGB",(160,120),"black")
    a.paste(t,(5,7));a.paste(t,(80,70))
    assert [x["image_rect"] for x in match_adaptive(a,t)["matches"]]==[[5,7,37,39],[80,70,112,102]]

def test_limit():
    t=icon();a=Image.new("RGB",(160,120),"black");a.paste(t,(5,7));a.paste(t,(80,70))
    r=match_adaptive(a,t,limit=1)
    assert r["partial"] and r["reason"]=="match_limit"

@pytest.mark.parametrize("kwargs",[{"scales":[]},{"scales":[2]},{"tolerance":41},{"limit":0},{"budget_ms":5}])
def test_invalid(kwargs):
    with pytest.raises(ValueError):match_adaptive(Image.new("RGB",(160,120)),icon(),**kwargs)
