"""MCP surface of pc_dep_graph: registration, contract, bounds, no side effects."""
import asyncio
import json

import pytest

from kairo_pc_dep_tools import DEP_TOOLS, pc_dep_graph
from kairo_pc_v3_tools import OBSERVE, READ, V3_TOOLS, profile_tools


def _write(root, name, text):
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_registered_exactly_once():
    assert DEP_TOOLS == (pc_dep_graph,)
    assert sum(f.__name__ == "pc_dep_graph" for f in V3_TOOLS) == 1


@pytest.mark.parametrize("level,present", [("full", True), ("read", True), ("observe", False), ("off", False)])
def test_profile_membership(level, present):
    names = {f.__name__ for f in profile_tools(V3_TOOLS, level)}
    assert ("pc_dep_graph" in names) is present


def test_declared_read_only_but_audit_logged():
    from kairo_pc_addon import READ_ONLY_PC_TOOLS
    assert "pc_dep_graph" in READ
    assert "pc_dep_graph" not in OBSERVE
    # The audit log is written, so it stays out of the no-side-effect set.
    assert "pc_dep_graph" not in READ_ONLY_PC_TOOLS


def test_mcp_schema_exposes_tool(monkeypatch):
    monkeypatch.setenv("KAIRO_PC_PROFILE", "full")
    monkeypatch.setenv("KAIRO_FULL_ACCESS", "I_ACCEPT_FULL_PC_ACCESS")
    monkeypatch.setenv("KAIRO_PC_TOOLS_ENABLED", "1")
    import server
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    tool = tools["pc_dep_graph"]
    assert tool.inputSchema["required"] == ["root"]
    props = tool.inputSchema["properties"]
    assert props["limit"]["type"] == "integer"
    assert props["max_files"]["type"] == "integer"
    assert props["target"]["type"] == "string"
    assert "read-only" in tool.description.lower()


def test_rejects_relative_root():
    with pytest.raises(ValueError, match="Absolute"):
        pc_dep_graph("relative/dir")


def test_rejects_missing_root(tmp_path):
    with pytest.raises(ValueError, match="does not exist"):
        pc_dep_graph(str(tmp_path / "missing"))


@pytest.mark.parametrize("limit", [0, 301, True])
def test_rejects_bad_limit(tmp_path, limit):
    with pytest.raises(ValueError, match="Invalid limit"):
        pc_dep_graph(str(tmp_path), limit=limit)


@pytest.mark.parametrize("max_files", [0, 10001])
def test_rejects_bad_max_files(tmp_path, max_files):
    with pytest.raises(ValueError, match="Invalid max_files"):
        pc_dep_graph(str(tmp_path), max_files=max_files)


def test_rejects_bad_target_type(tmp_path):
    with pytest.raises(ValueError, match="Invalid target"):
        pc_dep_graph(str(tmp_path), target=5)


def test_builds_graph_without_side_effects(tmp_path):
    _write(tmp_path, "src/a.ts", 'import { b } from "./b";\nexport const a = b;\n')
    _write(tmp_path, "src/b.ts", "export const b = 1;\n")
    _write(tmp_path, "src/c.ts", "export const c = 2;\n")
    before = sorted(p.as_posix() for p in tmp_path.rglob("*"))
    r = pc_dep_graph(str(tmp_path), "src/a.ts", limit=10, max_files=100)
    assert r["nodes"] == 3 and r["edges"] == 1
    assert r["target_dependencies"]["direct"] == ["src/b.ts"]
    assert r["target_dependents"]["direct_count"] == 0
    assert r["coverage_complete"] and not r["graph_partial"]
    assert r["cycle_components"] == 0
    assert before == sorted(p.as_posix() for p in tmp_path.rglob("*"))


def test_cycle_is_reported(tmp_path):
    _write(tmp_path, "x.ts", 'import "./y";\n')
    _write(tmp_path, "y.ts", 'import "./x";\n')
    r = pc_dep_graph(str(tmp_path), "x.ts")
    assert r["cycle_components"] == 1 and r["target_in_cycle"] is True


def test_file_budget_marks_partial(tmp_path):
    for i in range(4):
        _write(tmp_path, f"f{i}.ts", "export const x = 1;\n")
    r = pc_dep_graph(str(tmp_path), max_files=1)
    assert r["graph_partial"] and r["import_budget_exceeded"]


def test_output_is_json_serializable(tmp_path):
    _write(tmp_path, "a.ts", "export const a = 1;\n")
    json.dumps(pc_dep_graph(str(tmp_path)))