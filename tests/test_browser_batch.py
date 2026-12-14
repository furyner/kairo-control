import pytest
from kairo_pc_full.browser_intelligence import validate_batch
@pytest.mark.parametrize("urls",[[],["http://localhost"]*6,["http://localhost","file:///tmp/x"],["https://u:p@example.com"],[None],"http://localhost"])
def test_invalid(urls):
    with pytest.raises(ValueError):validate_batch(urls,"msedge",20)

def test_valid():
    validate_batch(["http://localhost:1234/a","http://localhost:1234/b"],"msedge",20)
