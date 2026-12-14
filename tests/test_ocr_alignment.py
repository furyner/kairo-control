from PIL import Image,ImageDraw,ImageFont
from kairo_pc_full.ocr_engine import align_readings,recognize_image

def reading(*words):
    return {"lines":[{"words":[{"text":t,"rect":r} for t,r in words]}] if words else []}

def test_agreement_conflict_missing():
    a=reading(("KAIRO",[0,0,40,20]),("Control",[50,0,100,20]),("RU",[110,0,140,20]))
    b=reading(("kAlRO",[0,0,40,20]),("Control",[50,0,100,20]))
    r=align_readings(a,b)
    assert r["counts"]=={"agreement":1,"single_reading":1,"conflict":1}
    assert r["review_text"]=="[KAIRO | kAlRO] Control [RU]"
    assert r["groups"][0]["agreed_text"] is None

def test_split_merge_is_ambiguous():
    a=reading(("Open trades",[0,0,100,20]))
    b=reading(("Open",[0,0,40,20]),("trades",[50,0,100,20]))
    r=align_readings(a,b)
    assert len(r["groups"])==1 and r["groups"][0]["status"]=="conflict"
    assert r["groups"][0]["word_counts"]==[1,2]

def test_no_overlap():
    a=reading(("A",[0,0,10,10]));b=reading(("B",[0,20,10,30]))
    assert align_readings(a,b)["counts"]["single_reading"]==2

def test_empty():
    r=align_readings(reading(),reading())
    assert r["review_text"]=="" and not r["groups"] and not r["partial"]

def test_limit():
    a=reading(*[("A",[0,0,10,10])]*1001)
    assert align_readings(a,reading())["partial"]

def test_multiline_not_linearized():
    a={"lines":[reading(("A",[0,0,10,10]))["lines"][0],reading(("B",[0,20,10,30]))["lines"][0]]}
    assert align_readings(a,a)["review_text"] is None

def test_real_mixed_alignment():
    im=Image.new("RGB",(1100,130),"white")
    ImageDraw.Draw(im).text((25,30),"KAIRO Control 2026 / \u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430 123",font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",40),fill="black")
    r=recognize_image(im,"ru+en-US")
    assert r["text"] is None and not r["alignment"]["partial"]
    assert r["alignment"]["counts"]["agreement"]>=3
    assert any(g["ru"]=="\u041f\u0440\u043e\u0432\u0435\u0440\u043a\u0430" for g in r["alignment"]["groups"])
    assert any(g["en-US"]=="KAIRO" for g in r["alignment"]["groups"])
