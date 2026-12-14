from pathlib import Path

import pytest
from kairo_pc_full import dep_graph


def make(calls):
    """calls: dict path -> payload or Exception. Keys are normalized like the code does."""
    table = {str(Path(k)): v for k, v in calls.items()}

    def _inspect(root, query="", limit=100, max_files=1000):
        value = table[root]
        if isinstance(value, Exception):
            raise value
        return value
    return _inspect


def payload(files, imports=(), truncated=False, partial=False, scanned=None, import_matches=None):
    return {"files": [{"path": p} for p in files],
            "imports": [{"path": p, "module": m, "line": n} for p, m, n in imports],
            "results_truncated": truncated, "partial": partial,
            "files_scanned": len(files) if scanned is None else scanned,
            **({"import_matches": import_matches} if import_matches is not None else {})}


def test_bridge_builds_graph(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({"C:/x": payload(["a.ts", "b.ts"], [("a.ts", "./b", 1)])}))
    r = dep_graph.dependency_graph("C:/x", "b.ts")
    assert r["nodes"] == 2 and r["edges"] == 1
    assert r["target_dependents"]["direct"] == ["a.ts"]
    assert not r["graph_partial"] and r["elapsed_ms"] >= 0


def test_truncation_maps_to_budget_flag(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({"C:/x": payload(["a.ts"], truncated=True)}))
    r = dep_graph.dependency_graph("C:/x")
    assert r["graph_partial"] and r["import_budget_exceeded"]


def test_absolute_root_required(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts", make({}))
    with pytest.raises(ValueError):
        dep_graph.dependency_graph("relative/path")


def test_invalid_max_files(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts", make({}))
    for bad in (0, -1, 10001, "10"):
        with pytest.raises(ValueError):
            dep_graph.dependency_graph("C:/x", max_files=bad)


def test_root_valueerror_propagates(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({"C:/x": ValueError("Linked roots unsupported")}))
    with pytest.raises(ValueError):
        dep_graph.dependency_graph("C:/x")


def test_root_runtimeerror_is_partial(monkeypatch):
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({"C:/x": RuntimeError("no compiler")}))
    r = dep_graph.dependency_graph("C:/x")
    assert r["nodes"] == 0 and r["graph_partial"]


def test_subdir_fill_and_prefix(monkeypatch, tmp_path):
    (tmp_path / "sub").mkdir()
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({root: payload(["a.ts"], truncated=True, scanned=5),
                              root + "/sub": payload(["b.ts"], [("b.ts", "./a", 1)])}))
    r = dep_graph.dependency_graph(root, "sub/b.ts")
    assert r["nodes"] == 2
    assert r["imports_indexed"] == 1
    assert r["target_found"]


def test_duplicate_paths_across_levels_merge(monkeypatch, tmp_path):
    (tmp_path / "sub").mkdir()
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({root: payload(["sub/a.ts"], [("sub/a.ts", "./b", 1)],
                                            truncated=True, scanned=5),
                              root + "/sub": payload(["a.ts"], [("a.ts", "./b", 1)])}))
    r = dep_graph.dependency_graph(root)
    assert r["nodes"] == 1
    assert r["imports_indexed"] == 1


def test_global_budget_shared(monkeypatch, tmp_path):
    for name in ("one", "two", "three"):
        (tmp_path / name).mkdir()
    root = str(tmp_path)
    calls = {root: payload(["r.ts"], truncated=True, scanned=9)}
    for name in ("one", "two", "three"):
        calls[root + "/" + name] = payload([f"{name}.ts"], scanned=1)
    monkeypatch.setattr(dep_graph, "inspect_ts", make(calls))
    r = dep_graph.dependency_graph(root, max_files=2)
    assert r["graph_partial"]
    assert r["files_indexed"] == 1


def test_recursion_depth(monkeypatch, tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "b").mkdir()
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({root: payload(["r.ts"], truncated=True, scanned=4, import_matches=0),
                              root + "/a": payload(["a.ts"], truncated=True, scanned=3, import_matches=0),
                              root + "/a/b": payload(["x.ts", "y.ts"], import_matches=0)}))
    r = dep_graph.dependency_graph(root, "a/b/x.ts")
    assert r["nodes"] == 4
    assert r["target_found"]
    assert not r["graph_partial"]


