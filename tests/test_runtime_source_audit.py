import hashlib
import json
import os
import subprocess
import pytest
from kairo_pc_full.runtime_source_audit import audit_generated_source, SOURCE_LIMIT
from kairo_pc_full.ts_index import NODE

def obs(source,site,target):
    return {"source_sha256":hashlib.sha256(source.encode()).hexdigest(),"offset":site["offset"],"specifier":target}

def test_finite_branch_and_template():
    r=audit_generated_source('import "oakscriptjs"; import(flag ? "./a" : "./b"); import(`./${flag ? "x" : "y"}.js`);')
    assert r["static_site_inventory_complete"] and r["all_detected_specifiers_static"]
    assert [x["candidates"] for x in r["sites"]]==[["oakscriptjs"],["./a","./b"],["./x.js","./y.js"]]
    assert not r["runtime_coverage_complete"]

def test_unknown_site_observations_remain_partial():
    source='import(name); import(other);'
    r=audit_generated_source(source)
    first=r["sites"][0]
    assert r["unknown_sites"]==2
    data=[obs(source,first,"oakscriptjs"),obs(source,first,"oakscriptjs/script"),obs(source,first,"oakscriptjs")]
    result=audit_generated_source(source,observations=data)
    assert result["observed_sites"]==1 and result["unknown_sites"]==2
    assert result["sites"][0]["observed_targets"]==["oakscriptjs","oakscriptjs/script"]
    assert result["sites"][1]["status"]=="unknown" and not result["runtime_coverage_complete"]

def test_observation_identity_and_conflicting_candidate():
    source='import("oakscriptjs");'
    s=audit_generated_source(source)["sites"][0]
    with pytest.raises(ValueError):audit_generated_source(source,observations=[obs(source+" ",s,"oakscriptjs")])
    with pytest.raises(ValueError):audit_generated_source(source,observations=[obs(source,s,"other")])
    with pytest.raises(ValueError):audit_generated_source(source,observations=[{**obs(source,s,"oakscriptjs"),"offset":True}])

def test_no_execution_and_indirect_code_marker():
    r=audit_generated_source('throw Error("must never execute"); eval(code); new Function(code); import(name);')
    assert r["indirect_code_markers"]==2 and not r["all_detected_specifiers_static"]
    assert not r["execution_verified"]

def test_invalid_syntax_and_source_budget():
    assert not audit_generated_source('export const = ;')["static_site_inventory_complete"]
    with pytest.raises(ValueError):audit_generated_source("x"*(SOURCE_LIMIT+1))
    with pytest.raises(ValueError):audit_generated_source("\u20ac"*(SOURCE_LIMIT//2))

def test_site_count_cap_explicit():
    r=audit_generated_source("import(name);\n"*1001)
    assert r["count"]==1001 and len(r["sites"])==1000 and r["truncated"]
    assert not r["static_site_inventory_complete"]

def test_real_controlled_generated_import_observation():
    # Only this fixed synthetic fixture executes; no caller source is ever run.
    source='const target=["data:text/javascript,","export default 42"].join(""); const mod=await import(target); console.log(JSON.stringify({target,value:mod.default}));'
    env={k:v for k,v in os.environ.items() if k.upper() not in {"NODE_PATH","NODE_OPTIONS"}}
    result=subprocess.run([str(NODE),"--input-type=module","-e",source],capture_output=True,timeout=10,env=env)
    assert result.returncode==0
    actual=json.loads(result.stdout)
    assert actual["value"]==42
    first=audit_generated_source(source)
    assert first["unknown_sites"]==1
    r=audit_generated_source(source,observations=[obs(source,first["sites"][0],actual["target"])])
    assert r["sites"][0]["status"]=="observed_targets_only"
    assert r["sites"][0]["observed_targets"]==["data:text/javascript,export default 42"]
    assert not r["runtime_coverage_complete"]
