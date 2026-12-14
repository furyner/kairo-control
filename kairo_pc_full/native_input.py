"""Windows native Unicode text entry, independent of active keyboard layout."""
import ctypes
import time
from ctypes import wintypes

class KEYBDINPUT(ctypes.Structure):
    _fields_=[("wVk",wintypes.WORD),("wScan",wintypes.WORD),("dwFlags",wintypes.DWORD),("time",wintypes.DWORD),("dwExtraInfo",ctypes.c_size_t)]
class MOUSEINPUT(ctypes.Structure):
    _fields_=[("dx",wintypes.LONG),("dy",wintypes.LONG),("mouseData",wintypes.DWORD),("dwFlags",wintypes.DWORD),("time",wintypes.DWORD),("dwExtraInfo",ctypes.c_size_t)]
class HARDWAREINPUT(ctypes.Structure):
    _fields_=[("uMsg",wintypes.DWORD),("wParamL",wintypes.WORD),("wParamH",wintypes.WORD)]
class INPUTUNION(ctypes.Union):
    _fields_=[("ki",KEYBDINPUT),("mi",MOUSEINPUT),("hi",HARDWAREINPUT)]
class INPUT(ctypes.Structure):
    _fields_=[("type",wintypes.DWORD),("union",INPUTUNION)]

def type_unicode(text, expected_hwnd=0):
    if not isinstance(text,str) or not 1<=len(text)<=4000:
        raise ValueError("Text length must be 1-4000 characters")
    if any(ord(c)<32 for c in text):
        raise ValueError("Control characters are not allowed; use explicit key actions")
    u=ctypes.WinDLL("user32",use_last_error=True)
    u.GetForegroundWindow.restype=wintypes.HWND
    if expected_hwnd and u.GetForegroundWindow()!=expected_hwnd:
        raise RuntimeError("Foreground window changed")
    raw=text.encode("utf-16-le")
    events=[]
    for i in range(0,len(raw),2):
        unit=int.from_bytes(raw[i:i+2],"little")
        for flags in (4,6):
            e=INPUT();e.type=1;e.union.ki=KEYBDINPUT(0,unit,flags,0,0);events.append(e)
    array=(INPUT*len(events))(*events)
    u.SendInput.argtypes=[wintypes.UINT,ctypes.POINTER(INPUT),ctypes.c_int]
    u.SendInput.restype=wintypes.UINT
    sent=u.SendInput(len(array),array,ctypes.sizeof(INPUT))
    if sent!=len(array):
        raise OSError(ctypes.get_last_error(),f"SendInput accepted {sent}/{len(array)} events; do not blindly retry")
    return {"events_sent":sent,"characters":len(text),"verified":False}

# Standard Windows virtual-key shortcuts do not depend on VkKeyScan's
# character-to-key mapping for the current keyboard layout.
_MODIFIERS = {
    "ctrl": (0x11, "ctrl"), "ctrlleft": (0xA2, "ctrl"), "ctrlright": (0xA3, "ctrl"),
    "shift": (0x10, "shift"), "shiftleft": (0xA0, "shift"), "shiftright": (0xA1, "shift"),
    "alt": (0x12, "alt"), "altleft": (0xA4, "alt"), "altright": (0xA5, "alt"),
}

def shortcut_vks(keys):
    if not 2 <= len(keys) <= 4:
        return None
    keys=[k.lower() for k in keys]
    last=keys[-1]
    if len(last)!=1 or last not in "abcdefghijklmnopqrstuvwxyz0123456789":
        return None
    mods=[_MODIFIERS.get(k) for k in keys[:-1]]
    if any(m is None for m in mods) or len({m[1] for m in mods})!=len(mods):
        return None
    return tuple(m[0] for m in mods)+(ord(last.upper()),)

def shortcut_events(vks):
    def flags(vk, up):
        return (1 if vk in (0xA3,0xA5) else 0) | (2 if up else 0)
    return [(vk,flags(vk,False)) for vk in vks]+[(vk,flags(vk,True)) for vk in reversed(vks)]

def send_shortcut(vks, expected_hwnd):
    if not expected_hwnd:
        raise RuntimeError("No foreground window")
    u=ctypes.WinDLL("user32",use_last_error=True)
    u.GetForegroundWindow.restype=wintypes.HWND
    u.GetAsyncKeyState.argtypes=[ctypes.c_int]
    u.GetAsyncKeyState.restype=ctypes.c_short
    u.SendInput.argtypes=[wintypes.UINT,ctypes.POINTER(INPUT),ctypes.c_int]
    u.SendInput.restype=wintypes.UINT
    def send(events):
        values=[]
        for vk,flags in events:
            e=INPUT();e.type=1;e.union.ki=KEYBDINPUT(vk,0,flags,0,0);values.append(e)
        arr=(INPUT*len(values))(*values)
        return u.SendInput(len(arr),arr,ctypes.sizeof(INPUT))
    # Do not release modifiers or keys the user is already physically holding.
    if any(u.GetAsyncKeyState(vk)&0x8000 for vk in set(vks)|{0x10,0x11,0x12,0x5B,0x5C}):
        raise RuntimeError("Keyboard key already held")
    events=shortcut_events(vks)
    if u.GetForegroundWindow()!=expected_hwnd:
        raise RuntimeError("Foreground window changed")
    sent=send(events)
    if sent!=len(events):
        err=ctypes.get_last_error()
        # Only release keys accepted from this incomplete batch. Never retry
        # the action itself after a partial result.
        down=min(sent,len(vks))
        up=max(0,sent-len(vks))
        held=list(vks[:down])
        if up:held=held[:-up]
        if held:
            release=[(vk,(1 if vk in (0xA3,0xA5) else 0)|2) for vk in reversed(held)]
            send(release)
        raise OSError(err,f"SendInput accepted {sent}/{len(events)} shortcut events; do not blindly retry")
