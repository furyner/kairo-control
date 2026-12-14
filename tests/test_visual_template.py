import pytest
from PIL import Image,ImageDraw
from kairo_pc_full.visual_template import match_exact,load_template

def fixture():
    a=Image.new("RGB",(24,16),(35,47,60));d=ImageDraw.Draw(a)
    d.line((2,12,10,3,20,11),fill=(82,230,150),width=2)
    d.rectangle((7,5,9,8),fill=(225,200,150))
    return a

def test_two_matches():
    t=fixture();a=Image.new("RGB",(200,120),"black")
    a.paste(t,(5,7));a.paste(t,(130,85))
    r=match_exact(a,t)
    assert r["matches"]==[[5,7,29,23],[130,85,154,101]]
    assert not r["partial"]

def test_decoy_and_absence():
    t=fixture();a=Image.new("RGB",(200,120),"black")
    b=t.copy();b.putpixel((0,0),(255,255,255));a.paste(b,(10,10))
    assert match_exact(a,t)["matches"]==[]

def test_edge():
    t=fixture();a=Image.new("RGB",(100,100),"black")
    a.paste(t,(76,84))
    assert match_exact(a,t)["matches"]==[[76,84,100,100]]

def test_limit():
    t=fixture();a=Image.new("RGB",(200,120),"black")
    a.paste(t,(5,7));a.paste(t,(130,85))
    r=match_exact(a,t,limit=1)
    assert len(r["matches"])==1 and r["partial"] and r["reason"]=="match_limit"

def test_candidate_budget():
    a=Image.new("RGB",(100,100),"black");t=Image.new("RGB",(4,4),"black")
    r=match_exact(a,t,limit=100,candidate_limit=3)
    assert len(r["matches"])==3 and r["reason"]=="candidate_budget"

@pytest.mark.parametrize("kwargs",[{"limit":0},{"budget_ms":0},{"candidate_limit":0}])
def test_invalid(kwargs):
    with pytest.raises(ValueError):match_exact(Image.new("RGB",(100,100)),fixture(),**kwargs)

def test_template_too_large():
    assert match_exact(Image.new("RGB",(10,10)),fixture())["matches"]==[]

def test_transparency(tmp_path):
    p=tmp_path/"transparent.png";Image.new("RGBA",(24,16)).save(p)
    with pytest.raises(ValueError):load_template(p)

def test_load(tmp_path):
    p=tmp_path/"icon.png";fixture().save(p)
    assert load_template(p).tobytes()==fixture().tobytes()
