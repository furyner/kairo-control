import json
import pytest

from kairo_pc_full.dep_graph import dependency_graph
from kairo_pc_full.external_resolution import resolve_external


def put(root, path, content):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def project(root, imports, paths=None):
    put(root, "tsconfig.json", json.dumps({"compilerOptions": {
        "module": "ESNext", "moduleResolution": "Bundler",
        "paths": paths or {}, "resolveJsonModule": True,
    }}))
    put(root, "src/main.ts", "\n".join(f'import "{m}";' for m in imports))
    return root


def test_packages_alias_worker_and_explicit_external_file(tmp_path):
    p = project(tmp_path, ["demo", "@draw/core", "demo/worker?worker", "../shared.json"],
                {"@draw/*": ["./vendor/draw/*"]})
    put(p, "node_modules/demo/package.json", json.dumps({
        "name": "demo", "exports": {".": {"types": "./index.d.ts", "import": "./index.js"},
                                    "./*": "./*"}}))
    put(p, "node_modules/demo/index.d.ts", "export declare const x: number;")
    put(p, "node_modules/demo/index.js", "throw Error('must not execute');")
    put(p, "node_modules/demo/worker.js", "throw Error('must not execute');")
    put(p, "vendor/draw/core.ts", "export const x=1;")
    put(p, "shared.json", "{}")
    r = dependency_graph(str(p/"src"), project_root=str(p))
    assert r["external_resolution_complete"] and r["direct_resolution_complete"]
    e = r["external_resolution"]
    assert e["external_occurrences"] == 4 and e["unresolved_count"] == 0
    assert {x["target"] for x in e["resolved_examples"]} == {
        "node_modules/demo/index.d.ts", "node_modules/demo/worker.js",
        "vendor/draw/core.ts", "shared.json"}


def test_missing_exports_and_outside_project_stay_unresolved(tmp_path):
    p = project(tmp_path/"project", ["missing", "demo/private?worker", "../../outside.ts"])
    put(p, "node_modules/demo/package.json", '{"name":"demo","exports":{".":"./index.js"}}')
    put(p, "node_modules/demo/private.js", "export {};")
    put(tmp_path, "outside.ts", "export {};")
    r = dependency_graph(str(p/"src"), project_root=str(p))
    e = r["external_resolution"]
    assert not r["external_resolution_complete"] and not r["direct_resolution_complete"]
    assert e["unresolved_count"] == 3
    assert e["statuses"]["outside_project"] == 1


def test_worker_type_declaration_is_not_runtime_entry(tmp_path):
    p = project(tmp_path, ["demo?worker"])
    put(p, "node_modules/demo/package.json", '{"name":"demo","types":"index.d.ts"}')
    put(p, "node_modules/demo/index.d.ts", "export declare const x: number;")
    e = dependency_graph(str(p/"src"), project_root=str(p))["external_resolution"]
    assert e["unresolved_count"] == 1
    assert e["statuses"]["worker_runtime_unverified"] == 1


def test_virtual_provider_registration_and_missing_registration(tmp_path):
    p = project(tmp_path, ["virtual:indicator-manifest"])
    put(p, "scripts/indicator-manifest-plugin.mjs", r'''
const ID = "virtual:indicator-manifest";
const RESOLVED = "\0" + ID;
export function indicatorManifest() {
  return {
    resolveId(id) { return id === ID ? RESOLVED : null; },
    async load(id) {
      if (id !== RESOLVED) return null;
      const x = 1;
      return `export default ${x};`;
    }
  };
}
''')
    put(p, "vite.config.ts", '''
import { indicatorManifest } from "./scripts/indicator-manifest-plugin.mjs";
export default defineConfig({plugins:[indicatorManifest()]});
''')
    e = dependency_graph(str(p/"src"), project_root=str(p))["external_resolution"]
    assert e["statuses"] == {"virtual_provider_resolved": 1}
    put(p, "vite.config.ts", '''
import { indicatorManifest } from "./scripts/indicator-manifest-plugin.mjs";
export default defineConfig({plugins:[]});
''')
    e = dependency_graph(str(p/"src"), project_root=str(p))["external_resolution"]
    assert e["statuses"] == {"virtual_unverified": 1}
    assert not e["external_resolution_complete"]


def test_unknown_source_and_partial_input_never_pass(tmp_path):
    p = project(tmp_path, [])
    d = {"graph_paths": ["main.ts"], "graph_imports": [
        {"path":"ghost.ts","module":"missing","line":1}],
        "partial":False, "graph_truncated":False}
    assert not resolve_external(d,str(p))["external_resolution_complete"]
    d["graph_imports"] = []
    d["graph_truncated"] = True
    assert not resolve_external(d,str(p))["external_resolution_complete"]


def test_explicit_scope_required(tmp_path):
    p = project(tmp_path/"project", [])
    with pytest.raises(ValueError):
        dependency_graph(str(p/"src"), project_root=str(tmp_path/"other"))
