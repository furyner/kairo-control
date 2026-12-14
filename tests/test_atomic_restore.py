from pathlib import Path
import pytest
from kairo_pc_full.atomic_edit import preview,apply,restore,digest

@pytest.fixture
def edit(tmp_path):
    p=tmp_path/"fixture.ts"
    p.write_bytes(b"\xef\xbb\xbfexport const a = 10;\r\n")
    before=p.read_bytes()
    r=preview(str(tmp_path),p.name,"a = 10","a = 20")
    a=apply(str(tmp_path),p.name,"a = 10","a = 20",r["before_sha256"])
    return p,before,a

def test_restore_exact(edit):
    p,before,a=edit
    current=p.read_bytes()
    r=restore(str(p.parent),p.name,Path(a["backup"]).name,a["after_sha256"],a["before_sha256"])
    assert r["verified"] and p.read_bytes()==before
    assert Path(r["backup"]).read_bytes()==current
    assert Path(a["backup"]).read_bytes()==before

def test_changed_source_refused(edit):
    p,before,a=edit
    p.write_bytes(b"external")
    with pytest.raises(RuntimeError,match="Current source hash"):
        restore(str(p.parent),p.name,Path(a["backup"]).name,a["after_sha256"],a["before_sha256"])
    assert p.read_bytes()==b"external"

def test_damaged_backup_refused(edit):
    p,before,a=edit
    Path(a["backup"]).write_bytes(b"tampered")
    current=p.read_bytes()
    with pytest.raises(RuntimeError,match="Backup hash"):
        restore(str(p.parent),p.name,Path(a["backup"]).name,a["after_sha256"],a["before_sha256"])
    assert p.read_bytes()==current

@pytest.mark.parametrize("name",["../other.bak","C:/other.bak","other.ts.kairo-backup-"+("a"*32)+".bak"])
def test_backup_scope(edit,name):
    p,before,a=edit
    with pytest.raises(ValueError):
        restore(str(p.parent),p.name,name,a["after_sha256"],a["before_sha256"])

def test_restore_can_reverse(edit):
    p,before,a=edit
    changed=p.read_bytes()
    r=restore(str(p.parent),p.name,Path(a["backup"]).name,a["after_sha256"],a["before_sha256"])
    rr=restore(str(p.parent),p.name,Path(r["backup"]).name,r["after_sha256"],r["before_sha256"])
    assert rr["verified"] and p.read_bytes()==changed


def test_profile():
    from kairo_pc_v3_tools import V3_TOOLS,profile_tools
    for level in ("read","observe","off"):
        assert "pc_atomic_restore" not in {t.__name__ for t in profile_tools(V3_TOOLS,level)}
    assert "pc_atomic_restore" in {t.__name__ for t in profile_tools(V3_TOOLS,"full")}
