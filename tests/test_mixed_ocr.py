import pytest
from PIL import Image,ImageDraw,ImageFont
from kairo_pc_full import ocr_engine as o
HEADER=b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
def row(word="test",x=10,score="91.25"):
    return f"5\t1\t1\t1\t1\t1\t{x}\t10\t20\t20\t{score}\t{word}\n".encode("utf-8")

def test_tsv():
    r=o.parse_tesseract_tsv(HEADER+row("test")+row("\u0426\u0435\u043d\u0430",40),(100,50))
    assert r["text"]=="test \u0426\u0435\u043d\u0430" and r["engine"]=="tesseract"
    assert r["lines"][0]["words"][0]=={"text":"test","rect":[10,10,30,30],"ocr_score":91.25}

@pytest.mark.parametrize("data",[HEADER+row(x=-1),HEADER+row(x=90),HEADER+row(score="nan"),HEADER+row(score="101"),b"bad\n"])
def test_invalid_tsv(data):
    with pytest.raises(RuntimeError):o.parse_tesseract_tsv(data,(100,50))

def test_blank_tsv():
    assert o.parse_tesseract_tsv(HEADER,(100,50))["text"]==""

def test_missing_engine(monkeypatch,tmp_path):
    monkeypatch.setattr(o,"TESSERACT",tmp_path/"tesseract.exe")
    with pytest.raises(RuntimeError,match="not installed"):
        o.recognize_image(Image.new("RGB",(100,50),"white"),"mixed")

@pytest.mark.skipif(not o.TESSERACT.is_file(),reason="Optional Tesseract engine not installed")
def test_real_mixed():
    im=Image.new("RGB",(1100,130),"white")
    expected="EURUSD \u0426\u0435\u043d\u0430 1.2345"
    ImageDraw.Draw(im).text((25,30),expected,font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf",40),fill="black")
    r=o.recognize_image(im,"mixed")
    assert r["text"]==expected
    assert r["word_count"]==3
    assert all(0<=w["ocr_score"]<=100 for l in r["lines"] for w in l["words"])
