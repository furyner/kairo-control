import pytest
from playwright.sync_api import sync_playwright
from kairo_pc_full.browser_intelligence import DOM_SCRIPT

@pytest.fixture(scope="module")
def page():
    with sync_playwright() as p:
        b=p.chromium.launch(channel="msedge",headless=True)
        try:yield b.new_page()
        finally:b.close()

def test_hidden_overflow_not_partial(page):
    page.set_content("<button>One</button>"+"<button style='display:none'>Hidden</button>"*100)
    r=page.evaluate(DOM_SCRIPT,1)
    assert r["dom_candidates"]==101 and not r["partial"]

def test_after_limit_walks_frames_shadow(page):
    page.set_content("<button>One</button><button>Two</button><div id='host'></div><iframe></iframe>")
    page.evaluate("""()=>{document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<button>Shadow</button>';document.querySelector('iframe').contentDocument.body.innerHTML='<button>Frame</button>'}""")
    r=page.evaluate(DOM_SCRIPT,1)
    assert r["dom_candidates"]==4 and r["partial_reasons"]==["element_limit"]
    assert len(r["elements"])==1 and r["frame_count"]==1 and r["open_shadow_roots"]==1

def test_node_budget_after_limit(page):
    page.set_content("<button>One</button><button>Two</button>"+"<button>Extra</button>"*15100)
    r=page.evaluate(DOM_SCRIPT,1)
    assert r["nodes_visited"]==15000 and len(r["elements"])==1
    assert set(r["partial_reasons"])=={"element_limit","node_limit"}
