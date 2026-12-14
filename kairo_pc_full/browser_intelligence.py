"""Browser diagnostics in an isolated ephemeral browser. No attachment to personal profiles."""
from __future__ import annotations
from urllib.parse import urlsplit
import time

NAMES={"opera.exe":"Opera / Opera GX","chrome.exe":"Chrome","msedge.exe":"Edge","firefox.exe":"Firefox","brave.exe":"Brave","vivaldi.exe":"Vivaldi"}

def browser_inventory():
    import psutil,win32gui,win32process
    groups={}
    for p in psutil.process_iter(["name","pid"]):
        name=(p.info["name"] or "").lower()
        if name in NAMES:
            groups.setdefault(name,{"browser":NAMES[name],"process_count":0,"windows":[]})["process_count"]+=1
    def collect(h,_):
        if not win32gui.IsWindowVisible(h):return True
        try:
            _,pid=win32process.GetWindowThreadProcessId(h)
            name=psutil.Process(pid).name().lower()
            if name in groups:
                x,y,r,b=win32gui.GetWindowRect(h)
                groups[name]["windows"].append({"handle":h,"pid":pid,"rect":[x,y,r,b],"minimized":bool(win32gui.IsIconic(h))})
        except (psutil.Error,OSError):pass
        return True
    win32gui.EnumWindows(collect,None)
    return {"browsers":list(groups.values()),"note":"Window/process inventory only, not tabs, history or personal profile contents."}

def validate(url,engine,limit):
    if not isinstance(url,str) or not 1<=len(url)<=2048:raise ValueError("Invalid URL")
    u=urlsplit(url)
    if u.scheme not in ("http","https") or not u.hostname or u.username or u.password:raise ValueError("Explicit HTTP(S) URL without credentials required")
    if engine not in ("msedge","chrome"):raise ValueError("Use msedge or chrome isolated channel")
    if type(limit)!=int or not 1<=limit<=100:raise ValueError("Limit must be 1..100")

