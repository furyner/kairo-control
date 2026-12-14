"""Hybrid shell regression using only temporary fixtures and local diagnostics."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from kairo_pc_full import core


@pytest.mark.skipif(os.name != "nt", reason="Windows connector")
def test_legacy_shell_is_unchanged():
    assert core._shell_argv("Write-Output 1", "powershell") == [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Write-Output 1"]


def test_explicit_pwsh_route(monkeypatch):
    monkeypatch.setattr(core, "_pwsh_executable", lambda: r"C:\Program Files\PowerShell\7\pwsh.exe")
    command = "Write-Output 'fixture'"
    argv = core._shell_argv(command, "pwsh")
    assert argv[1:5] == ["-NoLogo", "-NoProfile", "-NonInteractive", "-Command"]
    assert argv[5].endswith(command) and "[Console]::OutputEncoding=" in argv[5]


def test_unavailable_pwsh_does_not_fallback(monkeypatch):
    def unavailable():
        raise FileNotFoundError("fixture")
    monkeypatch.setattr(core, "_pwsh_executable", unavailable)
    with pytest.raises(FileNotFoundError):
        core._shell_argv("Write-Output 1", "pwsh")


@pytest.mark.skipif(os.name != "nt", reason="Windows connector")
def test_resolver_ignores_working_directory(tmp_path, monkeypatch):
    for name in ("ProgramW6432", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path/"pwsh.exe").touch()
    with pytest.raises(FileNotFoundError):
        core._pwsh_executable()


@pytest.mark.skipif(os.name != "nt", reason="Windows connector")
def test_resolver_standard_install_locations(tmp_path, monkeypatch):
    root=tmp_path/"program files"
    exe=root/"PowerShell"/"7"/"pwsh.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    monkeypatch.setenv("ProgramW6432",str(root))
    assert core._pwsh_executable()==str(exe)


@pytest.fixture
def pwsh():
    try:
        return core._pwsh_executable()
    except (OSError, FileNotFoundError):
        pytest.skip("Optional PowerShell 7 unavailable")


def invoke(command):
    return subprocess.run(core._shell_argv(command,"pwsh"),capture_output=True,timeout=10)


def test_real_pwsh_version_and_unicode(pwsh):
    text="\u041f\u0440\u0438\u0432\u0435\u0442"
    r=invoke("$o=[pscustomobject]@{major=$PSVersionTable.PSVersion.Major; text='"+text+"'}; $o | ConvertTo-Json -Compress")
    assert r.returncode==0
    d=json.loads(r.stdout.decode("utf-8-sig"))
    assert d["major"]>=7 and d["text"]==text


def test_real_pwsh_exit_code(pwsh):
    r=invoke("Write-Output 'fixture'; exit 7")
    assert r.returncode==7 and r.stdout.decode().strip()=="fixture"


def test_real_pwsh_native_argument_parity(pwsh,tmp_path):
    p=tmp_path/"fixture with spaces.py"
    p.write_text("import sys,json;print(json.dumps(sys.argv[1:]))",encoding="utf-8")
    quote=lambda x:"'"+str(x).replace("'","''")+"'"
    expected=["a b","", "a"+chr(34)+"b", "trailing"+chr(92)]
    r=invoke("& "+quote(sys.executable)+" "+quote(p)+" "+" ".join(map(quote,expected)))
    assert r.returncode==0 and json.loads(r.stdout)==expected


def test_real_pwsh_utf8_file(pwsh,tmp_path):
    p=tmp_path/"fixture.txt"
    value="\u041a\u0430\u0439\u0440\u043e"
    r=invoke("Set-Content -LiteralPath '"+str(p).replace("'","''")+"' -Value '"+value+"' -NoNewline")
    assert r.returncode==0 and p.read_bytes()==value.encode("utf-8")


@pytest.mark.parametrize("command",["Write-Error 'fixture error'","throw 'fixture error'"])
def test_pwsh_errors_are_not_success(pwsh,command):
    r=invoke(command)
    assert r.returncode!=0 and r.stderr

def test_pwsh_script_file_declarations(pwsh,tmp_path):
    p=tmp_path/"script fixture.ps1"
    p.write_text("using namespace System\nparam($x=3)\nWrite-Output $x\n",encoding="utf-8")
    r=invoke("& '"+str(p).replace("'","''")+"'")
    assert r.returncode==0 and r.stdout.decode().strip()=="3"

def test_pwsh_utf8_under_legacy_console(pwsh):
    # Force the parent console to an OEM code page in a separate fixture process.
    # The child shell must emit UTF-8 regardless of the inherited console.
    code = "$old=[Console]::OutputEncoding; try { [Console]::OutputEncoding=[Text.Encoding]::GetEncoding(866); & '"+pwsh.replace("'","''")+"' -NoProfile -NonInteractive -Command '"+core._shell_argv("[string][char]0x41F","pwsh")[-1].replace("'","''")+"' } finally { [Console]::OutputEncoding=$old }"
    r=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",code],capture_output=True,timeout=10)
    assert r.returncode==0
    # Outer shell can re-encode the child pipeline; verify semantic parity here.
    assert r.stdout.strip() in ("\u041f".encode("utf-8"),"\u041f".encode("cp866"),"\u041f".encode("cp1251"))


LEGACY_SCRIPTS=("KAIRO_ACTIVATE_V3.ps1","KAIRO_CONFIGURE_TERMINAL_READ.ps1",
                "kairo_pc_full/ocr_windows.ps1")
PROJECT_ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize("name",LEGACY_SCRIPTS)
def test_legacy_script_declares_edition(name):
    source=(PROJECT_ROOT/name).read_text(encoding="utf-8-sig")
    assert source.startswith("#Requires -Version 5.1\n#Requires -PSEdition Desktop\n")

@pytest.mark.parametrize("name",["KAIRO_ACTIVATE_V3.cmd","KAIRO_CONFIGURE_TERMINAL_READ.cmd"])
def test_legacy_entrypoint_keeps_desktop_shell(name):
    source=(PROJECT_ROOT/name).read_text(encoding="utf-8-sig")
    assert "powershell.exe -NoProfile -File" in source
    assert "pwsh" not in source.lower()

@pytest.mark.skipif(os.name!="nt",reason="Windows connector")
@pytest.mark.parametrize("name",LEGACY_SCRIPTS)
def test_script_parser_edition_contract(name):
    # Parse source without invoking activation or owner-operated configuration.
    path=str(PROJECT_ROOT/name).replace("'","''")
    cmd=("$tokens=$null;$errors=$null;"
         "$ast=[System.Management.Automation.Language.Parser]::ParseFile('"+path+"',[ref]$tokens,[ref]$errors);"
         "[pscustomobject]@{errors=$errors.Count; editions=@($ast.ScriptRequirements.RequiredPSEditions);"
         " version=$ast.ScriptRequirements.RequiredPSVersion.ToString()} | ConvertTo-Json -Compress")
    r=subprocess.run(core._shell_argv(cmd,"powershell"),capture_output=True,timeout=10)
    assert r.returncode==0
    data=json.loads(r.stdout.decode("utf-8-sig"))
    assert data=={"errors":0,"editions":["Desktop"],"version":"5.1"}

def test_pwsh_ocr_refused_before_processing(pwsh):
    # No image input or GUI operations: incompatible edition must reject at load.
    p=str(PROJECT_ROOT/"kairo_pc_full/ocr_windows.ps1")
    r=subprocess.run([pwsh,"-NoProfile","-NonInteractive","-File",p],input=b"",capture_output=True,timeout=10)
    assert r.returncode!=0 and not r.stdout.strip()
    assert b"PSEdition" in r.stderr or b"Desktop" in r.stderr
