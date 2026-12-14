import pytest
from PIL import Image
from kairo_pc_full.visual_template import match_exact

@pytest.mark.parametrize("mode", ["RGB","RGBA","L","P"])
def test_mode_exact_and_no_mutation(mode):
    t=Image.new("RGB",(6,7),(9,20,30))
    t.putpixel((2,3),(230,180,75))
    a=Image.new("RGB",(24,30),"black")
    a.paste(t,(2,5));a.paste(t,(18,23))
    a=a.quantize(colors=16,dither=Image.Dither.NONE) if mode=="P" else a.convert(mode)
    t=a.crop((2,5,8,12))
    orig=(a.tobytes(),t.tobytes())
    r=match_exact(a,t)
    assert r["matches"]==[[2,5,8,12],[18,23,24,30]]
    assert (a.tobytes(),t.tobytes())==orig

def test_same_anchor_different_other_row():
    t=Image.new("RGB",(8,8),"black")
    for x in range(8):t.putpixel((x,3),(x*20,x*10,x))
    a=Image.new("RGB",(30,30),"white")
    decoy=t.copy();decoy.putpixel((0,7),(0,5,0))
    a.paste(decoy,(0,0));a.paste(t,(22,22))
    r=match_exact(a,t)
    assert r["matches"]==[[22,22,30,30]] and r["candidates_checked"]==2
