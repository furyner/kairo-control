import hashlib
import pytest
from kairo_pc_full import v3

@pytest.mark.parametrize("change",[
    {"size":True},{"size":-1},{"size":v3.MAX_FILE+1},
    {"sha256":"invalid"},{"name":"CON"},{"completed":True},None])
def test_invalid_persisted_upload_meta(tmp_path,monkeypatch,change):
    monkeypatch.setattr(v3,"ROOT",tmp_path)
    monkeypatch.setattr(v3,"EXPORTS",tmp_path/"exports")
    uid=v3.upload_begin("fixture.bin",0,hashlib.sha256(b"").hexdigest())["upload_id"]
    path=tmp_path/"uploads"/uid/"meta.json"
    initial=v3.load(path)
    v3.atomic_json(path,{**initial,**change} if change is not None else {"name":"fixture.bin","size":0})
    for fn in (v3.upload_status,v3.upload_finish):
        with pytest.raises(ValueError):
            fn(uid)
    assert (path.parent/"part").stat().st_size==0

def test_boolean_size_rejected(tmp_path,monkeypatch):
    monkeypatch.setattr(v3,"ROOT",tmp_path)
    with pytest.raises(ValueError):
        v3.upload_begin("fixture.bin",True,hashlib.sha256(b"x").hexdigest())


@pytest.mark.parametrize("case",["duplicate_size","large_metadata","invalid_utf8"])
def test_upload_metadata_encoding_and_budget(tmp_path,monkeypatch,case):
    monkeypatch.setattr(v3,"ROOT",tmp_path)
    monkeypatch.setattr(v3,"EXPORTS",tmp_path/"exports")
    uid=v3.upload_begin("fixture.bin",0,hashlib.sha256(b"").hexdigest())["upload_id"]
    path=tmp_path/"uploads"/uid/"meta.json"
    raw=path.read_bytes()
    if case=="duplicate_size":
        path.write_bytes(b'{"size":1,'+raw.lstrip()[1:])
    elif case=="large_metadata":
        path.write_bytes(b" "*8193+raw)
    else:
        path.write_bytes(b"\xff"+raw)
    for fn in (v3.upload_status,v3.upload_finish):
        with pytest.raises(ValueError):
            fn(uid)
    assert (path.parent/"part").stat().st_size==0
