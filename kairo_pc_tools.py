"""PC tools added to an existing Telegram FastMCP instance, no second MCP server."""
from __future__ import annotations
from kairo_pc_full import core
try:
    from mcp.server.fastmcp import Image
except ImportError:
    from mcp.server.mcpserver import Image

def pc_status() -> dict:
    """Check current Windows account, desktop, access mode and environment."""
    return core.status()

def pc_powershell(command: str, cwd: str='', timeout: int=120) -> dict:
    """Run any PowerShell script/command in the current Windows user context; no tool-level confirmation."""
    return core.run(command, shell='powershell', cwd=cwd, timeout=timeout)

def pc_command(command: str, shell: str='powershell', cwd: str='', timeout: int=120) -> dict:
    """Run arbitrary PowerShell/cmd/Python commands, return stdout, stderr, exit code."""
    return core.run(command, shell=shell, cwd=cwd, timeout=timeout)

def pc_background_start(command: str, shell: str='powershell', cwd: str='') -> dict:
    """Start a build, test, or script in the background; returns job ID for querying later."""
    return core.start_job(command, shell=shell, cwd=cwd)

def pc_background_status(job_id: str, tail_chars: int=15000) -> dict:
    """Get status/exit code and latest stdout/stderr of a background job."""
    return core.job_status(job_id, tail_chars)

def pc_list_directory(path: str, recursive: bool=False, limit: int=200) -> dict:
    """List any accessible Windows directory, including Desktop, drives or project folders."""
    return core.list_dir(path, recursive, limit)

def pc_find_files(path: str, glob: str='*', recursive: bool=True, limit: int=200) -> dict:
    """Search any accessible directory for matching file names, including recursively."""
    return core.find_files(path, glob, recursive, limit)

def pc_read_text(path: str, max_chars: int=50000, encoding: str='utf-8') -> dict:
    """Read content from any accessible text/code/log file."""
    return core.read_text(path, max_chars, encoding)

def pc_write_text(path: str, text: str, append: bool=False) -> dict:
    """Create or modify any file (with automatic backup on replacement)."""
    return core.write_text(path, text, append)

def pc_read_binary_chunk(path: str, offset: int=0, count: int=60000) -> dict:
    """Transfer binary file to agent in base64 chunks; client must reconstruct attachments separately."""
    return core.read_bytes(path, offset, count)

def pc_write_binary_chunk(path: str, base64_data: str, append: bool=False) -> dict:
    """Save binary data (e.g., generated images) from base64 chunks on the user's desktop."""
    return core.write_bytes(path, base64_data, append)

def pc_file_action(action: str, source: str, destination: str='') -> dict:
    """Create directory, copy/move files or folders, or delete paths; no extra tool prompts."""
    return core.file_action(action, source, destination)

def pc_zip(paths: list[str], target_zip: str) -> dict:
    """Bundle selected files/folders into a ZIP on the PC for retrieval."""
    return core.archive(paths, target_zip)

def pc_launch_app(executable: str, args: list[str] | None=None, cwd: str='') -> dict:
    """Start a Windows executable as the current user; a GUI can appear in the desktop session."""
    return core.launch(executable, args, cwd)

def pc_processes(query: str='', limit: int=100) -> dict:
    """Find running processes."""
    return core.processes(query, limit)

def pc_terminate(pid: int, tree: bool=True) -> dict:
    """Request termination of a running process and optionally children."""
    return core.kill(pid, tree)

def pc_screenshot() -> Image:
    """Capture the current interactive Windows desktop and return it as an MCP image."""
    return Image(path=core.screenshot())

def pc_gui(action: str, x: int=0, y: int=0, text: str='', key: str='', seconds: float=0.2) -> dict:
    """Use GUI mouse and keyboard: click, double_click, move, type, hotkey, press, scroll."""
    return core.ui(action, x, y, text, key, seconds)

def pc_audit(limit: int=50) -> dict:
    """View recent tool actions without logging sensitive contents."""
    return core.history(limit)

PC_TOOLS = (
    pc_status,
    pc_powershell,
    pc_command,
    pc_background_start,
    pc_background_status,
    pc_list_directory,
    pc_find_files,
    pc_read_text,
    pc_write_text,
    pc_read_binary_chunk,
    pc_write_binary_chunk,
    pc_file_action,
    pc_zip,
    pc_launch_app,
    pc_processes,
    pc_terminate,
    pc_screenshot,
    pc_gui,
    pc_audit,
)
