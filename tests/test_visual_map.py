from PIL import Image
from kairo_pc_full.visual_map import build_map,annotate
import pytest

def element(i,r,kind="Button",password=False,visible=True,enabled=True):
    return {"id":i,"image_rect":r,"type":kind,"password":password,"visible":visible,"enabled":enabled,"name":"Test"}

def meta(rows):
    return {"image_size":[200,100],"capture_rect":[-200,50,200,250],"uia":{"elements":rows,"partial":False},
            "consistent_window":True,"frame_uia_evidence":{"status":"sampled_match","pixel_match":True,
             "window_layout_match":True,"uia_complete":True,"atomicity_verified":False}}

def words(*rows):
    return {"lines":[{"words":[{"text":t,"rect":r} for t,r in rows]}]}

def test_mapping():
    r=build_map(meta([element(1,[10,10,50,40])]),words(("OK",[20,20,30,30]),("Label",[100,50,150,60])))
    assert r["controls"][0]["desktop_rect"]==[-180,70,-100,130]
    assert r["controls"][0]["ocr_words"][0]["text"]=="OK"
    assert r["unassigned_text"][0]["text"]=="Label"

def test_nested_ambiguous():
    r=build_map(meta([element(1,[0,0,100,50]),element(2,[10,10,50,40])]),words(("OK",[20,20,30,30])))
    assert r["ambiguous_words"]==1 and r["unassigned_text"][0]["ambiguous"]

def test_password_and_hidden():
    r=build_map(meta([element(1,[10,10,50,40],"Edit",True),element(2,[60,10,90,40],visible=False)]),words(("secret",[20,20,30,30])))
    assert not r["controls"] and not r["unassigned_text"] and r["ocr_words_redacted"]==1

def test_clip_limit():
    r=build_map(meta([element(1,[-10,-10,20,20]),element(2,[30,10,50,20]),element(3,[300,0,400,20])]),limit=1)
    assert r["controls"][0]["image_rect"]==[0,0,20,20] and r["controls_omitted"]==1

def test_annotation_preserves_source():
    a=Image.new("RGB",(200,100),"white")
    b=annotate(a,build_map(meta([element(1,[10,20,50,40])]))["controls"])
    assert a.tobytes()!=b.tobytes() and a.getpixel((10,20))==(255,255,255)
    assert b.size==a.size

def test_text_is_not_control():
    r=build_map(meta([element(1,[0,0,100,40],"Text")]),words(("Test",[20,10,50,20])))
    assert r["control_count"]==0 and r["unassigned_total"]==1

def test_limit_invalid():
    with pytest.raises(ValueError):build_map(meta([]),limit=0)


@pytest.mark.parametrize("physical_rect,image_rect,expected",[
    ([-179,71,-101,129],[10,10,50,40],[-179,71,-101,129]),
    ([-201,49,-101,129],[0,0,50,40],[-200,50,-101,129]),
])
def test_map_preserves_original_physical_rectangle(physical_rect,image_rect,expected):
    e=element(1,image_rect)
    e["rect"]=physical_rect
    r=build_map(meta([e]))
    assert r["controls"][0]["desktop_rect"]==expected


def test_outside_physical_control_does_not_create_omitted_overlap():
    valid=element(1,[10,10,50,40])
    invalid=element(2,[10,10,50,40])
    invalid["rect"]=[500,500,600,600]
    result=build_map(meta([valid,invalid]),words(("OK",[20,20,30,30])),limit=1)
    assert result["controls_omitted"]==0
    assert result["ambiguous_words"]==0
    assert result["controls"][0]["ocr_words"][0]["text"]=="OK"


@pytest.mark.parametrize("status",["pixels_changed","geometry_changed","geometry_unknown",
    "uia_incomplete","post_capture_failed","not_sampled","not_requested",None])
def test_unconfirmed_frame_keeps_ocr_separate(status):
    m=meta([element(1,[10,10,50,40])])
    if status is None:del m["frame_uia_evidence"]
    else:m["frame_uia_evidence"]["status"]=status
    r=build_map(m,words(("Fixture",[20,20,30,30])))
    assert not r["controls"][0]["ocr_words"]
    assert r["unassigned_total"]==1 and r["uncertain_associations"]==1
    assert r["unassigned_text"][0]["association_uncertain"]
    assert not r["sampled_frame_match"] and not r["frame_uia_atomicity_verified"]

@pytest.mark.parametrize("field",["pixel_match","window_layout_match","uia_complete"])
def test_contradictory_frame_evidence_not_accepted(field):
    m=meta([element(1,[10,10,50,40])])
    m["frame_uia_evidence"][field]=False
    r=build_map(m,words(("Fixture",[20,20,30,30])))
    assert not r["sampled_frame_match"] and not r["controls"][0]["ocr_words"]
