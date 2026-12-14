"""Read-only annotated screenshot; UIA evidence and OCR text are kept distinct.
No pixel-only semantic classifier, input actions, or retained screenshots."""
from __future__ import annotations
import io,time
from PIL import Image,ImageDraw,ImageFont
from . import screen_v4 as screen
from .ocr_engine import recognize_image,LANGS

CONTROL_TYPES={"Button","CheckBox","RadioButton","Edit","ComboBox","Hyperlink","MenuItem","TabItem","ListItem","TreeItem","Slider","Spinner","SplitButton","DataItem"}

def area(r):
    return max(0,r[2]-r[0])*max(0,r[3]-r[1])

def overlap(a,b):
    return area([max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3])])

def clip(r,b):
    c=[max(r[0],b[0]),max(r[1],b[1]),min(r[2],b[2]),min(r[3],b[3])]
    return c if area(c)>0 else None

def build_map(meta,ocr=None,limit=100):
    if not 1<=limit<=150:raise ValueError("limit must be 1..150")
    w,h=meta["image_size"];bounds=[0,0,w,h]
    items=[];excluded=[];omitted_rects=[];omitted=0
    custom=[];custom_omitted=0
    for e in meta["uia"]["elements"]:
        if not e["visible"]:continue
        r=clip(e["image_rect"],bounds)
        if not r:continue
        if e["password"]:excluded.append(r);continue
        if e["type"]=="Custom":
            if "rect" in e and not clip(e["rect"],meta["capture_rect"]):continue
            if len(custom)>=limit:custom_omitted+=1;continue
            custom.append({"source":"uia","type":"Custom","image_rect":r,
                           "semantic_role":"unknown","verified_actionable":False})
            continue
        if e["type"] not in CONTROL_TYPES:continue
        # Validate physical bounds before counting omitted controls. An invalid
        # control must not create false OCR ambiguity when the output is limited.
        physical_rect=None
        if "rect" in e:
            physical_rect=clip(e["rect"],meta["capture_rect"])
            if not physical_rect:continue
        if len(items)>=limit:omitted+=1;omitted_rects.append(r);continue
        item={"id":len(items)+1,"source":"uia","type":e["type"],"name":e["name"],"uia_id":e["id"],
              "enabled":e["enabled"],"image_rect":r,"ocr_words":[]}
        # Preserve original UIA physical geometry (diagnostic bounds only).
        if physical_rect is not None:item["desktop_rect"]=physical_rect
        items.append(item)
    unassigned=[];ambiguous=0;redacted=0;omitted_matches=0;uncertain=0
    partial=bool(meta['uia']['partial'])
    evidence=meta.get("frame_uia_evidence")
    evidence=evidence if isinstance(evidence,dict) else {}
    sampled_match=(evidence.get("status")=="sampled_match"
                   and evidence.get("pixel_match") is True
                   and evidence.get("window_layout_match") is True
                   and evidence.get("uia_complete") is True
                   and meta.get("consistent_window") is True)
    association_uncertain=partial or not sampled_match
    if ocr:
        for line in ocr["lines"]:
            for word in line["words"]:
                r=clip(word["rect"],bounds)
                if not r:continue
                if any(overlap(r,b)>0 for b in excluded):redacted+=1;continue
                matches=[i for i in items if overlap(r,i["image_rect"])/area(r)>=.85]
                # Never infer actionability from OCR. Avoid arbitrary assignment to nested/overlapping controls.
                hidden_matches=sum(overlap(r,b)/area(r)>=.85 for b in omitted_rects)
                if hidden_matches:omitted_matches+=1
                total_matches=len(matches)+hidden_matches
                if len(matches)==1 and not hidden_matches and not association_uncertain:
                    matches[0]["ocr_words"].append({"text":word["text"],"image_rect":r})
                else:
                    if total_matches>1:ambiguous+=1
                    if association_uncertain:uncertain+=1
                    unassigned.append({"source":"ocr","type":"text","text":word["text"],"image_rect":r,"ambiguous":total_matches>1,"matches_omitted_control":bool(hidden_matches),
                                       "association_uncertain":association_uncertain,"uia_match_count":total_matches})
    def physical(r):
        l,t,rr,bb=meta["capture_rect"]
        return [l+int(r[0]*(rr-l)/w),t+int(r[1]*(bb-t)/h),l+int(r[2]*(rr-l)/w+.999999),t+int(r[3]*(bb-t)/h+.999999)]
    for i in items:
        if "desktop_rect" not in i:
            i["desktop_rect"]=physical(i["image_rect"])
    for i in unassigned:
        i["desktop_rect"]=physical(i["image_rect"])
    return {"controls":items,"control_count":len(items),"controls_omitted":omitted,
            "custom_regions":custom,"custom_region_count":len(custom),"custom_regions_omitted":custom_omitted,
            "custom_region_note":"Visible UIA Custom regions are diagnostic bounds only; no semantic or action verification.",
            "unassigned_text":unassigned[:200],"unassigned_total":len(unassigned),
            "ambiguous_words":ambiguous,"words_matching_omitted_controls":omitted_matches,"ocr_words_redacted":redacted,
            "uia_partial":partial,"uncertain_associations":uncertain,
            "sampled_frame_match":sampled_match,"frame_uia_atomicity_verified":False,
            "frame_evidence_status":evidence.get("status","unknown"),
            "note":"UIA exposes candidate controls, not verified click targets. OCR text is not a semantic element classifier. Incomplete UIA trees or unconfirmed frame matches do not establish OCR associations. Sampled agreement is not atomicity. IDs are local to this observation."}

def annotate(image,items):
    im=image.convert("RGB").copy();d=ImageDraw.Draw(im)
    font=ImageFont.load_default(size=14)
    for item in items:
        x,y,r,b=item["image_rect"];color="#39DDA4" if item["enabled"] else "#E9AA53"
        d.rectangle((x,y,max(x,r-1),max(y,b-1)),outline=color,width=2)
        label=str(item["id"]);box=d.textbbox((0,0),label,font=font);tw=box[2]+8;th=19
        ly=max(0,y-th)
        d.rectangle((x,ly,min(im.width-1,x+tw),min(im.height-1,ly+th)),fill="#10271F")
        d.text((x+3,ly+1),label,font=font,fill=color)
    return im

def observe_map(language="",max_width=1600,limit=100):
    if language and language not in LANGS:raise ValueError("Unsupported language")
    if not 1<=limit<=150:raise ValueError("Invalid limit")
    start=time.perf_counter()
    meta,data=screen.observe("active",max_width=max_width,quality="fast",include_uia=True,element_limit=300)
    if not meta["consistent_window"]:raise RuntimeError("Window changed; re-observe")
    image=Image.open(io.BytesIO(data)).convert("RGB")
    ocr=recognize_image(image,language) if language else None
    result=build_map(meta,ocr,limit)
    result.update({"snapshot_id":meta["snapshot_id"],"captured_utc":meta["captured_utc"],
                   "foreground":meta["foreground"],"capture_rect":meta["capture_rect"],"image_size":meta["image_size"],
                   "ocr_language":language or None,"ocr_ms":ocr["total_ocr_ms"] if ocr else None,
                   "uia_ms":meta["uia"].get("elapsed_ms"),"capture_ms":meta["capture_ms"],
                   "source_note":"UIA tree and screenshot are sequential; OCR uses the same screenshot. No automatic input."})
    marked=annotate(image,result["controls"])
    out=io.BytesIO();marked.save(out,format="PNG")
    result["elapsed_ms"]=round((time.perf_counter()-start)*1000,2)
    return result,out.getvalue()
