import pytest
from kairo_pc_full.market_validation import validate_bars,validate_quotes
from tests.test_market_validation import bar,quote

def test_nested_invalid():
    r=validate_quotes([quote(day=bar(1700000000,high=98,volume=-1),minute="bad",change=float("nan"),price=99)],1700000000000)
    assert r["issues"]=={"price_bid_mismatch":1,"invalid_change":1,"day_invalid_ohlc":1,"day_negative_volume":1,"minute_invalid_record":1}

def test_complete_valid_quote():
    r=validate_quotes([quote(day=bar(1700000000),minute=bar(1700000000),change=0.5,changePercent=0.5)],1700000001000)
    assert not r["issues"]

def test_optional_nulls():
    assert not validate_quotes([quote(day=None,minute=None)],1700000000000)["issues"]

def test_fallback_price():
    r=validate_quotes([quote(bid=0,price=100.25)],1700000000000)
    assert r["issues"]=={"missing_quote_side":1}

def test_change_percent_invalid():
    assert validate_quotes([quote(changePercent=True)],1700000000000)["issues"]=={"invalid_changePercent":1}

def test_short_m5_interval():
    r=validate_bars([bar(1700000000),bar(1700000060)],"M5")
    assert r["issues"]=={"short_interval":1}

@pytest.mark.parametrize("frame",["D1","W1","MN1"])
def test_calendar_period_not_short(frame):
    assert "short_interval" not in validate_bars([bar(1700000000),bar(1700003600)],frame)["issues"]

def test_duplicates_not_short():
    assert validate_bars([bar(1700000000),bar(1700000000)],"M5")["issues"]=={"duplicate_time":1}


@pytest.mark.parametrize("symbol",[" ","\t\n",""])
def test_blank_symbol(symbol):
    r=validate_quotes([quote(symbol=symbol)],1700000000000)
    assert r["issues"]=={"invalid_record":1}
    assert r["valid_numeric_records"]==0

@pytest.mark.parametrize("nested",[{}, "bad", bar(-1,high=98,volume=-1),bar(1700000000),bar(1700000000,open=float("nan"))])
def test_nested_record_parity(nested):
    expected={"day_"+k:v for k,v in validate_bars([nested],"D1")["issues"].items()}
    assert validate_quotes([quote(day=nested)],1700000000000)["issues"]==expected


@pytest.mark.parametrize("field",["time","open","high","low","close","volume"])
def test_bulk_rejects_missing_fields_without_losing_later_records(field):
    bad=bar(1700000000)
    del bad[field]
    r=validate_bars([bad,bar(1700000300)],"M5")
    assert r["issues"]=={"invalid_record":1}
    assert r["valid_numeric_ohlc_records"]==1
    assert r["first_time"]==r["last_time"]==1700000300
