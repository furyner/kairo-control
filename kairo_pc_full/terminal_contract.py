"""Read-only inventory of existing KAIRO Terminal contracts; not a live API client."""
from __future__ import annotations
import ast,re,time,os
from pathlib import Path
from .v3 import terminal_status

ROOT=Path(os.environ.get("KAIRO_TERMINAL_ROOT", str(Path(__file__).resolve().parents[2]/"KAIRO_Terminal")))
ROUTES={"/health":"connection diagnostics","/search":"symbol search","/meta":"symbol metadata","/bars":"historical candles","/ticks":"chart ticks","/quotes":"quote batch"}
COMMANDS={
 "commands::history::get_daily_history":"history",
 "commands::history::get_minute_history":"history",
 "commands::history::get_second_history":"history",
 "commands::history::get_second_history_tail":"history",
 "commands::history::get_aggregates_before":"history",
 "commands::history::get_daily_history_before":"history",
 "commands::ticker::get_ticker_info":"symbol",
 "commands::ticker::get_symbol_session":"symbol",
 "commands::ticker::get_ticker_snapshot":"symbol",
 "commands::ticker::search_tickers":"symbol",
 "commands::meta::get_data_provider":"provider",
 "commands::meta::get_provider_capabilities":"provider",
 "dataset::read_dataset_index":"dataset",
 "app_update::app_build_info":"build",
 "market_read::market_read_enabled":"market_read",
 "market_read::market_read_ready":"market_read",
 "market_read::market_read_reply":"market_read",
}

def bridge_contract(source):
    tree=ast.parse(source)
    handler=next((n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="Handler"),None)
    method=next((n for n in handler.body if isinstance(n,ast.FunctionDef) and n.name=="do_GET"),None) if handler else None
    routes={}
    auth=False
    if method:
        for n in ast.walk(method):
            if isinstance(n,ast.Compare) and isinstance(n.left,ast.Attribute) and n.left.attr=="path":
                for v in n.comparators:
                    if isinstance(v,ast.Constant) and v.value in ROUTES:routes[v.value]=n.lineno
            if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=="get":
                if isinstance(n.func.value,ast.Attribute) and n.func.value.attr=="headers" and n.args and isinstance(n.args[0],ast.Constant) and n.args[0].value=="X-Kairo-Token":auth=True
    return {"routes":[{"path":r,"purpose":ROUTES[r],"line":routes[r]} for r in sorted(routes)],
            "token_header_check_detected":auth,
            "live_access":"not_tested"}

def tauri_contract(source):
    # Only allowlisted command names, not arbitrary source or sensitive command surfaces.
    return [{"command":n,"category":COMMANDS[n],"line":i}
            for i,l in enumerate(source.splitlines(),1)
            if (n:=l.strip().rstrip(",")) in COMMANDS]

def inspect_terminal():
    start=time.perf_counter()
    status=terminal_status()
    result={"project_exists":status["project_exists"],"dist_exists":status["dist_exists"],
            "matching_processes":status["processes"],"bridge_contract":None,"tauri_commands":[],
            "market_read_contract":{"path":"/v1/read","bind":"127.0.0.1","runtime_verified":False},
            "live_market_data":"not_available_via_this_tool","runtime_verified":False,"errors":[]}
    for relative,fn,key in [("mt5/kairo_mt5_service.py",bridge_contract,"bridge_contract"),("src-tauri/src/lib.rs",tauri_contract,"tauri_commands")]:
        p=ROOT/relative
        try:
            if p.stat().st_size>512000:raise ValueError("Source too large")
            result[key]=fn(p.read_text(encoding="utf-8-sig"))
        except (OSError,UnicodeError,SyntaxError,ValueError) as exc:
            result["errors"].append({"file":relative,"error":type(exc).__name__})
    result["elapsed_ms"]=round((time.perf_counter()-start)*1000,2)
    result["note"]="Source contract and process-name inventory only. No endpoint requests, credential access, terminal startup, market data, trading or settings changes. Presence in source is not proof of runtime availability."
    return result
