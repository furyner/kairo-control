import pytest
from kairo_pc_full.browser_intelligence import validate,browser_inventory

@pytest.mark.parametrize("args",[
 ("file:///C:/test.html","msedge",20),("javascript:alert(1)","msedge",20),
 ("https://user:pass@example.com","msedge",20),("https://example.com","opera",20),
 ("https://example.com","msedge",0),("https://example.com","msedge",101)])
def test_invalid(args):
    with pytest.raises(ValueError):validate(*args)

def test_valid():
    validate("http://127.0.0.1:3000","msedge",60)

def test_inventory():
    r=browser_inventory()
    assert isinstance(r["browsers"],list)
    for b in r["browsers"]:
        assert b["process_count"]>=1
        for w in b["windows"]:
            assert set(w)=={"handle","pid","rect","minimized"}
            assert len(w["rect"])==4
