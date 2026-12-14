import json
import pytest
from playwright.sync_api import sync_playwright
from kairo_pc_full.browser_intelligence import DOM_SCRIPT

@pytest.fixture
def browser():
    with sync_playwright() as p:
        b=p.chromium.launch(channel="msedge",headless=True)
        try:yield b
        finally:b.close()

@pytest.fixture
def page(browser):
    ctx=browser.new_context(viewport={"width":800,"height":600},accept_downloads=False)
    try:
        page=ctx.new_page()
        page.set_default_timeout(4000)
        yield page
    finally:ctx.close()

def test_frames_shadow_and_hits(page):
    page.set_content("""<button id='main'>Main</button>
    <div id='host' style='position:absolute;left:100px;top:100px'></div>
    <iframe id='frame' style='position:absolute;left:20px;top:220px;width:300px;height:150px' srcdoc="<button id='inner'>Inner</button><input value='FRAME_PRIVATE_VALUE'>"></iframe>
    <script>let s=document.querySelector('#host').attachShadow({mode:'open'});
    s.innerHTML='<button id="shadow" style="width:100px;height:35px">Shadow</button><input type="password" value="SHADOW_SECRET">';</script>""")
    page.wait_for_selector("iframe")
    page.frame_locator("#frame").locator("#inner").wait_for()
    r=page.evaluate(DOM_SCRIPT,60)
    rows={x["dom_id"]:x for x in r["elements"]}
    assert rows["main"]["frame_id"]==0 and rows["main"]["center_hit"]
    assert rows["shadow"]["shadow_depth"]==1 and rows["shadow"]["center_hit"]
    assert rows["inner"]["frame_id"]==1 and rows["inner"]["center_hit"]
    assert r["frames"][0]["status"]=="same_origin" and r["open_shadow_roots"]==1
    assert not r["partial"]
    assert "FRAME_PRIVATE_VALUE" not in json.dumps(r) and "SHADOW_SECRET" not in json.dumps(r)
    page.evaluate("""()=>{let e=document.createElement('div');e.style='position:absolute;left:100px;top:100px;width:100px;height:35px;background:white;z-index:999';document.body.appendChild(e)}""")
    r=page.evaluate(DOM_SCRIPT,60)
    assert not next(x for x in r["elements"] if x["dom_id"]=="shadow")["center_hit"]

def test_inaccessible_sandbox_frame(page):
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from threading import Thread
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body=b'<iframe sandbox src="/child"></iframe>' if self.path=="/" else b'<button>Hidden frame</button>'
            self.send_response(200)
            self.send_header("Content-Type","text/html")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        page.goto(f"http://127.0.0.1:{server.server_port}/",wait_until="load",timeout=4000)
        r=page.evaluate(DOM_SCRIPT,60)
        assert r["partial"] and "inaccessible_frame" in r["partial_reasons"]
        assert r["frames"][0]["status"]=="unavailable" and not r["elements"]
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2)

def test_element_limit(page):
    page.set_content("<button>One</button><button>Two</button>")
    r=page.evaluate(DOM_SCRIPT,1)
    assert len(r["elements"])==1 and r["dom_candidates"]==2
    assert "element_limit" in r["partial_reasons"]

def test_exact_limit_not_partial(page):
    page.set_content("<button>One</button>")
    r=page.evaluate(DOM_SCRIPT,1)
    assert len(r["elements"])==1 and not r["partial"]

def test_node_budget(page):
    page.set_content("<div></div>"*15100)
    r=page.evaluate(DOM_SCRIPT,10)
    assert r["nodes_visited"]==15000 and "node_limit" in r["partial_reasons"]

def test_closed_shadow_not_inspected(page):
    page.set_content("<div id='host'></div><script>document.querySelector('#host').attachShadow({mode:'closed'}).innerHTML='<button>Private</button>';</script>")
    r=page.evaluate(DOM_SCRIPT,60)
    assert not r["elements"] and r["open_shadow_roots"]==0


def test_nested_frame_coordinates(page):
    page.set_content("<iframe id='outer'></iframe>")
    outer=page.frame_locator("#outer")
    outer.locator("body").wait_for()
    page.evaluate("""()=>{document.querySelector('#outer').contentDocument.body.innerHTML='<iframe id="nested"></iframe>'; const f=document.querySelector('#outer').contentDocument.querySelector('#nested');f.contentDocument.body.innerHTML='<button id="deep">Deep</button>';}""")
    r=page.evaluate(DOM_SCRIPT,60)
    assert len(r["frames"])==2
    assert r["frames"][1]["parent_frame_id"]==1
    row=next(x for x in r["elements"] if x["dom_id"]=="deep")
    assert row["frame_id"]==2 and row["center_hit"]
    assert not r["partial"]

