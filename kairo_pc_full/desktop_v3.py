"""Windows UIA, display coordinates and isolated browser automation."""
from __future__ import annotations
import ctypes, threading, time
from urllib.parse import urlsplit
from . import core
from . import v3
GUI_LOCK=threading.RLock()

def windows(limit: int=30):
    from pywinauto import Desktop
    result=[]
    for w in Desktop(backend="uia").windows()[:max(1,min(limit,100))]:
        try:
            result.append({"handle":w.handle,"title":w.window_text(),"pid":w.process_id()})
        except Exception:
            continue
    return result

def _element(w):
    i=w.element_info
    r=w.rectangle()
    return {"name":i.name,"automation_id":i.automation_id,"control_type":i.control_type,
            "class_name":i.class_name,"rectangle":[r.left,r.top,r.right,r.bottom],
            "enabled":w.is_enabled(),"visible":w.is_visible()}

def _window(handle):
    from pywinauto import Desktop
    if not handle or not ctypes.windll.user32.IsWindow(handle):
        raise ValueError("Invalid window handle")
    return Desktop(backend="uia").window(handle=handle).wrapper_object()

def _matching_elements(handle, name, automation_id, control_type):
    # The installed UIA build_condition has no auto_id parameter.
    # Retain the provider's title/type filter and compare AutomationId exactly,
    # before applying any result limit or checking invocation uniqueness.
    kwargs={k:v for k,v in {"title":name,"control_type":control_type}.items() if v}
    rows=_window(handle).descendants(**kwargs)
    if automation_id:
        rows=[w for w in rows if w.element_info.automation_id==automation_id]
    return rows


def find(handle: int, name: str="", automation_id: str="", control_type: str="", limit: int=60):
    if not any((name,automation_id,control_type)):
        raise ValueError("Specify a name, automation ID or control type")
    return [_element(w) for w in _matching_elements(handle,name,automation_id,control_type)[:max(1,min(limit,100))]]

def invoke(handle: int, name: str="", automation_id: str="", control_type: str=""):
    if not (name or automation_id):
        raise ValueError("Specify exact element name or automation ID")
    with GUI_LOCK:
        rows=_matching_elements(handle,name,automation_id,control_type)
        if len(rows)!=1:
            raise ValueError(f"Expected one element, found {len(rows)}")
        w=rows[0]
        if not w.is_enabled() or not w.is_visible():
            raise ValueError("Element not interactable")
        w.invoke()
        return {"invoked":True,"element":_element(w)}

def monitors():
    from ctypes import wintypes
    u=ctypes.windll.user32
    class INFO(ctypes.Structure):
        _fields_=[("cbSize",wintypes.DWORD),("rcMonitor",wintypes.RECT),("rcWork",wintypes.RECT),("dwFlags",wintypes.DWORD)]
    u.GetMonitorInfoW.argtypes=[wintypes.HANDLE,ctypes.POINTER(INFO)]
    u.GetMonitorInfoW.restype=wintypes.BOOL
    rows=[]
    CB=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HANDLE,wintypes.HDC,ctypes.POINTER(wintypes.RECT),wintypes.LPARAM)
    def callback(h,dc,r,p):
        i=INFO(); i.cbSize=ctypes.sizeof(i)
        if u.GetMonitorInfoW(h,ctypes.byref(i)):
            m=i.rcMonitor
            rows.append({"left":m.left,"top":m.top,"right":m.right,"bottom":m.bottom,"primary":bool(i.dwFlags&1)})
        return True
    cb=CB(callback)
    u.EnumDisplayMonitors.argtypes=[wintypes.HDC,ctypes.POINTER(wintypes.RECT),CB,wintypes.LPARAM]
    u.EnumDisplayMonitors.restype=wintypes.BOOL
    if not u.EnumDisplayMonitors(None,None,cb,0):
        raise OSError("EnumDisplayMonitors failed")
    return rows

def drag(x: int,y: int,to_x: int,to_y: int,seconds: float=.5):
    import pyautogui as pag
    displays=monitors()
    for px,py in ((x,y),(to_x,to_y)):
        if not any(m["left"]<=px<m["right"] and m["top"]<=py<m["bottom"] for m in displays):
            raise ValueError("Coordinate outside monitor")
    if not .1<=seconds<=5:
        raise ValueError("Duration must be 0.1-5 seconds")
    with GUI_LOCK:
        pag.moveTo(x,y)
        try:
            pag.dragTo(to_x,to_y,duration=seconds,button="left")
        except BaseException:
            # dragTo releases the button itself on success. Only attempt
            # cleanup on failure, without disabling the GUI failsafe.
            pag.mouseUp(button="left")
            raise
    return {"dragged":True}

def browser_probe(url: str, selector: str="", engine: str="msedge"):
    # Isolated, ephemeral browser: never attach to a user's authenticated profile.
    from playwright.sync_api import sync_playwright
    u=urlsplit(url)
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password:
        raise ValueError("Use explicit http(s) URL without credentials")
    if engine not in ("msedge","chrome"):
        raise ValueError("Unsupported installed browser channel")
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=engine,headless=True)
        try:
            page=browser.new_page(accept_downloads=False)
            page.set_default_timeout(8000)
            resp=page.goto(url,wait_until="domcontentloaded",timeout=15000)
            cdp=page.context.new_cdp_session(page)
            version=cdp.send("Browser.getVersion")
            rows=[]
            if selector:
                items=page.locator(selector)
                for i in range(min(items.count(),30)):
                    loc=items.nth(i)
                    rows.append({"text":loc.inner_text()[:1000],"visible":loc.is_visible()})
            return {"title":page.title(),"url":page.url,"http_status":resp.status if resp else None,
                    "elements":rows,"browser":version.get("product"),"cdp_protocol":version.get("protocolVersion")}
        finally:
            browser.close()

def browser_workflow(url: str, steps: list[dict], engine: str="msedge"):
    """One explicitly requested sequence in an isolated browser."""
    from playwright.sync_api import sync_playwright
    u=urlsplit(url)
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password:
        raise ValueError("Use explicit http(s) URL without credentials")
    if engine not in ("msedge","chrome") or not 1<=len(steps)<=20:
        raise ValueError("Invalid browser channel or step count")
    # Validate complete workflow before performing any action.
    for step in steps:
        if step.get("action") not in {"click","fill","read","wait_visible","select"}:
            raise ValueError("Unsupported browser action")
        if not isinstance(step.get("selector"),str) or not 1<=len(step["selector"])<=500:
            raise ValueError("Selector required")
        if step["action"] in {"fill","select"} and (not isinstance(step.get("value"),str) or len(step["value"])>4000):
            raise ValueError("Invalid value")
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=engine,headless=True)
        try:
            page=browser.new_page(accept_downloads=False)
            page.set_default_timeout(8000)
            page.goto(url,wait_until="domcontentloaded",timeout=15000)
            result=[]
            for step in steps:
                action=step["action"];loc=page.locator(step["selector"])
                if loc.count()!=1:raise ValueError("Selector must match exactly one element")
                row={"action":action}
                if action=="click":loc.click()
                elif action=="fill":loc.fill(step["value"])
                elif action=="select":loc.select_option(value=step["value"])
                elif action=="wait_visible":loc.wait_for(state="visible")
                elif action=="read":row["text"]=loc.inner_text()[:2000]
                result.append(row)
            return {"title":page.title(),"url":page.url,"steps":result}
        finally:browser.close()
