import pytest
from kairo_pc_full.ts_dependencies import build_graph,resolve_local

def fixture(paths,imports,partial=False,truncated=False):
    return {"graph_paths":paths,"graph_imports":[{"path":a,"module":b,"line":1} for a,b in imports],
            "graph_truncated":truncated,"partial":partial}

def test_chain():
    r=build_graph(fixture(["a.ts","b.ts","c.ts"],[("a.ts","./b"),("b.ts","./c")]),"b.ts")
    assert r["nodes"]==3 and r["edges"]==2
    assert r["target_dependencies"]["direct"]==["c.ts"]
    assert r["target_dependents"]["direct"]==["a.ts"]
    assert not r["graph_partial"]

def test_transitive():
    r=build_graph(fixture(["a.ts","b.ts","c.ts"],[("a.ts","./b"),("b.ts","./c")]),"c.ts")
    assert r["target_dependents"]["transitive"]==["a.ts","b.ts"]
    assert r["target_dependents"]["direct"]==["b.ts"]

def test_cycle():
    r=build_graph(fixture(["a.ts","b.ts","c.ts"],[("a.ts","./b"),("b.ts","./a"),("c.ts","./c")]),"a.ts")
    assert r["cycle_components"]==2 and r["cycle_files"]==3 and r["target_in_cycle"]

def test_relative_resolution():
    assert resolve_local("src/a.ts","../lib",{"lib/index.ts"})==("lib/index.ts","resolved")
    assert resolve_local("src/a.ts","./b.js",{"src/b.ts"})==("src/b.ts","resolved")
    assert resolve_local("src/a.ts","./b",{"src/b.ts","src/b.tsx"})==(None,"ambiguous")
    assert resolve_local("src/a.ts","../../b",set())==(None,"outside_root")
    assert resolve_local("src/a.ts","react",set())==(None,"nonrelative")

def test_partial_and_missing():
    r=build_graph(fixture(["a.ts"],[("a.ts","./missing"),("a.ts","react")]),"missing.ts")
    assert r["graph_partial"] and not r["target_found"]
    assert r["import_occurrences"]["unresolved"]==1
    assert r["import_occurrences"]["nonrelative"]==1

def test_truncation():
    r=build_graph(fixture(["a.ts","b.ts","c.ts"],[("a.ts","./b"),("a.ts","./c")],truncated=True),"a.ts",limit=1)
    assert r["target_dependencies"]["direct_count"]==2 and len(r["target_dependencies"]["direct"])==1
    assert r["graph_partial"] and r["import_budget_exceeded"]

@pytest.mark.parametrize("target",["../other.ts","C:/other.ts","/other.ts"])
def test_target_scope(target):
    with pytest.raises(ValueError):build_graph(fixture([],[]),target)


@pytest.mark.parametrize("source,module,known,expected",[
    ("src/a.ts",".",{"src/index.ts"},("src/index.ts","resolved")),
    ("src/a.ts","..",{"index.ts"},("index.ts","resolved")),
    ("a.ts","./types",{"types.d.ts"},("types.d.ts","resolved")),
    ("a.ts","./lib",{"lib/index.d.ts"},("lib/index.d.ts","resolved")),
    ("a.ts","./types",{"types.ts","types.d.ts"},(None,"ambiguous")),
    ("a.ts","..",{"index.ts"},(None,"outside_root")),
])
def test_relative_declaration_candidates(source,module,known,expected):
    assert resolve_local(source,module,known)==expected

def test_missing_import_source_marks_partial():
    r=build_graph(fixture(["a.ts","b.ts"],[("missing.ts","./b"),("a.ts","./b")]),"a.ts")
    assert r["edges"]==1 and r["graph_partial"]
    assert r["import_occurrences"]["unknown_source"]==1
    assert any(x["status"]=="unknown_source" for x in r["unresolved_examples"])

@pytest.mark.parametrize("paths",[["../a.ts"],["C:/a.ts"],["/a.ts"],["a.ts","./a.ts"],["."],[""]])
def test_invalid_graph_path_rejected(paths):
    with pytest.raises(ValueError):build_graph(fixture(paths,[]))

def test_duplicate_imports_distinct_edge():
    r=build_graph(fixture(["a.ts","b.ts"],[("a.ts","./b"),("a.ts","./b")]),"a.ts")
    assert r["edges"]==1 and r["import_occurrences"]["resolved"]==2
    assert r["target_dependencies"]["direct_count"]==1


def test_runtime_declaration_pair_preserves_both_dependencies():
    data=fixture(["a.ts","b.mjs","b.d.mts"],[("a.ts","./b.mjs")])
    r=build_graph(data,"a.ts")
    assert r["target_dependencies"]["direct"]==["b.d.mts","b.mjs"]
    assert r["type_companion_edges"]==1 and r["local_resolution_complete"]
    assert build_graph(data,"b.d.mts")["target_dependents"]["direct"]==["a.ts"]


def test_raw_runtime_does_not_depend_on_declaration():
    r=build_graph(fixture(["a.ts","b.mjs","b.d.mts"],[("a.ts","./b.mjs?raw")]),"a.ts")
    assert r["target_dependencies"]["direct"]==["b.mjs"]
    assert r["type_companion_edges"]==0


def test_runtime_with_competing_implementation_remains_ambiguous():
    r=build_graph(fixture(["a.ts","b.mts","b.mjs","b.d.mts"],[("a.ts","./b.mjs")]))
    assert r["import_occurrences"]["ambiguous"]==1 and not r["local_resolution_complete"]


def test_unknown_query_is_not_guessed():
    r=build_graph(fixture(["a.ts","b.ts"],[("a.ts","./b?unknown")]))
    assert r["import_occurrences"]["unresolved"]==1


def test_external_scope_is_separate():
    r=build_graph(fixture(["a.ts"],[("a.ts","../outside"),("a.ts","react")]))
    assert r["coverage_complete"] and r["local_resolution_complete"]
    assert not r["external_resolution_complete"] and r["graph_partial"]
