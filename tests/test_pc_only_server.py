"""Verify the PC-only catalogue without importing Telegram."""
import os
import subprocess
import sys
import pytest

@pytest.mark.parametrize("profile",["full","read","observe","off"])
def test_pc_only_server_profile(profile):
    code=r"""
import asyncio,sys,importlib.abc,os
class RejectTelegram(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split(".")[0] in ("telethon","qrcode"):
            raise AssertionError("Legacy dependency imported")
sys.meta_path.insert(0,RejectTelegram())
from kairo_pc_tools import PC_TOOLS
from kairo_pc_v3_tools import V3_TOOLS,profile_tools
import server
names={t.name for t in asyncio.run(server.mcp.list_tools())}
assert names=={f.__name__ for f in profile_tools(PC_TOOLS+V3_TOOLS,os.environ["KAIRO_PC_PROFILE"])}
assert len(names)=={"full":67,"read":38,"observe":10,"off":0}[os.environ["KAIRO_PC_PROFILE"]]
assert ("pc_dep_graph" in names)==(os.environ["KAIRO_PC_PROFILE"] in ("full","read"))
assert all(n.startswith("pc_") for n in names)
assert server.mcp.name=="KAIRO Control"
assert server.mcp.settings.host=="127.0.0.1"
assert not any(x.startswith("telethon") for x in sys.modules)
"""
    env={k:v for k,v in os.environ.items() if not k.startswith("TG_")}
    env["KAIRO_PC_PROFILE"]=profile
    env["KAIRO_PC_TOOLS_ENABLED"]="1"
    env["KAIRO_FULL_ACCESS"]="I_ACCEPT_FULL_PC_ACCESS"
    result=subprocess.run([sys.executable,"-c",code],env=env,capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr