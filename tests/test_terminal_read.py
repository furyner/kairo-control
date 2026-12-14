import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kairo_pc_full import terminal_read
from kairo_pc_full.terminal_read import API, TerminalReadError, read_terminal


@pytest.fixture(autouse=True)
def no_real_saved_configuration(monkeypatch):
    monkeypatch.setattr(terminal_read, "saved_config", lambda: None)


TOKEN = "a" * 43
TIME = 1700000000


def candles(rows, **extra):
    return {"columns": ["time", "open", "high", "low", "close", "volume"],
            "loaded": len(rows), "closed": [True] * len(rows), "rows": rows, **extra}


@pytest.fixture
def service(monkeypatch):
    state = {"calls": [], "override": None, "api": API, "result_operation": None, "status": 200}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/v1/read"
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["calls"].append(data)
            if self.headers.get("Authorization") != "Bearer " + state.get("token", TOKEN):
                self.send_response(401)
                self.end_headers()
                return
            op = data["operation"]
            body = {"status": "ok", "symbol": "FIXTURE", "interval": "5",
                    "tabId": "tab-3", "paneId": 3, "mode": "live", "replayCutoff": None}
            if op in ("get_bars", "get_chart_data"):
                body.update(candles([[TIME, 100, 102, 99, 101, None]]))
                if op == "get_chart_data":
                    body.update(chart="Example")
            elif op == "get_chart":
                body.update(layout="single", focusedPane=0, panes=[{"symbol": "FIXTURE", "interval": "5"}])
            elif op == "get_quote":
                body.update(bid=100, ask=101, spread=1, quoteTime=TIME + .1)
            elif op == "get_indicators":
                body.update(indicators=[{"id": "ema", "name": "EMA", "inputs": {"length": 20}}], plots=[])
            elif op == "get_replay":
                body.update(active=False, time=None, availableBars=1)
            if state["override"] is not None:
                body.update(state["override"])
            response = json.dumps({"api": state["api"], "operation": state["result_operation"] or op, "data": body}).encode()
            if state.get("raw_response") is not None:
                response=state["raw_response"]
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)+state.get("length_delta",0)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("KAIRO_TERMINAL_READ_PORT", str(server.server_port))
    monkeypatch.setenv("KAIRO_TERMINAL_READ_TOKEN", TOKEN)
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_unconfigured(monkeypatch):
    monkeypatch.delenv("KAIRO_TERMINAL_READ_PORT", raising=False)
    monkeypatch.delenv("KAIRO_TERMINAL_READ_TOKEN", raising=False)
    assert read_terminal()["status"] == "not_configured"


@pytest.mark.parametrize("operation", ["get_chart", "get_bars", "get_chart_data", "get_quote", "get_indicators", "get_replay"])
def test_market_read_contract(service, operation):
    response = read_terminal(operation)
    assert response["status"] == "ok" and response["source"] == "terminal_market_read"
    assert [entry["operation"] for entry in service["calls"]] == [operation]
    assert TOKEN not in json.dumps(response)


@pytest.mark.parametrize("operation", ["set_symbol", "set_interval", "write_script", "add_drawing", "mt5_trade"])
def test_no_mutation_requests(service, operation):
    with pytest.raises(ValueError):
        read_terminal(operation)
    assert service["calls"] == []


@pytest.mark.parametrize("operation,limit", [
    ("get_bars", 5001), ("get_bars", 0), ("get_chart_data", 201), ("get_chart", 1), ("get_quote", True),
])
def test_limits(service, operation, limit):
    with pytest.raises(ValueError):
        read_terminal(operation, limit)
    assert service["calls"] == []


@pytest.mark.parametrize("key,value", [("api", "legacy"), ("result_operation", "get_bars"), ("status", 401), ("status", 429), ("status", 504)])
def test_http_and_identity_errors(service, key, value):
    service[key] = value
    with pytest.raises(TerminalReadError):
        read_terminal()


@pytest.mark.parametrize("override", [
    {"focusedPane": True}, {"focusedPane": 1}, {"panes": [{"symbol": "OTHER", "interval": "5"}]},
    {"lastPrice": float("inf")}, {"tabId": None}, {"replayCutoff": TIME}, {"status": []},
])
def test_malformed_chart(service, override):
    service["override"] = override
    with pytest.raises(TerminalReadError):
        read_terminal()


@pytest.mark.parametrize("rows", [
    [[TIME, "100", 102, 99, 101, None]],
    [[TIME, 100, 102, 99, True, 5]],
    [[TIME, 100, 102, 99, float("nan"), 5]],
    [[TIME, 100, 102, 99, float("inf"), 5]],
    [[TIME + .5, 100, 102, 99, 101, 5]],
    [[TIME, 100, 102, 99, 103, 5]],
    [[TIME, 100, 102, 99, 101, -1]],
    [[TIME, 100, 102, 99, 101, 5]] * 2,
    [[TIME + 300, 100, 102, 99, 101, 5], [TIME, 100, 102, 99, 101, 5]],
])
def test_malformed_ohlcv(service, rows):
    service["override"] = candles(rows)
    with pytest.raises(TerminalReadError):
        read_terminal("get_bars", 2)


