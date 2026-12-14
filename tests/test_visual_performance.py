import pytest
from PIL import Image,ImageDraw
from kairo_pc_full.visual_diff import compare_images

def test_dense_tiles_truncation_exact():
    a=Image.new("RGB",(1920,1080),"black")
    b=Image.new("RGB",a.size,"white")
    r=compare_images(a,b)
    assert r["changed_pixels"]==2073600
    assert r["total_changed_tiles"]==510
    assert len(r["tiles"])==64 and r["tiles_truncated"]
    assert all(t["changed_pixels"]==(t["rect"][2]-t["rect"][0])*(t["rect"][3]-t["rect"][1]) for t in r["tiles"])

def test_sparse_tiles_after_limit():
    a=Image.new("RGB",(1024,1024),"black")
    b=a.copy();draw=ImageDraw.Draw(b)
    points=[(x*64,y*64) for y in range(16) for x in range(16) if (x+y)%2==0]
    for p in points:draw.point(p,fill=(13,0,0))
    r=compare_images(a,b,threshold=12)
    assert r["changed_pixels"]==128 and r["total_changed_tiles"]==128
    assert all(t["changed_pixels"]==1 for t in r["tiles"])
    assert compare_images(a,b,threshold=13)["changed_pixels"]==0

@pytest.mark.parametrize("mode",["L","RGB","RGBA"])
def test_modes_unchanged(mode):
    a=Image.new(mode,(65,65),0);b=Image.new(mode,(65,65),255 if mode=="L" else ((255,255,255) if mode=="RGB" else (255,255,255,255)))
    original=a.tobytes()
    r=compare_images(a,b)
    assert r["changed_pixels"]==4225 and r["total_changed_tiles"]==4
    assert [x["changed_pixels"] for x in r["tiles"]]==[4096,64,64,1]
    assert a.tobytes()==original


@pytest.mark.parametrize("case",["unchanged","one_pixel","sparse","full","threshold_255"])
def test_bounded_histogram_exact(case):
    a=Image.new("RGB",(193,129),(20,30,40))
    b=a.copy()
    d=ImageDraw.Draw(b)
    if case=="one_pixel":d.point((192,128),fill=(50,30,40))
    if case=="sparse":
        d.rectangle((15,16,25,30),fill=(20,43,40))
        d.point((192,128),fill=(20,30,90))
    if case in ("full","threshold_255"):b=Image.new("RGB",a.size,(255,255,255))
    threshold=255 if case=="threshold_255" else 12
    raw_a,raw_b=a.tobytes(),b.tobytes()
    coords=[(i%a.width,i//a.width) for i in range(a.width*a.height) if max(abs(raw_a[3*i+j]-raw_b[3*i+j]) for j in range(3))>threshold]
    expected=[min(x for x,y in coords),min(y for x,y in coords),max(x for x,y in coords)+1,max(y for x,y in coords)+1] if coords else None
    r=compare_images(a,b,threshold=threshold,tile=16)
    assert r["changed_pixels"]==len(coords) and r["changed_rect"]==expected
    tiles={(x//16,y//16) for x,y in coords}
    assert r["total_changed_tiles"]==len(tiles)
    for t in r["tiles"]:
        l,u,rgt,bottom=t["rect"]
        assert t["changed_pixels"]==sum(l<=x<rgt and u<=y<bottom for x,y in coords)
