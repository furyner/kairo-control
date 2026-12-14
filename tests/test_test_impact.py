import pytest
from kairo_pc_full.test_impact import select_test_candidates


def graph(paths, imports=(), partial=False):
    return {"graph_paths": paths, "graph_imports": [
        {"path": a, "module": b, "line": 1} for a,b in imports
    ], "graph_truncated": False, "partial": partial}


def test_transitive_and_changed_test():
    data = graph(["core.ts", "view.ts", "view.test.ts", "other.test.ts"],
                 [("view.ts","./core"), ("view.test.ts","./view")])
    r = select_test_candidates(data, ["core.ts","other.test.ts"],
        ["view.test.ts","other.test.ts"], inventory_complete=True)
    assert r["recommendation"] == "review_candidates"
    assert r["candidates"] == ["other.test.ts","view.test.ts"]


@pytest.mark.parametrize("data, changed, tests, complete, reason", [
    (graph(["a.ts"], partial=True), ["a.ts"], [], True, "partial_graph"),
    (graph(["a.ts"]), ["missing.ts"], [], True, "changed_path_missing"),
    (graph(["a.ts"]), ["a.ts"], ["missing.test.ts"], True, "tests_missing_from_graph"),
    (graph(["a.ts"]), ["a.ts"], [], False, "inventory_not_confirmed"),
    (graph(["a.ts"], [("a.ts","react")]), ["a.ts"], [], True, "nonrelative_imports_not_resolved"),
    (graph(["a.ts"], [("a.ts","./missing")]), ["a.ts"], [], True, "partial_graph"),
])
def test_fallback(data, changed, tests, complete, reason):
    r=select_test_candidates(data, changed, tests, inventory_complete=complete)
    assert r["recommendation"] == "run_all"
    assert reason in r["fallback_reasons"]


def test_bounded_dependents_fallback():
    tests=[f"t{i}.test.ts" for i in range(301)]
    data=graph(["a.ts",*tests], [(p,"./a") for p in tests])
    r=select_test_candidates(data,["a.ts"],tests,inventory_complete=True)
    assert r["recommendation"]=="run_all"
    assert "candidate_output_truncated" in r["fallback_reasons"]
    assert r["candidate_count"] == 301


def test_cycle_and_normalized_paths():
    data=graph(["src/a.ts","src/b.test.ts"],[
        ("src/a.ts","./b.test"),("src/b.test.ts","./a")])
    r=select_test_candidates(data,["src\\a.ts"],["src\\b.test.ts"],inventory_complete=True)
    assert r["candidates"]==["src/b.test.ts"]


@pytest.mark.parametrize("changed", [[], ["../outside.ts"], ["a.ts"]*33, "a.ts"])
def test_invalid_changed_paths(changed):
    with pytest.raises(ValueError):
        select_test_candidates(graph(["a.ts"]),changed,[])


def test_asset_change_selects_transitive_test():
    data=graph(["a.ts","a.test.ts"],[("a.ts","./lang.json"),("a.test.ts","./a")])
    data["asset_paths"]=["lang.json"]
    r=select_test_candidates(data,["lang.json"],["a.test.ts"],inventory_complete=True)
    assert r["candidates"]==["a.test.ts"] and r["recommendation"]=="review_candidates"


def test_many_dependents_small_candidate_set_is_exact():
    users=[f"u{i}.ts" for i in range(350)]
    data=graph(["a.ts",*users,"z.test.ts"],[(p,"./a") for p in users]+[("z.test.ts","./u349")])
    r=select_test_candidates(data,["a.ts"],["z.test.ts"],inventory_complete=True)
    assert r["candidate_count"]==1 and r["candidates"]==["z.test.ts"]
    assert r["recommendation"]=="review_candidates"


def test_multi_source_reverse_union_handles_cycle_asset_and_missing():
    data=graph(["a.ts","b.ts","c.ts","t1.test.ts","t2.test.ts","other.test.ts"],[
        ("a.ts","./b"),("b.ts","./a"),("c.ts","./lang.json"),
        ("t1.test.ts","./a"),("t1.test.ts","./c"),("t2.test.ts","./c")])
    data["asset_paths"]=["lang.json"]
    r=select_test_candidates(data,["a.ts","lang.json","missing.ts"],
        ["t1.test.ts","t2.test.ts","other.test.ts"],inventory_complete=True)
    assert r["candidates"]==["t1.test.ts","t2.test.ts"]
    assert r["candidate_count"]==2
    assert r["recommendation"]=="run_all"
    assert r["fallback_reasons"]==["changed_path_missing"]


def test_multi_source_builds_graph_once(monkeypatch):
    from kairo_pc_full import test_impact
    data=graph(["a.ts","b.ts","t.test.ts"],[("t.test.ts","./a"),("t.test.ts","./b")])
    calls=[]
    original=test_impact.build_graph
    def counted(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(test_impact,"build_graph",counted)
    r=test_impact.select_test_candidates(data,["a.ts","b.ts"],["t.test.ts"],inventory_complete=True)
    assert r["candidates"]==["t.test.ts"] and calls==[1]
