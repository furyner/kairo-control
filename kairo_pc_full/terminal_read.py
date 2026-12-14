"""Client for KAIRO Terminal's owner-enabled loopback market-data API."""
from __future__ import annotations

import http.client
import json
import math
import os
import re
import time

API = "kairo-market-read-v1"
MAX_REPLY = 2_000_000
ALLOWED = {"get_chart": 0, "get_bars": 5000, "get_chart_data": 200,
           "get_quote": 0, "get_indicators": 0, "get_replay": 0}
BAR_COLUMNS = ["time", "open", "high", "low", "close", "volume"]
READ_STATUSES = {"no_active_chart", "chart_loading", "invalid_market_data", "chart_read_failed", "reply_too_large"}


class TerminalReadError(RuntimeError):
    pass


def reject_constant(value):
    raise ValueError("Non-standard JSON number")


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON property")
        result[key]=value
    return result


def finite_or_null(value):
    if value is None:
        return True
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except (ValueError, OverflowError):
        return False


def valid_timestamp(value):
    return type(value) is int and 0 <= value <= 253402300799


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def saved_config():
    """Read only the dedicated owner-created market-read credential, never enumerate secrets."""
    if os.name != "nt":
        return None
    import win32cred
    import pywintypes
    try:
        entry = win32cred.CredRead("KAIRO.Control.MarketRead.v1", win32cred.CRED_TYPE_GENERIC, 0)
    except pywintypes.error as exc:
        if exc.winerror == 1168:
            return None
        raise TerminalReadError("Local market-read credential unavailable") from None
    try:
        raw, token = entry["CredentialBlob"].decode("ascii").split(":", 1)
    except (KeyError, UnicodeError, ValueError, AttributeError):
        raise TerminalReadError("Invalid saved local client configuration") from None
    return raw, token


def config():
    token = os.environ.get("KAIRO_TERMINAL_READ_TOKEN")
    raw = os.environ.get("KAIRO_TERMINAL_READ_PORT")
    if token is None and raw is None:
        saved = saved_config()
        if saved is None:
            return None
        raw, token = saved
    if not raw or not raw.isascii() or not raw.isdecimal() or len(raw) > 5 or not 1 <= int(raw) <= 65535:
        raise TerminalReadError("Invalid local client configuration")
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise TerminalReadError("Invalid local client configuration")
    return int(raw), token


