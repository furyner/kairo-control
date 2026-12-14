"""Three isolated precommit integrity cases for staged atomic_edit."""
import pytest
from kairo_pc_full import atomic_edit as a

@pytest.mark.parametrize("case",["normal","temp_content","backup_content"])
def test_precommit_integrity(case,tmp_path,monkeypatch):
    source=tmp_path/"fixture.py"
    source.write_bytes(b"VALUE = 1\n")
    expected=a.preview(str(tmp_path),source.name,"VALUE = 1","VALUE = 2")["before_sha256"]
    original=a.write_temp
    def altered(*args,**kwargs):
        p=original(*args,**kwargs)
        if case=="temp_content":
            p.write_bytes(b"VALUE = 3\n")
        if case=="backup_content":
            next(tmp_path.glob("*.bak")).write_bytes(b"VALUE = 4\n")
        return p
    monkeypatch.setattr(a,"write_temp",altered)
    if case=="normal":
        a.apply(str(tmp_path),source.name,"VALUE = 1","VALUE = 2",expected)
        assert source.read_bytes()==b"VALUE = 2\n"
    else:
        with pytest.raises(RuntimeError):
            a.apply(str(tmp_path),source.name,"VALUE = 1","VALUE = 2",expected)
        assert source.read_bytes()==b"VALUE = 1\n"
    assert not list(tmp_path.glob(".kairo-edit-*.tmp"))