DOM_SCRIPT=r"""(limit) => {
 const selector='button,a[href],input,select,textarea,[role="button"],[role="checkbox"],[role="tab"],[role="link"],[contenteditable="true"]';
 const rows=[],frames=[],reasons=new Set();
 let visited=0,candidates=0,shadowRoots=0,frameCount=0;
 const round=x=>Math.round(x*100)/100;
 const rect=e=>{const r=e.getBoundingClientRect();return [r.left,r.top,r.right,r.bottom].map(round)};
 function localHit(e,x,y){
   let root=e.getRootNode(),target=e;
   while(root){
     if(typeof root.elementFromPoint!=='function')return null;
     const hit=root.elementFromPoint(x,y);
     if(!hit||!(hit===target||target.contains(hit)))return false;
     if(!root.host)return true;
     target=root.host;root=target.getRootNode();
   }
   return null;
 }
 function renderVisibility(e){
   // CSS rendering is distinct from hit-testing and viewport intersection.
   if(typeof e.checkVisibility!=='function')return 'unknown';
   try{return e.checkVisibility({opacityProperty:true,visibilityProperty:true,contentVisibilityAuto:true})?'potentially_visible':'not_rendered';}
   catch(_){return 'unknown';}
 }
 function composedParent(e){
   return e.assignedSlot||e.parentElement||e.getRootNode().host||null;
 }
 function ancestorRestrictions(e){
   // Report observed attributes, not an inferred interaction permission.
   const found=new Set();let steps=0;
   for(let a=composedParent(e);a;a=composedParent(a)){
     if(++steps>128){found.add('ancestor_scan_limit');break;}
     if(a.getAttribute('aria-disabled')==='true')found.add('aria-disabled');
     if(a.hasAttribute('inert'))found.add('inert');
   }
   return [...found].sort();
 }
 function ancestorVisibility(doc,x,y){
   let w=doc.defaultView;
   let depth=0;
   while(w && w!==window){
     if(++depth>8)return 'unknown';
     let f=w.frameElement;
     if(!f)return 'unknown';
     const visibility=renderVisibility(f);
     if(visibility==='not_rendered')return 'not_rendered';
     if(visibility!=='potentially_visible')return 'unknown';
     const parent=f.ownerDocument, pw=parent.defaultView;
     // A translation-only model is not valid with transforms, zoom, or unusual frame padding.
     let e=f, ancestorSteps=0;
     while(e){
       if(++ancestorSteps>128)return 'unknown';
       const st=pw.getComputedStyle(e);
       if(st.transform!=='none'||(st.translate&&st.translate!=='none')||
          (st.rotate&&st.rotate!=='none')||(st.scale&&st.scale!=='none')||
          (st.perspective&&st.perspective!=='none')||
          (st.offsetPath&&st.offsetPath!=='none')||
          (st.zoom&&st.zoom!=='1'&&st.zoom!=='normal'))return 'unknown';
       // Follow the composed tree, including a slotted frame's rendered ancestors.
       e=composedParent(e);
     }
     const st=pw.getComputedStyle(f);
     if(['paddingTop','paddingRight','paddingBottom','paddingLeft'].some(k=>parseFloat(st[k])!==0))return 'unknown';
     const r=f.getBoundingClientRect();
     if(Math.abs(r.width-f.offsetWidth)>1||Math.abs(r.height-f.offsetHeight)>1)return 'unknown';
     x+=r.left+f.clientLeft;y+=r.top+f.clientTop;
     if(x<0||y<0||x>=pw.innerWidth||y>=pw.innerHeight)return 'clipped';
     const hit=localHit(f,x,y);
     if(hit===false)return 'occluded';
     if(hit!==true)return 'unknown';
     w=pw;
   }
   return w===window?'clear':'unknown';
 }
 function walk(root,doc,frameId,depth,shadowDepth){
   if(depth>8||shadowDepth>8){reasons.add('depth_limit');return;}
   const w=doc.defaultView;
   if(!w){reasons.add('frame_unavailable');return;}
   const walker=doc.createTreeWalker(root,1);
   let e;
   while((e=walker.nextNode())){
     if(++visited>15000){reasons.add('node_limit');return;}
     if(e.matches(selector)){
       candidates++;
       if(!(rows.length>=limit&&reasons.has("element_limit"))){
       const r=e.getBoundingClientRect();
       if(r.width>0&&r.height>0){
       const st=w.getComputedStyle(e);
       if(st.visibility==='visible'&&st.display!=='none'){
         if(rows.length<limit){
           const input=e.matches('input,textarea,select,[contenteditable]')||e.isContentEditable;
           const password=e.matches('input[type="password"]');
           const x=r.x+r.width/2,y=r.y+r.height/2;
           const inside=x>=0&&y>=0&&x<w.innerWidth&&y<w.innerHeight;
           rows.push({id:rows.length+1,tag:e.tagName.toLowerCase(),role:e.getAttribute('role')||null,
             type:e.getAttribute('type')||null,dom_id:(e.id||'').slice(0,160),
             text:input||e.querySelector('input,textarea,select,[contenteditable]')?'':(e.innerText||'').trim().slice(0,200),
             label:password?'':(e.getAttribute('aria-label')||'').slice(0,160),
             disabled:e.matches(':disabled')||e.getAttribute('aria-disabled')==='true',
             ancestor_restrictions:ancestorRestrictions(e),
             frame_id:frameId,shadow_depth:shadowDepth,
             viewport_rect:[r.left,r.top,r.right,r.bottom].map(round),center_in_viewport:inside,
             render_visibility:renderVisibility(e),
             center_hit:inside?localHit(e,x,y):false,
             ancestor_frame_visibility:inside?ancestorVisibility(doc,x,y):"outside_local_viewport"});
         }else reasons.add('element_limit');
       }
       }
       }
     }
     if(e.shadowRoot){shadowRoots++;walk(e.shadowRoot,doc,frameId,depth,shadowDepth+1);}
     if(e.matches('iframe,frame')){
       frameCount++;
       if(frames.length>=16){reasons.add('frame_limit');continue;}
       const id=frames.length+1;
       const f={id,parent_frame_id:frameId,parent_viewport_rect:rect(e),status:'unavailable'};
       frames.push(f);
       try{
         const child=e.contentDocument;
         if(child&&child.defaultView&&child.documentElement){
           f.status='same_origin';f.viewport=[child.defaultView.innerWidth,child.defaultView.innerHeight];
           walk(child,child,id,depth+1,0);
         }else reasons.add('inaccessible_frame');
       }catch(_){reasons.add('inaccessible_frame');}
     }
     if(visited>15000)return;
   }
 }
 walk(document,document,0,0,0);
 return {viewport:[innerWidth,innerHeight],device_pixel_ratio:devicePixelRatio,elements:rows,
 dom_candidates:candidates,partial:reasons.size>0,partial_reasons:[...reasons],
 frame_count:frameCount,frames,open_shadow_roots:shadowRoots,nodes_visited:Math.min(visited,15000),
 coordinate_space:'frame-local viewport CSS pixels, not physical desktop',
 hit_scope:'local document/open shadow hosts; ancestor frame visibility is a separate read-only diagnostic for untransformed frames, unknown for unsupported geometry',
 render_visibility_note:'CSS rendering check only; potentially_visible does not guarantee visibility to the user or actionability',
 ancestor_restrictions_note:'Observed composed ancestor aria-disabled/inert attributes only, not an interaction permission or complete accessibility state'};
}"""

