import pytest
from kairo_pc_full import native_input as n

@pytest.mark.parametrize("keys,expected",[
    (["ctrl","a"],(0x11,0x41)),
    (["ctrl","shift","Z"],(0x11,0x10,0x5A)),
    (["alt","1"],(0x12,0x31)),
    (["ctrlleft","v"],(0xA2,0x56)),
    (["ctrl","f4"],None),
    (["ctrl","ctrl","a"],None),
    (["a"],None),
])
def test_layout_independent_virtual_shortcut(keys,expected):
    assert n.shortcut_vks(keys)==expected

def test_shortcut_event_order():
    assert n.shortcut_events((0x11,0x41))==[(0x11,0),(0x41,0),(0x41,2),(0x11,2)]

from unittest.mock import Mock

def fake_user32(monkeypatch, foreground=123, held=0, sends=None):
    u=Mock()
    u.GetForegroundWindow.return_value=foreground
    u.GetAsyncKeyState.return_value=held
    records=[]
    def send(count,arr,size):
        records.append([(arr[i].union.ki.wVk,arr[i].union.ki.dwFlags) for i in range(count)])
        return count if sends is None else sends.pop(0)
    u.SendInput.side_effect=send
    monkeypatch.setattr(n.ctypes,"WinDLL",lambda *a,**kw:u)
    return records

def test_native_shortcut_complete(monkeypatch):
    records=fake_user32(monkeypatch)
    n.send_shortcut((0x11,0x41),123)
    assert records==[[(0x11,0),(0x41,0),(0x41,2),(0x11,2)]]

def test_native_shortcut_wrong_window(monkeypatch):
    records=fake_user32(monkeypatch,foreground=456)
    with pytest.raises(RuntimeError,match="Foreground"):
        n.send_shortcut((0x11,0x41),123)
    assert records==[]

def test_native_shortcut_held_key(monkeypatch):
    records=fake_user32(monkeypatch,held=0x8000)
    with pytest.raises(RuntimeError,match="held"):
        n.send_shortcut((0x11,0x41),123)
    assert records==[]

def test_native_shortcut_partial_release(monkeypatch):
    records=fake_user32(monkeypatch,sends=[2,2])
    with pytest.raises(OSError,match="do not blindly retry"):
        n.send_shortcut((0x11,0x41),123)
    assert records==[[(0x11,0),(0x41,0),(0x41,2),(0x11,2)],[(0x41,2),(0x11,2)]]