def test_subdir_failure_marks_partial(monkeypatch, tmp_path):
    (tmp_path / "bad").mkdir()
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({root: payload(["r.ts"], truncated=True, scanned=9),
                              root + "/bad": OSError("boom")}))
    r = dep_graph.dependency_graph(root)
    assert r["nodes"] == 1 and r["graph_partial"]


def test_unknown_source_from_truncated_parent_is_partial(monkeypatch, tmp_path):
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts",
                        make({root: payload(["a.ts"], [("ghost.ts", "./b", 1)],
                                            truncated=True, scanned=9)}))
    r = dep_graph.dependency_graph(root)
    assert r["graph_partial"] and r["import_occurrences"]["unknown_source"] == 1

def test_real_flat_import_budget_never_false_complete(tmp_path):
    (tmp_path / "a.ts").write_text('\n'.join('import "./b";' for _ in range(301)), encoding="utf-8")
    (tmp_path / "b.ts").write_text('export {};', encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["imports_indexed"] == 301
    assert not r["graph_partial"]


def test_real_flat_file_budget_never_false_complete(tmp_path):
    for i in range(303):
        (tmp_path / f"f{i}.ts").write_text('export {};', encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["files_indexed"] == 303
    assert not r["graph_partial"]


def test_real_duplicate_windows_paths(tmp_path):
    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "a.ts").write_text('import "./sub/f0";', encoding="utf-8")
    for i in range(302):
        (sub / f"f{i}.ts").write_text('export {};', encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path), max_files=1000)
    assert r["files_indexed"] == 303
    assert not r["graph_partial"]


def test_real_same_line_imports_are_distinct(tmp_path):
    (tmp_path / "a.ts").write_text('import "./b"; import "./b";', encoding="utf-8")
    (tmp_path / "b.ts").write_text('export {};', encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["imports_indexed"] == 2
    assert r["edges"] == 1
    assert not r["graph_partial"]


def test_symbols_only_truncation_does_not_truncate_graph(tmp_path):
    (tmp_path / "a.ts").write_text('\n'.join(f'function f{i}() {{}}' for i in range(301)), encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["nodes"] == 1 and not r["graph_partial"]


def test_real_subdirectory_recovery_proves_totals(tmp_path):
    for name in ("a", "b"):
        sub = tmp_path / name
        sub.mkdir()
        (sub / "target.ts").write_text("export {};", encoding="utf-8")
        (sub / "source.ts").write_text('\n'.join('import "./target";' for _ in range(160)), encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path), max_files=20)
    assert r["files_indexed"] == 4
    assert r["imports_indexed"] == 320
    assert r["edges"] == 2
    assert r["scan_files_total"] == 4
    assert r["scan_calls"] == 1
    assert not r["graph_partial"]


def test_real_excluded_subdirectories_stay_excluded(tmp_path):
    for name in ("node_modules", ".hidden", "vendor"):
        sub = tmp_path / name
        sub.mkdir()
        (sub / "ignored.ts").write_text('import "./missing";', encoding="utf-8")
    (tmp_path / "a.ts").write_text('\n'.join('import "./b";' for _ in range(301)), encoding="utf-8")
    (tmp_path / "b.ts").write_text('export {};', encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["nodes"] == 2
    assert r["scan_calls"] == 1
    assert not r["graph_partial"]


def test_real_scan_budget_never_overspends(tmp_path):
    (tmp_path / "sub").mkdir()
    for i in range(303):
        (tmp_path / "sub" / f"f{i}.ts").write_text("export {};", encoding="utf-8")
    r = dep_graph.dependency_graph(str(tmp_path), max_files=300)
    assert r["scan_files_total"] <= 300
    assert r["graph_partial"]


def test_timeout_is_explicit_partial(monkeypatch, tmp_path):
    import subprocess
    def timeout(*args):
        raise subprocess.TimeoutExpired("fixture", 1)
    monkeypatch.setattr(dep_graph, "inspect_ts", timeout)
    r = dep_graph.dependency_graph(str(tmp_path))
    assert r["graph_partial"] and r["import_budget_exceeded"]


def test_conflicting_repeated_observation_stays_partial(monkeypatch, tmp_path):
    (tmp_path / "sub").mkdir()
    root = str(tmp_path)
    monkeypatch.setattr(dep_graph, "inspect_ts", make({
        root: payload(["sub/a.ts"], [("sub/a.ts", "./old", 1)], truncated=True, scanned=2, import_matches=1),
        root + "/sub": payload(["a.ts", "old.ts"], [("a.ts", "./new", 1)], import_matches=1),
    }))
    r = dep_graph.dependency_graph(root)
    assert r["graph_partial"]


def test_local_graph_captures_dense_file_without_public_cap_change(tmp_path):
    from kairo_pc_full.ts_index import inspect_ts
    (tmp_path / "a.ts").write_text('\n'.join('import "./b";' for _ in range(1501)), encoding="utf-8")
    (tmp_path / "b.ts").write_text("export {};", encoding="utf-8")
    public = inspect_ts(str(tmp_path), limit=300)
    assert len(public["imports"]) == 300 and public["import_matches"] == 1501
    assert "asset_paths" not in public
    local = dep_graph.dependency_graph(str(tmp_path))
    assert local["imports_indexed"] == 1501 and local["coverage_complete"]
    assert local["scan_calls"] == 1


def test_graph_assets_and_vite_queries(tmp_path):
    (tmp_path / "app.ts").write_text('import "./worker?worker";\nimport "./icon.svg?raw";\nimport "./lang.json";\nimport "./style.css";\n', encoding="utf-8")
    (tmp_path / "worker.ts").write_text("export {};", encoding="utf-8")
    for f in ("icon.svg", "lang.json", "style.css"):
        (tmp_path / f).write_bytes(b'\xff\x00')
    r=dep_graph.dependency_graph(str(tmp_path), "app.ts")
    assert r["assets_indexed"]==3 and r["files_indexed"]==2
    assert r["local_resolution_complete"] and not r["graph_partial"]
    assert set(r["target_dependencies"]["direct"])=={"worker.ts","icon.svg","lang.json","style.css"}


def test_overlong_specifier_not_silently_truncated(tmp_path):
    (tmp_path / "a.ts").write_text('import "./'+'x'*4100+'";', encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path))
    assert r["import_budget_exceeded"] and not r["coverage_complete"]


def test_local_graph_import_row_limit_is_explicit(tmp_path):
    (tmp_path / "a.ts").write_text('import "./b";\n'*30001, encoding="utf-8")
    (tmp_path / "b.ts").write_text("export {};", encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path))
    assert r["imports_indexed"]==30000 and not r["coverage_complete"]


