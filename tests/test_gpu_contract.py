"""GPU diagnostics contract with simulated CLI responses."""
import subprocess
from types import SimpleNamespace
import pytest
from kairo_pc_full import v3

@pytest.fixture(autouse=True)
def executable(monkeypatch):
    monkeypatch.setattr(v3.shutil,"which",lambda name:"fixture.exe")

def response(monkeypatch,stdout,code=0):
    monkeypatch.setattr(subprocess,"run",lambda *a,**kw:SimpleNamespace(returncode=code,stdout=stdout))
    return v3.gpu()

@pytest.mark.parametrize("text",["","GPU, 10, 3","GPU, nan, 0, 10, 45",
    "GPU, 101, 0, 10, 45","GPU, 5, 11, 10, 45","GPU, 5, 0, 0, 45",
    "GPU, 5, 0, 10, inf","GPU, 5, 0, 10, 151",'"unterminated',
    "GPU, 5, 0, 10, 45\n"*65,"x"*65537])
def test_malformed_gpu_unavailable(monkeypatch,text):
    r=response(monkeypatch,text)
    assert r["available"] is False and r["rows"]==[] and r["reason"]

def test_gpu_csv_quoted_name_and_decimal_temperature(monkeypatch):
    r=response(monkeypatch,'"Fixture, GPU", 10, 20, 100, 45.50')
    assert r["available"] is True
    assert r["rows"]==[["Fixture, GPU","10","20","100","45.50"]]

def test_gpu_unsupported_metric_not_zero(monkeypatch):
    r=response(monkeypatch,"GPU, [Not Supported], N/A, 100, [N/A]")
    assert r["available"] is True
    assert r["rows"][0][1:]==["[Not Supported]","N/A","100","[N/A]"]

def test_gpu_timeout_and_explicit_next_call_recovery(monkeypatch):
    def timeout(*a,**kw):raise subprocess.TimeoutExpired("fixture",5)
    monkeypatch.setattr(subprocess,"run",timeout)
    r=v3.gpu()
    assert r["available"] is False and r["reason"]=="GPU query timed out"
    assert response(monkeypatch,"GPU, 10, 20, 100, 45")["available"] is True

def test_gpu_nonzero_exit_not_success(monkeypatch):
    r=response(monkeypatch,"GPU, 10, 20, 100, 45",code=1)
    assert r["available"] is False and r["rows"]==[]

def test_gpu_launch_error(monkeypatch):
    def fail(*a,**kw):raise OSError("fixture")
    monkeypatch.setattr(subprocess,"run",fail)
    assert v3.gpu()["available"] is False

def test_gpu_absent(monkeypatch):
    monkeypatch.setattr(v3.shutil,"which",lambda name:None)
    assert v3.gpu()["available"] is False
