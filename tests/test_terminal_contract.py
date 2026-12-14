from kairo_pc_full.terminal_contract import bridge_contract,tauri_contract,inspect_terminal
def test_contract():
    s='''class Handler:
    def do_GET(self):
        if self.headers.get("X-Kairo-Token") != TOKEN:
            return
        if parsed.path == "/health": pass
        elif parsed.path == "/bars": pass
        elif parsed.path == "/other": pass
'''
    r=bridge_contract(s)
    assert r["token_header_check_detected"] and r["live_access"]=="not_tested"
    assert {x["path"] for x in r["routes"]}=={"/bars","/health"}
def test_missing_handler():
    r=bridge_contract("x=1")
    assert r["routes"]==[] and not r["token_header_check_detected"]
def test_tauri_allowlist():
    rows=tauri_contract("commands::history::get_daily_history,\nmt5_trade::mt5_trade,\ncommunity::community_token_get,")
    assert len(rows)==1 and rows[0]["category"]=="history"
def test_no_live_claim():
    r=inspect_terminal()
    assert not r["runtime_verified"] and r["live_market_data"]=="not_available_via_this_tool"
