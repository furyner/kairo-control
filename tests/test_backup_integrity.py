from pathlib import Path
import pytest
from kairo_pc_full import v3

@pytest.fixture
def scope(tmp_path,monkeypatch):
    root=tmp_path/"storage"
    monkeypatch.setattr(v3,"ROOT",root)
    monkeypatch.setattr(v3,"EXPORTS",root/"exports")
    p=tmp_path/"source.txt";p.write_bytes(b"original")
    return root,p

def corrupt_copy(monkeypatch):
    original=v3.shutil.copy2
    def corrupt(src,dst,*args,**kwargs):
        result=original(src,dst,*args,**kwargs)
        Path(dst).write_bytes(b"damaged!")
        return result
    monkeypatch.setattr(v3.shutil,"copy2",corrupt)

def test_backup_corruption_refused(scope,monkeypatch):
    root,p=scope
    corrupt_copy(monkeypatch)
    with pytest.raises(RuntimeError,match="Backup copy integrity"):
        v3.backup_create(str(p))
    assert p.read_bytes()==b"original"
    assert v3.backup_list(str(p))==[]

def test_restore_corruption_refused(scope,monkeypatch):
    root,p=scope
    b=v3.backup_create(str(p))
    p.write_bytes(b"modified")
    corrupt_copy(monkeypatch)
    with pytest.raises(RuntimeError,match="Restored copy integrity"):
        v3.backup_restore(b["version_id"])
    assert p.read_bytes()==b"modified"
    assert not list((root/"exports").glob("*"))
    assert len(v3.backup_list(str(p)))==1

def test_restore_valid(scope):
    root,p=scope
    b=v3.backup_create(str(p))
    p.write_bytes(b"modified")
    r=v3.backup_restore(b["version_id"])
    assert Path(r["restored_copy"]).read_bytes()==b"original"
    assert v3.digest(r["restored_copy"])==b["sha256"]
    assert p.read_bytes()==b"modified"

def test_original_changes_while_copying(scope,monkeypatch):
    root,p=scope
    original=v3.shutil.copy2
    def change(src,dst,*args,**kwargs):
        result=original(src,dst,*args,**kwargs)
        p.write_bytes(b"modified")
        return result
    monkeypatch.setattr(v3.shutil,"copy2",change)
    with pytest.raises(RuntimeError,match="Source changed"):
        v3.backup_create(str(p))
    assert p.read_bytes()==b"modified" and not v3.backup_list(str(p))


@pytest.mark.skipif(__import__("os").name!="nt",reason="Windows NTFS")
def test_versioned_backup_ntfs_metadata(scope):
    import win32security as sec
    from kairo_pc_full.atomic_edit import metadata_snapshot,metadata_matches
    root,p=scope
    Path(str(p)+":KAIROFixture").write_bytes(b"fixture stream")
    mask=sec.DACL_SECURITY_INFORMATION
    sd=sec.GetFileSecurity(str(p),mask)
    acl=sd.GetSecurityDescriptorDacl()
    acl.AddAccessAllowedAce(sec.ACL_REVISION,1,sec.CreateWellKnownSid(sec.WinWorldSid,None))
    sd.SetSecurityDescriptorDacl(1,acl,0)
    sec.SetFileSecurity(str(p),mask,sd)
    meta=metadata_snapshot(p)
    b=v3.backup_create(str(p))
    stored=root/"versions"/b["version_id"]/"content"
    assert metadata_matches(meta,metadata_snapshot(stored))
    r=v3.backup_restore(b["version_id"])
    assert metadata_matches(meta,metadata_snapshot(Path(r["restored_copy"])))
    Path(str(stored)+":KAIROFixture").write_bytes(b"tampered stream")
    with pytest.raises(ValueError,match="Backup metadata integrity"):
        v3.backup_restore(b["version_id"])
