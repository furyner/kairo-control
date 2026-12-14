import pytest
from kairo_pc_full.market_validation import inspect_market_records,validate_bars,validate_quotes

def bar(t,**over):
    return {"time":t,"open":100,"high":102,"low":99,"close":101,"volume":5,**over}

def quote(**over):
    return {"symbol":"TEST","bid":100,"ask":100.25,"price":100,"timeMs":1700000000000,"volume":1,**over}

def test_valid_bars():
    r=validate_bars([bar(1700000000),bar(1700000300)],"M5")
    assert r["issues"]=={} and r["valid_numeric_ohlc_records"]==2

def test_quality():
    t=1700000000
    r=validate_bars([bar(t),bar(t),bar(t-300),bar(t+900),bar(t+1200,high=98),bar(t+1500,volume=-1)],"M5")
    assert r["issues"]=={"duplicate_time":1,"out_of_order":1,"interval_gap":1,"invalid_ohlc":1,"negative_volume":1}

@pytest.mark.parametrize("bad",[float("nan"),float("inf"),True,"100",None])
def test_invalid_number(bad):
    assert validate_bars([bar(1700000000,close=bad)],"M1")["issues"]=={"invalid_record":1}

def test_time_units():
    assert validate_bars([bar(1700000000000)],"M1")["issues"]=={"invalid_time_seconds":1}

def test_monthly():
    assert validate_bars([bar(1700000000),bar(1703000000)],"MN1")["issues"]=={}

def test_quotes():
    r=validate_quotes([quote()],1700000001000)
    assert r["quotes"][0]["spread_price"]==0.25 and r["quotes"][0]["age_ms"]==1000 and r["issues"]=={}

def test_bad_quotes():
    r=validate_quotes([quote(bid=0),quote(symbol="B",ask=99),quote(symbol="C",timeMs=1700000100000),quote(symbol="D",timeMs=1699999900000)],1700000001000)
    assert r["issues"]=={"missing_quote_side":1,"crossed_quote":1,"future_timestamp":1,"stale_timestamp":1}
    assert r["quotes"][0]["spread_price"] is None and r["quotes"][1]["spread_price"] is None

def test_duplicate_quote():
    assert validate_quotes([quote(),quote()],1700000001000)["issues"]=={"duplicate_symbol":1}

def test_explicit_reference():
    with pytest.raises(ValueError):validate_quotes([],None)

def test_limits():
    with pytest.raises(ValueError):validate_bars([{}]*10001,"M5")
    with pytest.raises(ValueError):validate_quotes([{}]*1001,1700000000000)

def test_empty_and_provenance():
    r=inspect_market_records("bars",[])
    assert r["records"]==0 and not r["runtime_verified"] and r["source"]=="caller_supplied_records"

def test_truncation():
    r=validate_bars([{}]*51,"M1")
    assert r["issues"]["invalid_record"]==51 and len(r["examples"])==50 and r["examples_truncated"]
