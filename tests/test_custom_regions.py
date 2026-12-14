from kairo_pc_full.visual_map import build_map

def meta(rows):
    return {"image_size":[200,100],"capture_rect":[0,0,200,100],
            "uia":{"elements":rows,"partial":False}}
def element(i,r,**kw):
    return {"id":i,"image_rect":r,"type":"Custom","password":False,
            "visible":True,"enabled":True,"name":"Fixture",**kw}

def test_custom_region_not_semantic_control():
    r=build_map(meta([element(1,[10,10,50,40])]))
    assert r["control_count"]==0 and r["custom_region_count"]==1
    assert r["custom_regions"][0]["semantic_role"]=="unknown"
    assert r["custom_regions"][0]["verified_actionable"] is False

def test_custom_bounds_and_budget():
    r=build_map(meta([element(1,[-5,-5,20,20]),element(2,[30,30,50,50]),
                      element(3,[300,300,400,400])]),limit=1)
    assert r["custom_region_count"]==1 and r["custom_regions_omitted"]==1
    assert r["custom_regions"][0]["image_rect"]==[0,0,20,20]

def test_custom_password_and_hidden_excluded():
    a=element(1,[10,10,50,40]);a["password"]=True
    b=element(2,[10,10,50,40]);b["visible"]=False
    r=build_map(meta([a,b]))
    assert r["custom_region_count"]==0

def test_custom_outside_physical_capture_excluded():
    r=build_map(meta([element(1,[10,10,50,40],rect=[500,500,600,600])]))
    assert r["custom_region_count"]==0