def test_local_test_plan_end_to_end(tmp_path):
    (tmp_path / "__tests__").mkdir()
    (tmp_path / "core.ts").write_text('export const x=1;', encoding="utf-8")
    (tmp_path / "view.ts").write_text('import {x} from "./core";', encoding="utf-8")
    (tmp_path / "__tests__" / "view.test.ts").write_text('import "../view";', encoding="utf-8")
    (tmp_path / "__tests__" / "other.test.ts").write_text('export {};', encoding="utf-8")
    r=dep_graph.local_test_plan(str(tmp_path),["core.ts"],inventory_complete=True)
    assert r["test_inventory_count"]==2 and r["candidates"]==["__tests__/view.test.ts"]
    assert r["recommendation"]=="review_candidates"
    r=dep_graph.local_test_plan(str(tmp_path),["core.ts"])
    assert r["recommendation"]=="run_all" and "inventory_not_confirmed" in r["fallback_reasons"]


def test_local_test_plan_unknown_change_fails_safe(tmp_path):
    (tmp_path / "a.ts").write_text('export {};', encoding="utf-8")
    r=dep_graph.local_test_plan(str(tmp_path),["deleted.ts"],inventory_complete=True)
    assert r["recommendation"]=="run_all" and "changed_path_missing" in r["fallback_reasons"]


def test_static_dynamic_import_expressions(tmp_path):
    from kairo_pc_full.ts_index import inspect_ts
    (tmp_path/"a.ts").write_text('import("./"+"b");\nimport(`./${"b"}`);\nimport(("./b"), {with:{type:"json"}});\nrequire("./"+"b");',encoding="utf-8")
    (tmp_path/"b.ts").write_text("export {};",encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path),"a.ts")
    assert r["imports_indexed"]==4 and r["computed_imports_unresolved"]==0
    assert r["local_resolution_complete"] and r["target_dependencies"]["direct"]==["b.ts"]
    assert inspect_ts(str(tmp_path))["import_matches"]==0


