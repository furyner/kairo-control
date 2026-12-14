from pathlib import Path
import pytest
from PIL import Image
from kairo_pc_full import v3
from kairo_pc_full.visual_diff import compare_images

@pytest.fixture
def export_fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(v3,"EXPORTS",tmp_path/"exports")
    p=tmp_path/"source.txt"
    p.write_bytes(b"original")
    return p

def test_export_copy_failure(export_fixture,monkeypatch):
    p=export_fixture
    def fail(src,dst,*args,**kwargs):
        Path(dst).write_bytes(b"partial")
        raise OSError("fixture copy failure")
    monkeypatch.setattr(v3.shutil,"copy2",fail)
    with pytest.raises(OSError,match="fixture copy failure"):
        v3.prepare_export(str(p))
    assert not list(v3.EXPORTS.iterdir())
    assert p.read_bytes()==b"original"

def test_export_source_change(export_fixture,monkeypatch):
    p=export_fixture
    original=v3.shutil.copy2
    def change(src,dst,*args,**kwargs):
        r=original(src,dst,*args,**kwargs)
        Path(src).write_bytes(b"modified")
        return r
    monkeypatch.setattr(v3.shutil,"copy2",change)
    with pytest.raises(ValueError,match="Source changed"):
        v3.prepare_export(str(p))
    assert not list(v3.EXPORTS.iterdir())
    assert p.read_bytes()==b"modified"

def test_export_corrupted_copy(export_fixture,monkeypatch):
    p=export_fixture
    original=v3.shutil.copy2
    def corrupt(src,dst,*args,**kwargs):
        r=original(src,dst,*args,**kwargs)
        Path(dst).write_bytes(b"damaged!")
        return r
    monkeypatch.setattr(v3.shutil,"copy2",corrupt)
    with pytest.raises(ValueError,match="Export integrity"):
        v3.prepare_export(str(p))
    assert not list(v3.EXPORTS.iterdir())

def test_export_verified(export_fixture):
    p=export_fixture
    r=v3.prepare_export(str(p))
    assert Path(r["path"]).read_bytes()==p.read_bytes()
    assert r["sha256"]==v3.digest(p)

def test_metadata_replace_failure(tmp_path,monkeypatch):
    p=tmp_path/"state.json"
    v3.atomic_json(p,{"value":1})
    def fail(*args,**kwargs):raise OSError("fixture replace failure")
    monkeypatch.setattr(Path,"replace",fail)
    with pytest.raises(OSError):v3.atomic_json(p,{"value":2})
    assert v3.load(p)=={"value":1}
    assert not list(tmp_path.glob("*.tmp"))

def test_metadata_serialization_failure(tmp_path):
    p=tmp_path/"state.json"
    v3.atomic_json(p,{"value":1})
    with pytest.raises(TypeError):v3.atomic_json(p,{"value":object()})
    assert v3.load(p)=={"value":1}
    assert not list(tmp_path.glob("*.tmp"))

def test_metadata_sync_failure(tmp_path,monkeypatch):
    p=tmp_path/"state.json"
    v3.atomic_json(p,{"value":1})
    def fail(*args):raise OSError("fixture fsync failure")
    monkeypatch.setattr(v3.os,"fsync",fail)
    with pytest.raises(OSError):v3.atomic_json(p,{"value":2})
    assert v3.load(p)=={"value":1}
    assert not list(tmp_path.glob("*.tmp"))

@pytest.mark.parametrize("size",[(0,4),(4,0),(0,0)])
def test_empty_image(size):
    with pytest.raises(ValueError,match="positive dimensions"):
        compare_images(Image.new("RGB",size),Image.new("RGB",size))


def test_manifest_replacement_same_size_mtime(tmp_path,monkeypatch):
    import os
    p=tmp_path/"source.txt";p.write_bytes(b"original")
    original=v3.digest
    def swap(path):
        h=original(path);st=p.stat()
        replacement=tmp_path/"replacement.txt"
        replacement.write_bytes(b"modified")
        os.utime(replacement,ns=(st.st_atime_ns,st.st_mtime_ns))
        replacement.replace(p)
        return h
    monkeypatch.setattr(v3,"digest",swap)
    with pytest.raises(RuntimeError,match="changed during hashing"):
        v3.file_manifest(str(p))
    assert p.read_bytes()==b"modified"

def test_manifest_unchanged(tmp_path):
    p=tmp_path/"source.txt";p.write_bytes(b"unchanged")
    r=v3.file_manifest(str(p))
    assert r["size"]==9 and r["sha256"]==v3.digest(p)
    c=v3.read_verified(str(p),0,9,r["mtime_ns"])
    assert c["eof"] and c["sha256"]==r["sha256"]


def test_windows_ctime_stat_disagreement(monkeypatch):
    from types import SimpleNamespace
    a=SimpleNamespace(st_dev=1,st_ino=2,st_size=6,st_mtime_ns=100,st_ctime_ns=101,st_birthtime_ns=99)
    b=SimpleNamespace(**{**vars(a),"st_ctime_ns":102})
    # Test the Windows branch without globally changing os.name.
    monkeypatch.setattr(v3,"os",SimpleNamespace(name="nt"))
    assert v3._file_stamp(a)==v3._file_stamp(b)
    b.st_ino=3
    assert v3._file_stamp(a)!=v3._file_stamp(b)

def test_repeated_verified_reads(tmp_path):
    for i in range(100):
        p=tmp_path/f"file-{i}";p.write_bytes(b"abcdef")
        m=v3.file_manifest(str(p))
        r=v3.read_verified(str(p),3,3,m["mtime_ns"])
        assert r["eof"] and r["sha256"]==v3.hashlib.sha256(b"def").hexdigest()