def test_replay_cutoff_and_flags(service):
    service["override"] = {"mode": "replay", "replayCutoff": TIME}
    with pytest.raises(TerminalReadError):
        read_terminal("get_bars")
    service["override"]["replayCutoff"] += 300
    assert read_terminal("get_bars")["data"]["mode"] == "replay"
    service["override"]["closed"] = [False]
    with pytest.raises(TerminalReadError):
        read_terminal("get_bars")


@pytest.mark.parametrize("operation,extra", [
    ("get_quote", {"bid": 100, "ask": 101}),
    ("get_indicators", {"fractals": []}),
])
def test_replay_rejects_unverified_sources(service, operation, extra):
    service["override"] = {"mode": "replay", "replayCutoff": TIME + 300, **extra}
    with pytest.raises(TerminalReadError):
        read_terminal(operation)


@pytest.mark.parametrize("status", ["no_active_chart", "chart_loading", "invalid_market_data", "reply_too_large"])
def test_application_status(service, status):
    service["override"] = {"status": status}
    assert read_terminal()["status"] == status

def test_saved_configuration(monkeypatch):
    monkeypatch.delenv("KAIRO_TERMINAL_READ_PORT", raising=False)
    monkeypatch.delenv("KAIRO_TERMINAL_READ_TOKEN", raising=False)
    monkeypatch.setattr(terminal_read,"saved_config",lambda:("18765",TOKEN))
    assert terminal_read.config()==(18765,TOKEN)

def test_incomplete_explicit_configuration_does_not_fallback(monkeypatch):
    monkeypatch.setenv("KAIRO_TERMINAL_READ_PORT","18765")
    monkeypatch.delenv("KAIRO_TERMINAL_READ_TOKEN",raising=False)
    monkeypatch.setattr(terminal_read,"saved_config",lambda:("18765",TOKEN))
    with pytest.raises(TerminalReadError):
        terminal_read.config()

def test_invalid_saved_configuration(monkeypatch):
    monkeypatch.delenv("KAIRO_TERMINAL_READ_PORT",raising=False)
    monkeypatch.delenv("KAIRO_TERMINAL_READ_TOKEN",raising=False)
    monkeypatch.setattr(terminal_read,"saved_config",lambda:("18765","bad"))
    with pytest.raises(TerminalReadError):
        terminal_read.config()

def test_replay_chart_data_rejects_indicator_columns(service):
    service["override"] = {
        "mode":"replay", "replayCutoff": TIME + 300,
        "columns": ["time","open","high","low","close","volume","future_plot"],
        "rows": [[TIME,100,102,99,101,None,1000]],
    }
    with pytest.raises(TerminalReadError,match="Replay"):
        read_terminal("get_chart_data",1)

def test_replay_negative_available_bars(service):
    service["override"] = {"availableBars":-1}
    with pytest.raises(TerminalReadError,match="Replay"):
        read_terminal("get_replay")

def test_replay_chart_clock_matches_cutoff(service):
    service["override"] = {"mode":"replay","replayCutoff":TIME+300,"time":TIME+600}
    with pytest.raises(TerminalReadError,match="Replay"):
        read_terminal("get_chart")

def test_client_rotation_and_disabled_response(service,monkeypatch):
    assert read_terminal()["status"]=="ok"
    service["token"]="b"*43
    with pytest.raises(TerminalReadError,match="authorization rejected"):
        read_terminal()
    monkeypatch.setenv("KAIRO_TERMINAL_READ_TOKEN","b"*43)
    assert read_terminal()["status"]=="ok"
    service["status"]=503
    with pytest.raises(TerminalReadError,match="503"):
        read_terminal()
    service["status"]=200
    assert read_terminal()["status"]=="ok"

def test_client_listener_unavailable(monkeypatch):
    import socket
    with socket.socket() as closed:
        closed.bind(("127.0.0.1",0))
        # Bound but deliberately not listening, so no unrelated service can use this port.
        monkeypatch.setenv("KAIRO_TERMINAL_READ_PORT",str(closed.getsockname()[1]))
        monkeypatch.setenv("KAIRO_TERMINAL_READ_TOKEN",TOKEN)
        with pytest.raises(TerminalReadError,match="Terminal unavailable"):
            read_terminal()

def test_unavailable_live_quote_is_not_synthetic(service):
    service["override"] = {"bid":None,"ask":None,"spread":None,"quoteTime":None,
        "tradeTime":None,"receivedTime":None,"connection":"unknown","freshness":"unknown"}
    d=read_terminal("get_quote")["data"]
    assert all(d[k] is None for k in ("bid","ask","spread","quoteTime","tradeTime","receivedTime"))
    assert d["connection"]=="unknown"