def test_unknown_dynamic_import_never_claims_complete(tmp_path):
    (tmp_path/"a.ts").write_text('import(name);\nrequire("./"+name);\nimport.meta.glob("./*.ts");',encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path))
    assert r["computed_imports_unresolved"]==3 and r["graph_partial"]
    assert not r["local_resolution_complete"]
    assert len(r["computed_import_examples"])==3
    plan=dep_graph.local_test_plan(str(tmp_path),["a.ts"],inventory_complete=True)
    assert plan["recommendation"]=="run_all"


def test_computed_examples_bounded_but_count_exact(tmp_path):
    (tmp_path/"a.ts").write_text('import(name);\n'*350,encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path),limit=5)
    assert r["computed_imports_unresolved"]==350
    assert len(r["computed_import_examples"])==5 and r["graph_partial"]


def test_vite_glob_matches_local_assets_and_preserves_direct_edges(tmp_path):
    (tmp_path/"icons").mkdir()
    (tmp_path/"icons"/"nested").mkdir()
    for name in ("icons/a.svg","icons/nested/b.svg","icons/x.txt"):
        (tmp_path/name).write_text("fixture",encoding="utf-8")
    (tmp_path/"a.ts").write_text('import.meta.glob("./icons/**/*.svg", {query:"?raw", eager:true});',encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path),"a.ts")
    assert r["computed_imports_unresolved"]==0 and r["local_resolution_complete"]
    assert r["glob_resolution"]["matches"]==2
    assert r["target_dependencies"]["direct"]==["icons/a.svg","icons/nested/b.svg"]


def test_vite_glob_array_and_same_line_occurrences(tmp_path):
    (tmp_path/"a.svg").write_text("fixture",encoding="utf-8")
    (tmp_path/"b.svg").write_text("fixture",encoding="utf-8")
    (tmp_path/"main.ts").write_text('import.meta.glob(["./a.svg","./b.svg"]); import.meta.glob("./a.svg");',encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path),"main.ts")
    assert r["computed_imports_unresolved"]==0
    assert r["glob_resolution"]["resolved_calls"]==2 and r["glob_resolution"]["matches"]==3
    assert r["target_dependencies"]["direct_count"]==2


def test_vite_glob_external_scope_and_unsupported_options(tmp_path):
    project=tmp_path/"project"
    src=project/"src";src.mkdir(parents=True)
    (project/"tsconfig.json").write_text('{"compilerOptions":{"module":"ESNext","moduleResolution":"Bundler"}}',encoding="utf-8")
    docs=project/"node_modules"/"demo"/"docs";docs.mkdir(parents=True)
    (docs/"a.md").write_text("fixture",encoding="utf-8")
    (src/"a.ts").write_text('import.meta.glob("../node_modules/demo/docs/*.md");\nimport.meta.glob("../../outside/*.md");\nimport.meta.glob("./*.ts",{base:"../"});',encoding="utf-8")
    outside=tmp_path/"outside";outside.mkdir()
    (outside/"x.md").write_text("fixture",encoding="utf-8")
    r=dep_graph.dependency_graph(str(src),project_root=str(project))
    assert r["glob_resolution"]["resolved_calls"]==1 and r["computed_imports_unresolved"]==2
    assert [x["status"] for x in r["glob_resolution"]["reports"]]==["matched","outside_project","unsupported_pattern_or_options"]
    assert r["graph_partial"]


def test_runtime_generated_urls_classified_not_resolved(tmp_path):
    (tmp_path/"main.ts").write_text('async function f(code:string){const url=URL.createObjectURL(new Blob([code])); try { const mod=await import(url); } finally {} }\nimport("data:text/javascript,"+encodeURIComponent(code));',encoding="utf-8")
    r=dep_graph.dependency_graph(str(tmp_path))
    assert r["computed_imports_unresolved"]==2 and r["graph_partial"]
    assert {x["runtime_kind"] for x in r["computed_import_examples"]}=={"object_url_expression_candidate","data_url_expression"}
