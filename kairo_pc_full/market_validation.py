"""Offline validation of explicitly supplied MT5 Bridge market-data records.
No connection, credential access, trades or market predictions."""
from __future__ import annotations
import math,time
from collections import Counter

FRAMES={"M1":60,"M3":180,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400,"D1":86400,"W1":604800,"MN1":None}

def number(value):
    if type(value) not in (int,float):return False
    try:return math.isfinite(value)
    except (OverflowError,ValueError):return False

def check_records(rows,max_rows):
    if not isinstance(rows,list) or len(rows)>max_rows:raise ValueError("Expected bounded list of records")

def bar_record_issues(r):
    # Keep parity with the hot bulk loop in validate_bars; covered by tests.
    if not isinstance(r,dict) or any(not number(r.get(k)) for k in ("time","open","high","low","close","volume")):
        return ("invalid_record",)
    t,o,h,l,c,v=(r[k] for k in ("time","open","high","low","close","volume"))
    issues=[]
    if t<0 or t>253402300799 or t!=int(t):issues.append("invalid_time_seconds")
    if l>min(o,c) or h<max(o,c) or h<l:issues.append("invalid_ohlc")
    if v<0:issues.append("negative_volume")
    return issues

def validate_bars(rows,frame):
    check_records(rows,10000)
    if not isinstance(frame,str) or frame not in FRAMES:raise ValueError("Unsupported timeframe")
    counts=Counter();examples=[];previous=None;seen=set();valid=0;first=last=None
    frame_seconds=FRAMES[frame]; intraday=frame not in ("D1","W1","MN1")
    def issue(i,code):
        counts[code]+=1
        if len(examples)<50:examples.append({"index":i,"code":code})
    for i,r in enumerate(rows):
        if not isinstance(r,dict):
            issue(i,"invalid_record");continue
        t,o,h,l,c,v=r.get("time"),r.get("open"),r.get("high"),r.get("low"),r.get("close"),r.get("volume")
        if not (number(t) and number(o) and number(h) and number(l) and number(c) and number(v)):
            issue(i,"invalid_record");continue
        ok=True
        if t<0 or t>253402300799 or t!=int(t):
            issue(i,"invalid_time_seconds");ok=False
        if l>min(o,c) or h<max(o,c) or h<l:
            issue(i,"invalid_ohlc");ok=False
        if v<0:issue(i,"negative_volume");ok=False
        if not ok:continue
        if t in seen:issue(i,"duplicate_time")
        if previous is not None:
            if t<previous:issue(i,"out_of_order")
            elif frame_seconds and t-previous>frame_seconds:issue(i,"interval_gap")
            elif intraday and 0<t-previous<frame_seconds:issue(i,"short_interval")
        previous=t;seen.add(t);valid+=1
        first=t if first is None else min(first,t)
        last=t if last is None else max(last,t)
    return {"kind":"bars","frame":frame,"records":len(rows),"valid_numeric_ohlc_records":valid,
            "unique_valid_timestamps":len(seen),"first_time":first,"last_time":last,
            "issues":dict(counts),"examples":examples,"examples_truncated":sum(counts.values())>len(examples),
            "note":"Source timestamps are seconds. Intraday timestamps are converted by the bridge; D1/W1/MN1 retain source period labels. Gap and short-interval flags are diagnostic, not proof of missing data; market sessions or broker time conversion may affect spacing. No live verification. Volume is tick volume in the bridge."}

def validate_quotes(rows,as_of_ms,max_age_ms=30000):
    check_records(rows,1000)
    if not number(as_of_ms) or not 0<=as_of_ms<=253402300799000:raise ValueError("Explicit reference time in milliseconds required")
    if type(max_age_ms)!=int or not 1<=max_age_ms<=86400000:raise ValueError("Invalid age threshold")
    counts=Counter();examples=[];quotes=[];seen=set();valid=0
    def issue(i,code):
        counts[code]+=1
        if len(examples)<50:examples.append({"index":i,"code":code})
    for i,r in enumerate(rows):
        if not isinstance(r,dict) or not isinstance(r.get("symbol"),str) or not 1<=len(r["symbol"])<=64 or not r["symbol"].strip() or any(not number(r.get(k)) for k in ("bid","ask","price","timeMs","volume")):
            issue(i,"invalid_record");continue
        bid,ask,price,t,v=(r[k] for k in ("bid","ask","price","timeMs","volume"))
        if bid<0 or ask<0 or price<=0 or v<0 or not 0<t<=253402300799000:
            issue(i,"invalid_value");continue
        # The existing Bridge chooses positive bid as price; last is not returned.
        if bid>0 and price!=bid:issue(i,"price_bid_mismatch")
        for field in ("change","changePercent"):
            if field in r and not number(r[field]):issue(i,"invalid_"+field)
        for field in ("day","minute"):
            nested=r.get(field)
            if nested is None:continue
            diagnostics=bar_record_issues(nested)
            for code in diagnostics:issue(i,field+"_"+code)
        symbol=r["symbol"]
        if symbol in seen:issue(i,"duplicate_symbol")
        seen.add(symbol)
        age=as_of_ms-t
        state="fresh" if 0<=age<=max_age_ms else "future" if age<0 else "stale"
        if state!="fresh":issue(i,state+"_timestamp")
        spread=None
        if bid==0 or ask==0:issue(i,"missing_quote_side")
        elif ask<bid:issue(i,"crossed_quote")
        else:spread=ask-bid
        valid+=1
        if len(quotes)<100:
            quotes.append({"symbol":symbol,"timeMs":t,"age_ms":age,"age_state":state,"spread_price":spread})
    return {"kind":"quotes","records":len(rows),"valid_numeric_records":valid,"quotes":quotes,
            "issues":dict(counts),"examples":examples,"results_truncated":valid>len(quotes),
            "examples_truncated":sum(counts.values())>len(examples),
            "note":"Offline quote validation relative to caller-supplied time. Stale is not proof of outage or market closure. Zero bid/ask may indicate missing side; spread then unavailable. Optional day/minute OHLC and change fields are checked when supplied. Numeric record counts are not all-checks-passed counts. Not a live feed."}

def inspect_market_records(kind,rows,frame="M5",as_of_ms=None,max_age_ms=30000):
    start=time.perf_counter()
    if kind=="bars":result=validate_bars(rows,frame)
    elif kind=="quotes":result=validate_quotes(rows,as_of_ms,max_age_ms)
    else:raise ValueError("Expected bars or quotes")
    result.update({"runtime_verified":False,"source":"caller_supplied_records","elapsed_ms":round((time.perf_counter()-start)*1000,3)})
    return result