@pytest.mark.parametrize("operation,extra",[
 ("get_indicators", {"indicators":[],"fractals":[{"id":"f","time":TIME,"side":"other","price":100}]}),
 ("get_indicators", {"indicators":[],"fractals":[{"id":"f","time":TIME,"side":"low"}]}),
 ("get_indicators", {"indicators":[],"fractals":[{"id":"f","time":True,"side":"low","price":100}]}),
 ("get_indicators", {"indicators":[],"plots":[{"name":"EMA","value":"bad"}]}),
 ("get_quote", {"stale":"false"}),
 ("get_quote", {"stale":True,"freshness":"recent_receipt"}),
 ("get_replay", {"playing":True}),
 ("get_replay", {"playing":"false"}),
])
def test_read_contract_rejects_invalid_diagnostic_fields(service,operation,extra):
    service["override"]=extra
    with pytest.raises(TerminalReadError):
        read_terminal(operation)

@pytest.mark.parametrize("operation,extra",[
 ("get_quote", {"stale":True,"freshness":"stale"}),
 ("get_quote", {"stale":False,"freshness":"recent_receipt"}),
 ("get_quote", {"stale":None,"freshness":"unknown"}),
 ("get_indicators", {"fractals":[{"id":"f","time":TIME,"side":"low","price":100}],"plots":[{"name":"EMA","value":None}]}),
 ("get_replay", {"playing":False}),
])
def test_read_contract_accepts_valid_diagnostic_fields(service,operation,extra):
    service["override"]=extra
    assert read_terminal(operation)["status"]=="ok"


@pytest.mark.parametrize("operation,extra",[
 ("get_quote",{"stale":True,"freshness":"stale","connection":"receiving"}),
 ("get_quote",{"stale":None,"freshness":"unknown","connection":"receiving"}),
 ("get_quote",{"tickSize":-1}),
 ("get_quote",{"digits":-1}),
 ("get_quote",{"digits":True}),
 ("get_quote",{"marketState":"fake"}),
 ("get_chart",{"visibleRange":{"from":10,"to":1}}),
 ("get_chart",{"visibleRange":{"from":True,"to":10}}),
 ("get_chart",{"mode":"replay","replayCutoff":TIME,"time":TIME,"visibleRange":{"from":TIME-300,"to":TIME+1}}),
 ("get_replay",{"availableBars":0,"lastBarTime":TIME}),
 ("get_replay",{"availableBars":1,"lastBarTime":None}),
 ("get_replay",{"direction":"forward"}),
 ("get_replay",{"mode":"replay","replayCutoff":TIME,"time":TIME,"active":True,"lastBarTime":TIME}),
])
def test_inconsistent_market_state_rejected(service,operation,extra):
    service["override"]=extra
    with pytest.raises(TerminalReadError):read_terminal(operation)

@pytest.mark.parametrize("operation,extra",[
 ("get_quote",{"connection":"receiving","stale":False,"freshness":"recent_receipt","digits":5,"tickSize":.00001,"marketState":"open"}),
 ("get_quote",{"connection":"unknown","stale":True,"freshness":"stale","marketState":"closed"}),
 ("get_chart",{"visibleRange":{"from":TIME-300,"to":TIME},"marketState":"holiday"}),
 ("get_replay",{"availableBars":0,"lastBarTime":None,"direction":None}),
 ("get_replay",{"mode":"replay","replayCutoff":TIME,"time":TIME,"active":True,"lastBarTime":TIME-300,"direction":"backward"}),
])
def test_consistent_market_state_accepted(service,operation,extra):
    service["override"]=extra
    assert read_terminal(operation)["status"]=="ok"

def test_incomplete_response_rejected_and_next_read_recovers(service):
    service["length_delta"]=7
    with pytest.raises(TerminalReadError,match="Incomplete Terminal response"):
        read_terminal()
    assert len(service["calls"])==1
    service["length_delta"]=0
    assert read_terminal()["status"]=="ok"
    assert len(service["calls"])==2


@pytest.mark.parametrize("status",[502,503,504])
def test_read_failure_no_hidden_retry_then_recovers(service,status):
    service["status"]=status
    with pytest.raises(TerminalReadError):
        read_terminal("get_quote")
    assert len(service["calls"])==1
    service["status"]=200
    assert read_terminal("get_quote")["status"]=="ok"
    assert len(service["calls"])==2

@pytest.mark.parametrize("status",["chart_loading","no_active_chart","chart_read_failed"])
def test_nonready_status_remains_nonready_until_next_read(service,status):
    service["override"]={"status":status}
    assert read_terminal()["status"]==status
    service["override"]=None
    assert read_terminal()["status"]=="ok"
    assert len(service["calls"])==2

@pytest.mark.parametrize("payload",[
    b'{"api":"bad","api":"kairo-market-read-v1","operation":"get_chart","data":{"status":"chart_loading"}}',
    b'{"api":"kairo-market-read-v1","operation":"get_chart","data":{"status":"chart_read_failed","status":"chart_loading"}}',
])
def test_duplicate_json_fields_rejected(service,payload):
    service["raw_response"]=payload
    with pytest.raises(TerminalReadError,match="Invalid Terminal JSON response"):
        read_terminal()
    assert len(service["calls"])==1
    service["raw_response"]=None
    assert read_terminal()["status"]=="ok"
