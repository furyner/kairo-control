"""Attach PC tools to the existing local KAIRO Control FastMCP server.

This code intentionally does not start a second MCP server or tunnel and does
not create/modify/store tunnel credentials.
"""
import os
import inspect
import time
from kairo_pc_full import core
from functools import wraps, partial
from typing import get_type_hints
import anyio
from kairo_pc_tools import PC_TOOLS
from kairo_pc_v3_tools import V3_TOOLS, profile_tools, OBSERVE

# Only tools with no external writes or audit-log side effects belong here.
# File reads and directory listing currently write to the KAIRO audit log,
# so they are deliberately not marked read-only.
READ_ONLY_PC_TOOLS = frozenset({
    "pc_status",
    "pc_processes",
    "pc_audit",
    "pc_compare_frames",
    "pc_visual_burst",
    "pc_ocr_region",
})


def _offload_pc_tool(fn):
    # FastMCP 1.x invokes synchronous functions directly on its event loop.
    # Keep blocking PC operations off that loop while preserving tool schemas.
    @wraps(fn)
    async def wrapped(*args, **kwargs):
        started=time.monotonic()
        try:
            result=await anyio.to_thread.run_sync(partial(fn,*args,**kwargs))
        except Exception as e:
            if fn.__name__ not in OBSERVE and fn.__name__ not in READ_ONLY_PC_TOOLS:
                core._log("mcp_tool",tool=fn.__name__,success=False,error_type=type(e).__name__,
                          duration_ms=round((time.monotonic()-started)*1000))
            raise
        if fn.__name__ not in OBSERVE and fn.__name__ not in READ_ONLY_PC_TOOLS:
            core._log("mcp_tool",tool=fn.__name__,success=True,duration_ms=round((time.monotonic()-started)*1000))
        return result

    wrapped.__signature__ = inspect.signature(fn, eval_str=True)
    wrapped.__annotations__ = get_type_hints(fn)
    return wrapped


def register_pc_tools(mcp):
    """Register tools on the existing KAIRO Control FastMCP instance."""
    if os.environ.get("KAIRO_PC_TOOLS_ENABLED", "1") == "0":
        return 0
    profile = os.environ.get("KAIRO_PC_PROFILE", "off")
    if profile != "off" and os.environ.get("KAIRO_FULL_ACCESS") != "I_ACCEPT_FULL_PC_ACCESS":
        raise PermissionError("Explicit local access opt-in required; see SECURITY.md")
    selected = profile_tools(PC_TOOLS + V3_TOOLS, profile)
    for original in selected:
        fn = _offload_pc_tool(original)
        if fn.__name__ in READ_ONLY_PC_TOOLS or fn.__name__ in OBSERVE - {"pc_diagnostics"}:
            mcp.tool(annotations={"readOnlyHint": True, "openWorldHint": False})(fn)
        elif fn.__name__ in {"pc_screen_observe","pc_visual_map"}:
            mcp.tool(structured_output=False)(fn)
        else:
            mcp.tool()(fn)
    return len(selected)
