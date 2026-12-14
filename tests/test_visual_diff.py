import pytest
from PIL import Image,ImageDraw
from kairo_pc_full.visual_diff import compare_images,compare_active_frames

def test_identical():
    a=Image.new("RGB",(320,200),"black")
    r=compare_images(a,a)
    assert r["changed_pixels"]==0 and r["changed_rect"] is None and r["tiles"]==[]

def test_exact_rectangle():
    a=Image.new("RGB",(320,200),"black");b=a.copy()
    ImageDraw.Draw(b).rectangle((70,40,89,59),fill=(0,0,255))
    r=compare_images(a,b,threshold=12)
    assert r["changed_pixels"]==400 and r["changed_rect"]==[70,40,90,60]
    assert sum(t["changed_pixels"] for t in r["tiles"])==400

def test_noise_threshold():
    a=Image.new("RGB",(32,32),(10,10,10));b=Image.new("RGB",(32,32),(20,10,10))
    assert compare_images(a,b,10)["changed_pixels"]==0
    assert compare_images(a,b,9)["changed_pixels"]==1024

def test_tile_truncation():
    a=Image.new("RGB",(640,480),"black");b=Image.new("RGB",a.size,"white")
    r=compare_images(a,b,tile=16)
    assert r["total_changed_tiles"]==1200 and len(r["tiles"])==64
    assert r["tiles_truncated"] and r["changed_pixels"]==640*480

@pytest.mark.parametrize("kwargs",[{"threshold":-1},{"threshold":256},{"tile":8},{"tile":257}])
def test_invalid(kwargs):
    a=Image.new("RGB",(32,32))
    with pytest.raises(ValueError):compare_images(a,a,**kwargs)

def test_different_sizes():
    with pytest.raises(ValueError):compare_images(Image.new("RGB",(32,32)),Image.new("RGB",(31,32)))

@pytest.mark.parametrize("kwargs",[{"interval_ms":1},{"interval_ms":2001},{"region":[1,2]},{"threshold":-1}])
def test_capture_invalid(kwargs):
    with pytest.raises(ValueError):compare_active_frames(**kwargs)


def _encoded(image,fmt="PNG",**kwargs):
    import io
    out=io.BytesIO()
    image.save(out,format=fmt,**kwargs)
    return out.getvalue()

def test_payload_same_pixels_different_encoding():
    from kairo_pc_full.visual_diff import compare_image_payloads
    a=Image.new("RGB",(32,32),(17,49,117))
    r=compare_image_payloads(_encoded(a,compress_level=0),_encoded(a,compress_level=9))
    assert r["comparable"] and r["exact_rgb_match"] and not r["encoded_bytes_match"]

def test_payload_threshold_is_not_exact_equality():
    from kairo_pc_full.visual_diff import compare_image_payloads
    a=Image.new("RGB",(32,32),(10,10,10))
    b=Image.new("RGB",a.size,(11,10,10))
    r=compare_image_payloads(_encoded(a),_encoded(b),threshold=1)
    assert r["within_threshold"] and not r["exact_rgb_match"]

def test_payload_different_dimensions():
    from kairo_pc_full.visual_diff import compare_image_payloads
    r=compare_image_payloads(_encoded(Image.new("RGB",(32,32))),_encoded(Image.new("RGB",(33,32))))
    assert not r["comparable"] and r["reason"]=="different_dimensions"

@pytest.mark.parametrize("bad",[b"",b"not an image",b"x"*(8*1024*1024+1)])
def test_payload_bad_input(bad):
    from kairo_pc_full.visual_diff import compare_image_payloads
    with pytest.raises(ValueError):
        compare_image_payloads(bad,_encoded(Image.new("RGB",(32,32))))

def test_payload_jpeg_reports_decoded_match_only():
    from kairo_pc_full.visual_diff import compare_image_payloads
    a=Image.new("RGB",(32,32))
    for y in range(32):
        for x in range(32):a.putpixel((x,y),((x*37+y*13)%256,(x*11)%256,(y*53)%256))
    r=compare_image_payloads(_encoded(a),_encoded(a,"JPEG",quality=70))
    assert r["comparable"] and r["after_format"]=="JPEG" and not r["exact_rgb_match"]


def test_payload_invalid_threshold_even_for_different_dimensions():
    from kairo_pc_full.visual_diff import compare_image_payloads
    with pytest.raises(ValueError,match="threshold"):
        compare_image_payloads(_encoded(Image.new("RGB",(32,32))),_encoded(Image.new("RGB",(33,32))),-1)

def test_payload_rejects_animation():
    from kairo_pc_full.visual_diff import compare_image_payloads
    a=Image.new("RGB",(16,16),"black")
    b=Image.new("RGB",a.size,"white")
    animated=_encoded(a,save_all=True,append_images=[b],duration=100,loop=0)
    with pytest.raises(ValueError,match="still image"):
        compare_image_payloads(animated,_encoded(a))
