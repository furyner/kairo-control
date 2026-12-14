"""V4.0B surface and frame audit: validation, settle provenance, classification."""
import pytest
from PIL import Image

from kairo_pc_full import action_v4 as a
from kairo_pc_v3_tools import OBSERVE, READ, V3_TOOLS, profile_tools

META = {"snapshot_id": "s", "scope": "active", "consistent_window": True,
        "foreground": {"handle": 1, "pid": 2, "rect": [0, 0, 10, 10], "dpi": 96,
                       "title": "T", "minimized": False},
        "virtual_bounds": [0, 0, 10, 10], "monitors": [{"left": 0, "top": 0, "right": 10, "bottom": 10}],
        "capture_rect": [0, 0, 10, 10], "uia": {"elements": []}}


@pytest.mark.parametrize("steps", [
    [],
    [{"action": "shell", "command": "bad"}],
    [{"action": "click_pixel", "x": 1, "y": 2}],
    [{"action": "type_text", "element_id": 0, "text": "x"}],
    [{"action": "type_text", "element_id": 1, "text": "x\n"}],
    [{"action": "wait_present", "name": "x", "automation_id": "x"}],
    [{"action": "wait_present", "name": "x", "timeout_ms": 0}],
    [{"action": "wait_present", "name": "x", "timeout_ms": 5000}] * 4,
    [{"action": "wait_present", "name": "x", "extra": 1}],
    [{"action": "click_pixel", "x": True, "y": 1}, {"action": "wait_present", "name": "x"}],
    [{"action": "wait_present"}],
])
def test_reject_invalid(steps):
    with pytest.raises(ValueError):
        a.validate(steps)


def test_accepts_valid_sequence():
    a.validate([{"action": "click_pixel", "x": 5, "y": 6},
                {"action": "wait_present", "name": "Done", "timeout_ms": 500}])
    a.validate([{"action": "click_pixel", "x": 1, "y": 2},
                {"action": "wait_present", "automation_id": "a", "control_type": "Button"}])
    a.validate([{"action": "invoke_element", "element_id": 3},
                {"action": "wait_absent", "automation_id": "a"}])


def test_cache_limit_and_expiry(monkeypatch):
    a.CACHE.clear()
    im = Image.new("RGB", (2, 2))
    for i in range(4):
        a.remember({"snapshot_id": str(i), "consistent_window": True}, im, settled=False)
    assert len(a.CACHE) == 3
    with pytest.raises(ValueError):
        a.lookup("0")
    monkeypatch.setattr(a, "TTL", -1)
    with pytest.raises(ValueError):
        a.lookup("3")
    a.CACHE.clear()


def test_inconsistent_snapshot_not_remembered():
    a.CACHE.clear()
    a.remember({"snapshot_id": "x", "consistent_window": False}, Image.new("RGB", (2, 2)))
    assert not a.CACHE


def test_window_guard():
    base = {"handle": 1, "pid": 2, "rect": [1, 2, 3, 4], "dpi": 96, "title": "A", "minimized": False}
    assert a._same_window(base, base)
    for k, v in [("handle", 3), ("pid", 3), ("rect", [2, 3, 4, 5]), ("dpi", 120), ("title", "B"), ("minimized", True)]:
        assert not a._same_window(base, {**base, k: v})


# --- frame provenance ---

def test_settled_without_geometry_is_not_accepted():
    im = Image.new("RGB", (2, 2))
    frame, settled, error = a._settled({"snapshot_id": "x"}, im)
    assert frame is im and settled is False and error == "no_geometry"


def test_settled_reports_grab_failure(monkeypatch):
    def boom(**kw):
        raise OSError("no desktop")
    monkeypatch.setattr("PIL.ImageGrab.grab", boom)
    frame, settled, error = a._settled({"capture_rect": [0, 0, 2, 2]}, Image.new("RGB", (2, 2)))
    assert settled is False and error == "settle_grab_failed"


def test_settled_reports_size_change(monkeypatch):
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda **kw: Image.new("RGB", (4, 4)))
    frame, settled, error = a._settled({"capture_rect": [0, 0, 2, 2]}, Image.new("RGB", (2, 2)))
    assert settled is False and error == "settle_size_changed"


def test_settled_reports_timeout(monkeypatch):
    import itertools
    seq = iter(range(10000))
    frames = itertools.cycle([Image.new("RGB", (2, 2), (1, 1, 1)),
                              Image.new("RGB", (2, 2), (2, 2, 2))])
    monkeypatch.setattr(a.time, "monotonic", lambda: next(seq) * 0.1)
    monkeypatch.setattr(a.time, "sleep", lambda s: None)
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda **kw: next(frames).copy())
    frame, settled, error = a._settled({"capture_rect": [0, 0, 2, 2]}, Image.new("RGB", (2, 2)))
    assert settled is False and error == "settle_timeout"


def test_settled_accepts_stable_frame(monkeypatch):
    im = Image.new("RGB", (2, 2), (9, 9, 9))
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda **kw: im.copy())
    frame, settled, error = a._settled({"capture_rect": [0, 0, 2, 2]}, im)
    assert settled is True and error is None


def test_remember_records_provenance(monkeypatch):
    a.CACHE.clear()
    im = Image.new("RGB", (2, 2))
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda **kw: im.copy())
    meta = dict(META, snapshot_id="prov")
    a.remember(meta, im)
    _, stored, _ = a.lookup("prov")
    assert stored["frame_after_uia"] is True
    assert stored["frame_settled"] is True
    assert stored["frame_error"] is None
    assert stored["frame_captured_utc"]
    a.CACHE.clear()


