import pytest
from PIL import Image,ImageDraw,ImageFont
from kairo_pc_full.ocr_engine import recognize_image,recognize_region

@pytest.mark.parametrize("language,text",[("en-US","KAIRO Control 2026"),("ru","\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 \u0442\u0435\u043a\u0441\u0442\u0430 123")])
def test_real_ocr(language,text):
    im=Image.new("RGB",(900,160),"white")
    ImageDraw.Draw(im).text((30,35),text,font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",44),fill="black")
    r=recognize_image(im,language)
    assert r["text"]==text
    assert len(r["lines"][0]["words"])==3
    for w in r["lines"][0]["words"]:
        x,y,x2,y2=w["rect"]
        assert 20<=x<x2<=900 and 30<=y<y2<=160

def test_blank():
    r=recognize_image(Image.new("RGB",(320,160),"white"),"en-US")
    assert not r["text"] and not r["lines"]

def test_language():
    with pytest.raises(ValueError):recognize_image(Image.new("RGB",(50,50)),"invalid")

def test_size():
    with pytest.raises(ValueError):recognize_image(Image.new("RGB",(4097,1)),"ru")

@pytest.mark.parametrize("region",[None,[1,2],[1,2,3,"x"]])
def test_region_invalid(region):
    with pytest.raises(ValueError):recognize_region(region)
