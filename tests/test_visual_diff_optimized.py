import random
import pytest
from PIL import Image, ImageDraw
from kairo_pc_full.visual_diff import compare_images

@pytest.mark.parametrize("mode",["RGB","RGBA","L"])
@pytest.mark.parametrize("threshold",[0,12,127,255])
def test_sparse_unaligned_tiles_exact_oracle(mode,threshold):
    a=Image.new(mode,(73,51));b=a.copy()
    rng=random.Random(2026)
    for i in range(35):
        x,y=rng.randrange(73),rng.randrange(51)
        color=tuple(rng.randrange(256) for _ in range(4 if mode=="RGBA" else 3)) if mode!="L" else rng.randrange(256)
        ImageDraw.Draw(b).rectangle((x,y,min(72,x+4),min(50,y+3)),fill=color)
    r=compare_images(a,b,threshold,tile=17)
    aa,bb=a.convert("RGB"),b.convert("RGB")
    points=[];exact=True
    counts={}
    for y in range(a.height):
        for x in range(a.width):
            d=max(abs(v-w) for v,w in zip(aa.getpixel((x,y)),bb.getpixel((x,y))))
            if d:exact=False
            if d>threshold:
                points.append((x,y))
                key=(x//17*17,y//17*17)
                counts[key]=counts.get(key,0)+1
    expected=[{"rect":[x,y,min(x+17,a.width),min(y+17,a.height)],"changed_pixels":n}
              for (x,y),n in sorted(counts.items(),key=lambda item:(item[0][1],item[0][0]))]
    assert r["changed_pixels"]==len(points)
    assert r["exact_rgb_match"] is exact
    assert r["within_threshold"] is (not points)
    assert r["tiles"]==expected[:64]
    assert r["total_changed_tiles"]==len(expected)
    assert r["tiles_truncated"] is (len(expected)>64)
    bounds=[min(x for x,y in points),min(y for x,y in points),max(x for x,y in points)+1,max(y for x,y in points)+1] if points else None
    assert r["changed_rect"]==bounds

def test_alpha_only_change_not_rgb_change():
    a=Image.new("RGBA",(73,51),(17,20,30,0));b=Image.new("RGBA",a.size,(17,20,30,255))
    r=compare_images(a,b)
    assert r["exact_rgb_match"] and r["within_threshold"]

def test_sparse_offset_and_subthreshold_outer_bounds():
    a=Image.new("RGB",(193,117));b=a.copy()
    b.putpixel((1,1),(1,0,0))
    b.putpixel((191,115),(1,0,0))
    ImageDraw.Draw(b).rectangle((71,66,78,69),fill=(0,13,0))
    r=compare_images(a,b,12,tile=16)
    assert r["changed_rect"]==[71,66,79,70]
    assert r["changed_pixels"]==32
    assert r["tiles"]==[{"rect":[64,64,80,80],"changed_pixels":32}]
