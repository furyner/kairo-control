import pytest
from pathlib import Path
from kairo_pc_full.project_index import inspect_project,CACHE

def test_symbols_and_imports(tmp_path):
    p=tmp_path/"app.py"
    p.write_text("import os\nfrom .core import x\nclass App:\n    async def run(self):\n        pass\n",encoding="utf-8")
    r=inspect_project(str(tmp_path),use_cache=False)
    assert r["files_scanned"]==1 and not r["partial"]
    assert [x["qualified"] for x in r["symbols"]]==["App","App.run"]
    assert r["symbols"][1]["kind"]=="async_function" and r["symbols"][1]["line"]==4
    assert [x["module"] for x in r["imports"]]==["os",".core"]

def test_cache_change_delete(tmp_path):
    p=tmp_path/"app.py";p.write_text("def first(): pass")
    inspect_project(str(tmp_path),use_cache=False)
    assert inspect_project(str(tmp_path))["cache_hits"]==1
    p.write_text("def new_function(): pass")
    r=inspect_project(str(tmp_path))
    assert r["cache_hits"]==0 and r["symbols"][0]["name"]=="new_function"
    p.unlink()
    assert inspect_project(str(tmp_path))["files_scanned"]==0

def test_skip_dependencies(tmp_path):
    for name in (".git",".venv","node_modules","dist"):
        d=tmp_path/name;d.mkdir();(d/"x.py").write_text("def ignored(): pass")
    (tmp_path/"x.py").write_text("raise RuntimeError('must not execute')\ndef good(): pass")
    r=inspect_project(str(tmp_path))
    assert r["files_scanned"]==1 and r["symbols"][0]["name"]=="good"

def test_syntax_error(tmp_path):
    (tmp_path/"bad.py").write_text("def :")
    r=inspect_project(str(tmp_path))
    assert r["partial"] and r["errors"][0]["status"]=="syntax_error"

def test_limits(tmp_path):
    for i in range(3):(tmp_path/f"{i}.py").write_text("def foo(): pass")
    r=inspect_project(str(tmp_path),max_files=2,limit=1)
    assert r["partial"] and r["reason"]=="file_budget" and len(r["symbols"])==1

def test_oversize(tmp_path):
    (tmp_path/"big.py").write_bytes(b"#"+b"x"*512001)
    r=inspect_project(str(tmp_path))
    assert r["errors"][0]["status"]=="oversize"

def test_query(tmp_path):
    (tmp_path/"a.py").write_text("import os\nimport json\ndef RUN(): pass\ndef other(): pass")
    r=inspect_project(str(tmp_path),query="run")
    assert len(r["symbols"])==1 and r["symbols"][0]["name"]=="RUN"
    assert not r["imports"]

@pytest.mark.parametrize("kwargs",[{"root":"."},{"limit":0},{"max_files":1001},{"query":"x"*121},{"use_cache":1}])
def test_bad(tmp_path,kwargs):
    with pytest.raises(ValueError):inspect_project(**({"root":str(tmp_path)}|kwargs))