def test_cross_origin_excluded(page):
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from threading import Thread
    class Child(BaseHTTPRequestHandler):
        def do_GET(self):
            body=b'<button id="foreign">Foreign</button>'
            self.send_response(200);self.send_header("Content-Length",str(len(body)))
            self.send_header("Content-Type","text/html");self.end_headers();self.wfile.write(body)
        def log_message(self,*args):pass
    child=ThreadingHTTPServer(("127.0.0.1",0),Child)
    class Parent(Child):
        def do_GET(self):
            body=('<button id="local">Local</button><iframe src="http://127.0.0.1:'+str(child.server_port)+'/"></iframe>').encode()
            self.send_response(200);self.send_header("Content-Length",str(len(body)))
            self.send_header("Content-Type","text/html");self.end_headers();self.wfile.write(body)
    parent=ThreadingHTTPServer(("127.0.0.1",0),Parent)
    servers=[child,parent]
    threads=[Thread(target=s.serve_forever,daemon=True) for s in servers]
    for t in threads:t.start()
    try:
        page.goto(f"http://127.0.0.1:{parent.server_port}/",wait_until="load",timeout=4000)
        r=page.evaluate(DOM_SCRIPT,60)
        assert r["partial"] and "inaccessible_frame" in r["partial_reasons"]
        assert {x["dom_id"] for x in r["elements"]}=={"local"}
        assert r["frames"][0]["status"]=="unavailable"
    finally:
        for s in servers:s.shutdown();s.server_close()
        for t in threads:t.join(timeout=2)


def test_parent_frame_occlusion(page):
    page.set_content('<iframe id="f" style="position:absolute;left:50px;top:50px;width:200px;height:120px;border:4px solid black" srcdoc="<button id=inner>Inner</button>"></iframe>')
    page.frame_locator("#f").locator("#inner").wait_for()
    def get():
        return next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert get()["ancestor_frame_visibility"]=="clear"
    page.evaluate("""()=>{let e=document.createElement('div');e.id='overlay';e.style='position:absolute;left:40px;top:40px;width:230px;height:150px;background:white;z-index:9';document.body.appendChild(e)}""")
    r=get()
    assert r["center_hit"] and r["ancestor_frame_visibility"]=="occluded"
    page.evaluate("()=>{document.querySelector('#overlay').remove();document.querySelector('#f').style.transform='scale(.9)'}")
    assert get()["ancestor_frame_visibility"]=="unknown"

def test_nested_parent_frame_occlusion(page):
    page.set_content('<iframe id="outer" style="position:absolute;left:40px;top:40px;width:400px;height:250px"></iframe>')
    page.frame_locator("#outer").locator("body").wait_for()
    page.evaluate("""()=>{const d=document.querySelector('#outer').contentDocument;d.body.innerHTML='<iframe id="nested"></iframe>';d.querySelector('#nested').contentDocument.body.innerHTML='<button id="deep">Deep</button>';}""")
    get=lambda:next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="deep")
    assert get()["ancestor_frame_visibility"]=="clear"
    page.evaluate("""()=>{let e=document.createElement('div');e.style='position:absolute;left:30px;top:30px;width:430px;height:280px;background:white;z-index:9';document.body.appendChild(e)}""")
    assert get()["ancestor_frame_visibility"]=="occluded"

@pytest.mark.parametrize("url",[None,"","http://example.com/"+"a"*2048])
def test_single_url_bounds(url):
    from kairo_pc_full.browser_intelligence import validate
    with pytest.raises(ValueError):validate(url,"msedge",60)


def test_css_render_visibility(page):
    page.set_content('<button id="normal">Normal</button><div style="opacity:0"><button id="transparent">Hidden</button></div><div style="content-visibility:hidden;height:40px"><button id="skipped">Skipped</button></div>')
    rows={x["dom_id"]:x for x in page.evaluate(DOM_SCRIPT,60)["elements"]}
    assert rows["normal"]["render_visibility"]=="potentially_visible"
    assert rows["transparent"]["render_visibility"]=="not_rendered"
    assert rows["skipped"]["render_visibility"]=="not_rendered"
    assert rows["transparent"]["center_hit"]  # Geometry alone is not visual visibility.

