from concurrent.futures import ThreadPoolExecutor
from kairo_pc_full.project_index import inspect_project

def test_concurrent_distinct_projects_no_scope_leak(tmp_path):
    roots=[]
    for i in range(12):
        root=tmp_path/str(i);root.mkdir();roots.append(root)
        (root/"a.py").write_text(f"import lib_{i}\nclass C{i}:\n    def run(self):\n        def inner(): pass\n",encoding="utf-8")
    def scan(i):
        r=inspect_project(str(roots[i]),use_cache=False)
        assert not r["partial"]
        assert [s["qualified"] for s in r["symbols"]]==[f"C{i}",f"C{i}.run",f"C{i}.run.inner"]
        assert [s["module"] for s in r["imports"]]==[f"lib_{i}"]
        return r["symbol_matches"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(scan,list(range(12))*3))==[3]*36

def test_visitor_fresh_state_after_syntax_error(tmp_path):
    p=tmp_path/"a.py"
    p.write_text("class Broken:\n    def oops(: pass",encoding="utf-8")
    assert inspect_project(str(tmp_path),use_cache=False)["partial"]
    p.write_text("def valid(): pass\n",encoding="utf-8")
    r=inspect_project(str(tmp_path),use_cache=False)
    assert not r["partial"]
    assert [s["qualified"] for s in r["symbols"]]==["valid"]
    assert not r["imports"]
