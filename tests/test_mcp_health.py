import pytest
from kairo_pc_full import mcp_health as h

@pytest.mark.parametrize("profile,count,dep,act",[("full",67,True,True),("read",38,True,False),("observe",10,False,False),("off",0,False,False)])
def test_expected_profile(monkeypatch,profile,count,dep,act):
    monkeypatch.setenv("KAIRO_PC_PROFILE",profile)
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED","1")
    actual,names=h.expected_catalogue()
    assert actual==profile and len(names)==count
    assert ("pc_dep_graph" in names) is dep
    assert ("pc_action_sequence" in names) is act

def test_disabled_tools(monkeypatch):
    monkeypatch.setenv("KAIRO_PC_PROFILE","full")
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED","0")
    assert h.expected_catalogue()==("full",set())

@pytest.mark.parametrize("names",[["pc_status"],["pc_status","pc_processes"],["pc_status","pc_status"]])
def test_off_rejects_any_nonempty_catalogue(monkeypatch,names):
    monkeypatch.setenv("KAIRO_PC_PROFILE","off")
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED","1")
    def rpc(method,*args,**kwargs):
        if method=="initialize":return {"serverInfo":{"name":"KAIRO Control"},"protocolVersion":"2025-03-26"}
        if method=="tools/list":return {"tools":[{"name":n} for n in names]}
        return {}
    monkeypatch.setattr(h,"rpc",rpc)
    monkeypatch.setattr(h,"headers",{})
    with pytest.raises(RuntimeError,match="catalogue"):h.check()

def test_off_skips_status(monkeypatch,capsys):
    monkeypatch.setenv("KAIRO_PC_PROFILE","off")
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED","1")
    calls=[]
    def rpc(method,*args,**kwargs):
        calls.append(method)
        if method=="initialize":return {"serverInfo":{"name":"KAIRO Control"},"protocolVersion":"2025-03-26"}
        if method=="tools/list":return {"tools":[]}
        return {}
    monkeypatch.setattr(h,"rpc",rpc)
    monkeypatch.setattr(h,"headers",{})
    h.check()
    assert "tools/call" not in calls
    assert '"ok": true' in capsys.readouterr().out