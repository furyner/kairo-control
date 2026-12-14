from types import SimpleNamespace
from unittest.mock import Mock
import sys
import pytest
from kairo_pc_full import desktop_v3 as d

class Element:
    def __init__(self, identifier, name="Apply", enabled=True):
        self.element_info=SimpleNamespace(automation_id=identifier,name=name,control_type="Button",class_name="Fixture")
        self.enabled=enabled
        self.calls=0
    def rectangle(self):return SimpleNamespace(left=10,top=20,right=30,bottom=40)
    def is_enabled(self):return self.enabled
    def is_visible(self):return True
    def invoke(self):self.calls+=1

def setup_window(monkeypatch, rows):
    class Window:
        def descendants(self, **kwargs):
            assert set(kwargs)<= {"title","control_type"}
            return [w for w in rows if ("title" not in kwargs or kwargs["title"]==w.element_info.name)
                    and ("control_type" not in kwargs or kwargs["control_type"]==w.element_info.control_type)]
    monkeypatch.setattr(d,"_window",lambda h:Window())

def test_find_id_before_limit(monkeypatch):
    setup_window(monkeypatch,[Element("other"),Element("target")])
    assert d.find(123,automation_id="target",limit=1)[0]["automation_id"]=="target"

def test_find_combined_criteria(monkeypatch):
    setup_window(monkeypatch,[Element("target","Other"),Element("target","Apply")])
    assert len(d.find(123,name="Apply",automation_id="target",control_type="Button"))==1

def test_invoke_exact_id(monkeypatch):
    a,b=Element("other"),Element("target")
    setup_window(monkeypatch,[a,b])
    assert d.invoke(123,automation_id="target")["invoked"]
    assert (a.calls,b.calls)==(0,1)

@pytest.mark.parametrize("kind",["missing","duplicate","disabled"])
def test_invoke_id_fail_closed(monkeypatch,kind):
    rows={"missing":[Element("other")],"duplicate":[Element("target"),Element("target")],
          "disabled":[Element("target",enabled=False)]}[kind]
    setup_window(monkeypatch,rows)
    with pytest.raises(ValueError):d.invoke(123,automation_id="target")
    assert all(w.calls==0 for w in rows)

@pytest.mark.parametrize("failure",[False,True])
def test_drag_no_extra_release_on_success(monkeypatch,failure):
    pag=Mock()
    if failure:pag.dragTo.side_effect=RuntimeError("fixture")
    monkeypatch.setitem(sys.modules,"pyautogui",pag)
    monkeypatch.setattr(d,"monitors",lambda:[dict(left=0,top=0,right=100,bottom=100)])
    if failure:
        with pytest.raises(RuntimeError):d.drag(10,10,20,20)
        pag.mouseUp.assert_called_once_with(button="left")
    else:
        assert d.drag(10,10,20,20)["dragged"]
        pag.mouseUp.assert_not_called()
