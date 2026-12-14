from kairo_pc_full.project_index import inspect_project

def test_nested_symbol_and_import_order(tmp_path):
    (tmp_path/"fixture.py").write_text(
        "import a, b\n"
        "from . import c\n"
        "class Outer:\n"
        "    import d\n"
        "    async def run(self):\n"
        "        from ..module import e\n"
        "        if True:\n"
        "            def inner():\n"
        "                import f\n"
        "        class Nested: pass\n"
        "def last(): pass\n",encoding="utf-8")
    r=inspect_project(str(tmp_path),use_cache=False)
    assert not r["partial"]
    assert [x["qualified"] for x in r["symbols"]]==["Outer","Outer.run","Outer.run.inner","Outer.run.Nested","last"]
    assert [x["kind"] for x in r["symbols"]]==["class","async_function","function","class","function"]
    assert [x["module"] for x in r["imports"]]==["a","b",".","d","..module","f"]
    assert [x["line"] for x in r["imports"]]==[1,1,2,4,6,9]

def test_symbol_and_import_budget_preserved(tmp_path):
    (tmp_path/"fixture.py").write_text(
        "import a\n"*1001+"".join(f"def f{i}(): pass\n" for i in range(3001)),encoding="utf-8")
    r=inspect_project(str(tmp_path),limit=7,use_cache=False)
    assert r["partial"] and r["reason"]=="symbol_budget"
    assert r["files"][0]["symbols"]==3001 and r["files"][0]["imports"]==1001
    assert r["symbol_matches"]==3000 and r["import_matches"]==1000
    assert [x["name"] for x in r["symbols"]]==[f"f{i}" for i in range(7)]
    assert len(r["imports"])==7 and r["results_truncated"]

def test_nested_query_and_warm_cache_parity(tmp_path):
    (tmp_path/"fixture.py").write_text("class Outer:\n    def get(self): pass\n    async def run(self): pass\n",encoding="utf-8")
    cold=inspect_project(str(tmp_path),query="OUTER",use_cache=False)
    warm=inspect_project(str(tmp_path),query="OUTER")
    assert warm["cache_hits"]==1 and cold["cache_hits"]==0
    for k in ("symbols","imports","symbol_matches","import_matches","partial","errors"):
        assert warm[k]==cold[k]