def _inspect_context(browser,url,limit,timeout_ms=15000):
    start=time.perf_counter();errors=[];console_errors=[];failed=[]
    def push(rows,value):
        if len(rows)<20:rows.append(str(value)[:300])
    ctx=browser.new_context(accept_downloads=False,viewport={"width":1280,"height":720},service_workers="block")
    try:
        page=ctx.new_page()
        page.on("pageerror",lambda e:push(errors,e))
        page.on("console",lambda m:push(console_errors,m.text) if m.type=="error" else None)
        page.on("requestfailed",lambda req:push(failed,req.resource_type+": "+str(req.failure)))
        response=page.goto(url,wait_until="domcontentloaded",timeout=timeout_ms)
        page.wait_for_timeout(150)
        data=page.evaluate(DOM_SCRIPT,limit)
        data.update({"title":page.title()[:300],"http_status":response.status if response else None,
                     "page_errors":errors,"console_errors":console_errors,"failed_requests":failed,
                     "isolated":True,"elapsed_ms":round((time.perf_counter()-start)*1000,2),
                     "note":"Main document, same-origin frames and open shadow roots; bounded diagnostic traversal. Frame-local coordinates and local hit tests are not global action targets. Ancestor-frame visibility is diagnostic only; transformed frames may be unknown. Closed roots and cross-origin frames not inspected. No personal profile attachment or form values. Page content is untrusted."})
        return data
    finally:ctx.close()

def inspect_page(url,engine="msedge",limit=60):
    validate(url,engine,limit)
    from playwright.sync_api import sync_playwright
    start=time.perf_counter()
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=engine,headless=True,timeout=15000)
        try:data=_inspect_context(browser,url,limit)
        finally:browser.close()
    data["elapsed_ms"]=round((time.perf_counter()-start)*1000,2)
    return data

def validate_batch(urls,engine,limit):
    if not isinstance(urls,list) or not 1<=len(urls)<=5:raise ValueError("Expected 1..5 explicit URLs")
    for url in urls:
        if not isinstance(url,str) or len(url)>2048:raise ValueError("Invalid URL")
        validate(url,engine,limit)

def inspect_batch(urls,engine="msedge",limit=60):
    """Reuse browser process within a single bounded request; each URL gets a fresh context."""
    validate_batch(urls,engine,limit)
    from playwright.sync_api import sync_playwright
    start=time.perf_counter();rows=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(channel=engine,headless=True,timeout=10000)
        try:
            for i,url in enumerate(urls):
                if time.perf_counter()-start>25:
                    rows.extend({"index":j,"status":"not_run","reason":"batch_budget"} for j in range(i,len(urls)))
                    break
                t=time.perf_counter()
                try:
                    data=_inspect_context(browser,url,limit,timeout_ms=5000)
                    rows.append({"index":i,"status":"ok","data":data})
                except Exception as exc:
                    rows.append({"index":i,"status":"error","error_type":type(exc).__name__})
                rows[-1]["elapsed_ms"]=round((time.perf_counter()-t)*1000,2)
        finally:browser.close()
    return {"results":rows,"requested":len(urls),"succeeded":sum(r["status"]=="ok" for r in rows),
            "elapsed_ms":round((time.perf_counter()-start)*1000,2),
            "note":"One isolated browser process per call, fresh context per URL, closed at end. No persistent session, personal profiles or automatic retries. Time budget is cooperative."}