def request(port, token, operation, params):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2.5)
    try:
        data = json.dumps({"operation": operation, **params})
        connection.request("POST", "/v1/read", data, {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        response = connection.getresponse()
        if response.status in (401, 403):
            raise TerminalReadError("Terminal authorization rejected")
        if response.status != 200:
            raise TerminalReadError("Terminal HTTP status " + str(response.status))
        if response.getheader("Content-Type", "").split(";", 1)[0] != "application/json":
            raise TerminalReadError("Unexpected Terminal response content type")
        declared_length = response.getheader("Content-Length")
        if declared_length is not None:
            if not declared_length.isascii() or not declared_length.isdecimal() or len(declared_length) > 10:
                raise TerminalReadError("Invalid Terminal response length")
            declared_length = int(declared_length)
            if declared_length > MAX_REPLY:
                raise TerminalReadError("Terminal reply exceeds size limit")
        raw = response.read(MAX_REPLY + 1)
        if declared_length is not None and len(raw) != declared_length:
            raise TerminalReadError("Incomplete Terminal response")
        if len(raw) > MAX_REPLY:
            raise TerminalReadError("Terminal reply exceeds size limit")
        try:
            envelope = json.loads(raw, parse_constant=reject_constant, object_pairs_hook=unique_object)
        except (ValueError, UnicodeError, RecursionError):
            raise TerminalReadError("Invalid Terminal JSON response") from None
        if not isinstance(envelope, dict) or envelope.get("api") != API or envelope.get("operation") != operation:
            raise TerminalReadError("Terminal response identity mismatch")
        return envelope.get("data")
    except (OSError, http.client.HTTPException):
        raise TerminalReadError("Terminal unavailable, API disabled or request timed out") from None
    finally:
        connection.close()


def validate_chart(body):
    panes, focused = body.get("panes"), body.get("focusedPane")
    if not nonblank(body.get("layout")) or not isinstance(panes, list) or type(focused) is not int or not 0 <= focused < len(panes):
        raise TerminalReadError("Malformed chart layout or focused pane")
    if any(not isinstance(p, dict) or not nonblank(p.get("symbol")) or not nonblank(p.get("interval")) for p in panes):
        raise TerminalReadError("Malformed chart pane")
    if panes[focused]["symbol"] != body["symbol"] or panes[focused]["interval"] != body["interval"]:
        raise TerminalReadError("Focused chart metadata mismatch")
    timestamp = body.get("time")
    if timestamp is not None and not valid_timestamp(timestamp) or not finite_or_null(body.get("lastPrice")):
        raise TerminalReadError("Malformed chart price or timestamp")
    if body["mode"] == "replay" and timestamp != body["replayCutoff"]:
        raise TerminalReadError("Replay chart clock differs from cutoff")
    visible = body.get("visibleRange")
    if visible is not None:
        if (not isinstance(visible, dict) or any(visible.get(k) is None or not finite_or_null(visible[k]) for k in ("from", "to"))
                or visible["from"] > visible["to"]
                or (body["mode"] == "replay" and visible["to"] > body["replayCutoff"])):
            raise TerminalReadError("Invalid visible chart range")


def validate_rows(body, operation, limit, cutoff):
    rows, columns, closed = body.get("rows"), body.get("columns"), body.get("closed")
    if (not isinstance(rows, list) or len(rows) > limit or not isinstance(columns, list)
            or columns[:6] != BAR_COLUMNS or len(columns) > 70
            or any(not nonblank(c) for c in columns)
            or not isinstance(closed, list) or len(closed) != len(rows)
            or any(type(c) is not bool for c in closed) or False in closed[:-1]):
        raise TerminalReadError("Unexpected chart columns, rows or completion flags")
    if cutoff is not None and columns != BAR_COLUMNS:
        raise TerminalReadError("Unverified indicator columns in Replay payload")
    if operation == "get_bars":
        loaded = body.get("loaded")
        if columns != BAR_COLUMNS or type(loaded) is not int or loaded < len(rows):
            raise TerminalReadError("Unexpected candle metadata")
    elif not nonblank(body.get("chart")):
        raise TerminalReadError("Unexpected chart data title")
    previous = -1
    for row, complete in zip(rows, closed):
        if (not isinstance(row, list) or len(row) != len(columns) or not valid_timestamp(row[0])
                or any(not finite_or_null(v) for v in row[1:]) or None in row[1:5]):
            raise TerminalReadError("Malformed chart data row")
        timestamp, opening, high, low, closing, volume = row[:6]
        if timestamp <= previous or high < max(opening, closing) or low > min(opening, closing) or (volume is not None and volume < 0):
            raise TerminalReadError("Invalid OHLCV or chart order")
        if cutoff is not None and (not complete or timestamp >= cutoff):
            raise TerminalReadError("Replay data exceeds permitted cutoff")
        previous = timestamp


def validate_quote(body):
    for field in ("bid", "ask", "last", "spread", "tickSize"):
        if not finite_or_null(body.get(field)):
            raise TerminalReadError("Invalid numerical quote field")
    for field in ("quoteTime", "tradeTime", "receivedTime"):
        value = body.get(field)
        if value is not None and (not finite_or_null(value) or not 0 <= value <= 253402300799):
            raise TerminalReadError("Invalid quote time")
    stale = body.get("stale")
    if stale is not None and type(stale) is not bool:
        raise TerminalReadError("Invalid quote freshness flag")
    if "freshness" in body:
        expected = ("historical" if body["mode"] == "replay" else
                    "unknown" if stale is None else "stale" if stale else "recent_receipt")
        if body["freshness"] != expected or (body["mode"] == "replay" and stale is not None):
            raise TerminalReadError("Inconsistent quote freshness")
    if body["mode"] == "replay" and stale is not None:
        raise TerminalReadError("Replay quote cannot have a live freshness flag")
    if "connection" in body:
        expected_connection = ("replay" if body["mode"] == "replay" else
                               "receiving" if stale is False else "unknown")
        if body["connection"] != expected_connection:
            raise TerminalReadError("Inconsistent quote connection")
    tick_size, digits = body.get("tickSize"), body.get("digits")
    if (tick_size is not None and tick_size <= 0) or (digits is not None and (type(digits) is not int or digits < 0)):
        raise TerminalReadError("Invalid quote precision")
    bid, ask, spread = (body.get(k) for k in ("bid", "ask", "spread"))
    if any(v is not None for v in (bid, ask, spread)):
        if None in (bid, ask, spread) or bid <= 0 or ask < bid or not math.isclose(ask - bid, spread, abs_tol=1e-12):
            raise TerminalReadError("Invalid bid/ask or spread")
    if body["mode"] == "replay" and any(body.get(field) is not None for field in ("bid", "ask", "quoteTime", "tradeTime", "receivedTime")):
        raise TerminalReadError("Live quote fields in Replay payload")


def validate_indicators(body):
    indicators = body.get("indicators")
    if (not isinstance(indicators, list) or len(indicators) > 64
            or any(not isinstance(row, dict) or not nonblank(row.get("id")) or not nonblank(row.get("name"))
                   or not isinstance(row.get("inputs"), dict) or len(row["inputs"]) > 64 for row in indicators)):
        raise TerminalReadError("Invalid indicator metadata")
    if body["mode"] == "replay" and (body.get("plots") is not None or body.get("fractals") is not None):
        raise TerminalReadError("Unverified plot values in Replay payload")
    for field, maximum in (("plots", 64), ("fractals", 200)):
        values = body.get(field)
        if values is not None and (not isinstance(values, list) or len(values) > maximum
                                   or any(not isinstance(row, dict) for row in values)):
            raise TerminalReadError("Invalid indicator values")
        for row in values or []:
            if field == "fractals":
                if (not nonblank(row.get("id")) or row.get("side") not in ("high", "low")
                        or not valid_timestamp(row.get("time")) or row.get("price") is None
                        or not finite_or_null(row.get("price"))):
                    raise TerminalReadError("Invalid fractal marker")
            elif (not isinstance(row.get("name"), str) or "value" not in row
                  or not finite_or_null(row["value"])):
                raise TerminalReadError("Invalid plot value")


def validate(body, operation, limit):
    if not isinstance(body, dict):
        raise TerminalReadError("Invalid Terminal data")
    if isinstance(body.get("status"), str) and body["status"] in READ_STATUSES:
        return body["status"]
    if (body.get("status") != "ok" or not nonblank(body.get("symbol")) or not nonblank(body.get("interval"))
            or not nonblank(body.get("tabId")) or type(body.get("paneId")) is not int):
        raise TerminalReadError("Incomplete chart identity")
    mode, cutoff = body.get("mode"), body.get("replayCutoff")
    if mode not in ("live", "replay") or (mode == "live" and cutoff is not None) or (mode == "replay" and not valid_timestamp(cutoff)):
        raise TerminalReadError("Invalid market data clock")
    if operation in ("get_chart", "get_quote") and "marketState" in body and body["marketState"] not in ("open", "pre", "post", "closed", "holiday", "unknown"):
        raise TerminalReadError("Invalid market state")
    if operation == "get_chart":
        validate_chart(body)
    elif operation in ("get_bars", "get_chart_data"):
        validate_rows(body, operation, limit, cutoff)
    elif operation == "get_quote":
        validate_quote(body)
    elif operation == "get_indicators":
        validate_indicators(body)
    elif (body.get("active") is not (mode == "replay") or body.get("time") != cutoff
          or type(body.get("availableBars")) is not int or body["availableBars"] < 0
          or ("playing" in body and (type(body["playing"]) is not bool
                                    or (mode == "live" and body["playing"])))):
        raise TerminalReadError("Invalid Replay state")
    if operation == "get_replay":
        last_bar = body.get("lastBarTime")
        if "lastBarTime" in body and (
                (last_bar is None) != (body["availableBars"] == 0)
                or (last_bar is not None and (not valid_timestamp(last_bar)
                    or (cutoff is not None and last_bar >= cutoff)))):
            raise TerminalReadError("Inconsistent Replay last bar")
        if "direction" in body and (body["direction"] not in ("forward", "backward") if mode == "replay" else body["direction"] is not None):
            raise TerminalReadError("Invalid Replay direction")
    return "ok"


def read_terminal(operation="get_chart", limit=None):
    if operation not in ALLOWED:
        raise ValueError("Unsupported read operation")
    maximum = ALLOWED[operation]
    if maximum:
        limit = 100 if limit is None else limit
        if type(limit) is not int or not 1 <= limit <= maximum:
            raise ValueError("Limit outside allowed range")
    elif limit is not None:
        raise ValueError("Operation does not accept a limit")
    cfg = config()
    if cfg is None:
        return {"status": "not_configured", "runtime_verified": False,
                "note": "Configure the dedicated local Terminal read port and token."}
    start = time.perf_counter()
    data = request(*cfg, operation, {} if limit is None else {"limit": limit})
    status = validate(data, operation, limit)
    return {"status": status, "source": "terminal_market_read", "operation": operation, "data": data,
            "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)}