def test_transparent_frame_diagnostic(page):
    page.set_content('<iframe id="f" style="opacity:0" srcdoc="<button id=inner>Inner</button>"></iframe>')
    page.frame_locator("#f").locator("#inner").wait_for()
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["render_visibility"]=="potentially_visible"
    assert row["ancestor_frame_visibility"]=="not_rendered"


def test_unknown_frame_render_visibility_is_not_clear(page):
    page.set_content('<iframe id="f" srcdoc="<button id=inner>Inner</button>"></iframe>')
    page.frame_locator("#f").locator("#inner").wait_for()
    page.evaluate("()=>{document.querySelector('#f').checkVisibility=undefined}")
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["ancestor_frame_visibility"]=="unknown"


def test_slotted_frame_transformed_ancestor_unknown(page):
    page.set_content("""<div id="host"><iframe id="f" style="width:200px;height:120px" srcdoc="<button id=inner>Inner</button>"></iframe></div>
    <script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<div style="transform:rotate(180deg);width:220px"><slot></slot></div>';</script>""")
    page.frame_locator("#f").locator("#inner").wait_for()
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["ancestor_frame_visibility"]=="unknown"


def test_select_option_text_not_returned(page):
    page.set_content("""<div role="button" id="wrap"><select id="pick"><option selected>FIXTURE_OPTION_A</option><option>FIXTURE_OPTION_B</option></select></div>""")
    rows={x["dom_id"]:x for x in page.evaluate(DOM_SCRIPT,60)["elements"]}
    assert rows["wrap"]["text"]==rows["pick"]["text"]==""
    assert "FIXTURE_OPTION" not in json.dumps(rows)

def test_ancestor_restrictions_are_diagnostic(page):
    page.set_content("""<div aria-disabled="true"><button id="nested">Nested</button></div><div inert><button id="inert">Inert</button></div><button id="ordinary">Ordinary</button>""")
    rows={x["dom_id"]:x for x in page.evaluate(DOM_SCRIPT,60)["elements"]}
    assert rows["nested"]["ancestor_restrictions"]==["aria-disabled"]
    assert rows["inert"]["ancestor_restrictions"]==["inert"]
    assert rows["ordinary"]["ancestor_restrictions"]==[]
    assert not rows["inert"]["center_hit"]
    # Existing disabled means the control's own native/ARIA-disabled state.
    assert not rows["nested"]["disabled"]

def test_composed_ancestor_restrictions(page):
    page.set_content("""<div id="host"><button id="slotted">Slotted</button></div><script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<div aria-disabled="true"><slot></slot></div>';</script>""")
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="slotted")
    assert row["ancestor_restrictions"]==["aria-disabled"]

@pytest.mark.parametrize("style",["transform:rotate(8deg)","transform:skewX(10deg)","zoom:1.25","padding:5px","perspective:500px","translate:5px 0","scale:1.1"])
def test_unsupported_geometry_reports_unknown(page,style):
    page.set_content('<iframe id="f" style="'+style+'" srcdoc="<button id=inner>Inner</button>"></iframe>')
    page.frame_locator("#f").locator("#inner").wait_for()
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["ancestor_frame_visibility"]=="unknown"


def test_deep_frame_ancestor_budget_reports_unknown(page):
    page.set_content("<div>"*140+'<iframe id="f" srcdoc="<button id=inner>Inner</button>"></iframe>'+"</div>"*140)
    page.frame_locator("#f").locator("#inner").wait_for(timeout=4000)
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["ancestor_frame_visibility"]=="unknown"


@pytest.mark.parametrize("rotation",["0deg","180deg"])
@pytest.mark.parametrize("target",["frame","ancestor"])
def test_motion_path_geometry_reports_unknown(page,rotation,target):
    style="offset-path:path('M 0 0 L 200 0');offset-distance:100%;offset-rotate:"+rotation+";offset-anchor:0 0"
    page.set_content('<div id="host" style="position:absolute;left:250px;top:250px;width:220px;height:140px"><iframe id="f" style="width:200px;height:120px" srcdoc="<button id=inner>Inner</button>"></iframe></div>')
    page.locator("#f" if target=="frame" else "#host").evaluate("(e,style)=>{e.style.cssText+=';'+style}",style)
    page.frame_locator("#f").locator("#inner").wait_for(timeout=4000)
    row=next(x for x in page.evaluate(DOM_SCRIPT,60)["elements"] if x["dom_id"]=="inner")
    assert row["ancestor_frame_visibility"]=="unknown"