def test_remember_keeps_failed_settle_flag():
    a.CACHE.clear()
    meta = dict(META, snapshot_id="bad")
    a.remember(meta, Image.new("RGB", (2, 2)), settled=False, error="frame_grab_failed")
    _, stored, _ = a.lookup("bad")
    assert stored["frame_settled"] is False and stored["frame_error"] == "frame_grab_failed"
    a.CACHE.clear()


# --- execute classification ---

class Fake:
    def __init__(self, fail=False):
        self.fail = fail

    def invoke(self):
        if self.fail:
            raise RuntimeError("invoke failed")


def _prepare(monkeypatch, meta, steps, fake):
    a.CACHE.clear()
    a.CACHE["s"] = (a.time.monotonic(), meta, Image.new("RGB", (2, 2)))
    monkeypatch.setattr(a, "_guard", lambda m: None)
    monkeypatch.setattr(a, "_point", lambda m, x, y: None)
    monkeypatch.setattr(a, "_element", lambda m, i: (fake, {"rect": [0, 0, 10, 10], "type": "Button"}))
    monkeypatch.setattr(a, "_wait", lambda m, s: None)


def test_unsettled_frame_blocks_pixel_step(monkeypatch):
    meta = dict(META, frame_settled=False, frame_error="settle_timeout")
    _prepare(monkeypatch, meta, [], Fake())
    r = a.execute("s", [{"action": "click_pixel", "x": 1, "y": 1},
                        {"action": "wait_present", "name": "X"}])
    assert r["ok"] is False and r["outcome"] == "blocked"
    assert r["blocked_reason"] == "settle_timeout"
    assert r["not_run"] == 2 and r["results"] == []
    a.CACHE.clear()


def test_unsettled_frame_allows_element_step(monkeypatch):
    meta = dict(META, frame_settled=False, frame_error="settle_timeout")
    _prepare(monkeypatch, meta, [], Fake())
    r = a.execute("s", [{"action": "invoke_element", "element_id": 1},
                        {"action": "wait_present", "name": "X"}])
    assert r["ok"] is True and r["outcome"] == "verified"
    assert r["frame_settled"] is False
    a.CACHE.clear()


def test_sent_but_unverified_is_uncertain(monkeypatch):
    _prepare(monkeypatch, dict(META, frame_settled=True), [], Fake(fail=True))
    r = a.execute("s", [{"action": "invoke_element", "element_id": 1},
                        {"action": "wait_present", "name": "X"}])
    assert r["ok"] is False and r["outcome"] == "uncertain"
    assert r["results"][-1]["status"] == "uncertain"
    assert r["not_run"] == 1
    a.CACHE.clear()


def test_verified_requires_all_steps(monkeypatch):
    _prepare(monkeypatch, dict(META, frame_settled=True), [], Fake())
    r = a.execute("s", [{"action": "invoke_element", "element_id": 1},
                        {"action": "wait_present", "name": "X"}])
    assert r["ok"] is True and r["outcome"] == "verified" and r["not_run"] == 0
    a.CACHE.clear()


# --- registration ---

@pytest.mark.parametrize("level,present", [("full", True), ("read", False), ("observe", False), ("off", False)])
def test_profile_full_only(level, present):
    names = {f.__name__ for f in profile_tools(V3_TOOLS, level)}
    assert ("pc_action_sequence" in names) is present


def test_classification():
    assert "pc_action_sequence" not in READ
    assert "pc_action_sequence" not in OBSERVE


def test_registered_once():
    assert sum(f.__name__ == "pc_action_sequence" for f in V3_TOOLS) == 1


def test_mcp_schema(monkeypatch):
    import asyncio
    monkeypatch.setenv("KAIRO_PC_PROFILE", "full")
    monkeypatch.setenv("KAIRO_FULL_ACCESS", "I_ACCEPT_FULL_PC_ACCESS")
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED", "1")
    import server
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    tool = tools["pc_action_sequence"]
    assert tool.inputSchema["required"] == ["snapshot_id", "steps"]
    assert tool.inputSchema["properties"]["steps"]["type"] == "array"
    assert "FULL only" in tool.description

def test_settled_rejects_identical_late_frame(monkeypatch):
    im=Image.new("RGB",(2,2))
    clock=[0.0]
    def grab(**kw):
        clock[0]=0.8
        return im.copy()
    monkeypatch.setattr(a.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr("PIL.ImageGrab.grab",grab)
    _,ok,reason=a._settled({"capture_rect":[0,0,2,2]},im)
    assert not ok and reason=="settle_timeout"

# --- provenance contract on non-stored frames ---

def test_remember_inconsistent_publishes_reason():
    a.CACHE.clear()
    meta = {"snapshot_id": "i", "consistent_window": False}
    a.remember(meta, Image.new("RGB", (2, 2)))
    assert meta["frame_settled"] is False and meta["frame_action_usable"] is False
    assert meta["frame_error"] == "inconsistent_window"
    assert meta["frame_after_uia"] is True
    assert not a.CACHE


class Big:
    width = 4000
    height = 3000


def test_remember_too_large_publishes_reason():
    a.CACHE.clear()
    meta = {"snapshot_id": "b", "consistent_window": True}
    a.remember(meta, Big())
    assert meta["frame_error"] == "frame_too_large" and meta["frame_settled"] is False
    assert not a.CACHE


def test_blocked_result_carries_usable_flag(monkeypatch):
    meta = dict(META, frame_settled=False, frame_error="settle_timeout")
    _prepare(monkeypatch, meta, [], Fake())
    r = a.execute("s", [{"action": "click_pixel", "x": 1, "y": 1},
                        {"action": "wait_present", "name": "X"}])
    assert r["frame_action_usable"] is False and r["outcome"] == "blocked"
    assert r["frame_settled"] is False
    a.CACHE.clear()