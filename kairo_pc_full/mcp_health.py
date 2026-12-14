"""Bounded local MCP protocol check. Never prints tool content or credentials."""
import json
import sys
import os
from pathlib import Path
from dotenv import load_dotenv
import urllib.request
import urllib.error

URL = None
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
headers = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}

def rpc(method, params=None, ident=1):
    body = {'jsonrpc': '2.0', 'method': method}
    if ident is not None:
        body['id'] = ident
    if params is not None:
        body['params'] = params
    req = urllib.request.Request(URL, json.dumps(body).encode(), headers)
    with opener.open(req, timeout=12) as response:
        if response.headers.get('Mcp-Session-Id'):
            headers['Mcp-Session-Id'] = response.headers['Mcp-Session-Id']
        data = response.read()
        if not data:
            return {}
        if response.headers.get('Content-Type', '').startswith('text/event-stream'):
            data = next(x[6:] for x in data.splitlines() if x.startswith(b'data: '))
        result = json.loads(data)
        if 'error' in result:
            raise RuntimeError('JSON-RPC error')
        return result.get('result', {})

def expected_catalogue():
    from kairo_pc_tools import PC_TOOLS
    from kairo_pc_v3_tools import V3_TOOLS, profile_tools
    profile = os.getenv("KAIRO_PC_PROFILE", "off")
    selected = profile_tools(PC_TOOLS + V3_TOOLS, profile)
    if os.getenv("KAIRO_PC_TOOLS_ENABLED", "1") == "0":
        selected = ()
    return profile, {f.__name__ for f in selected}

def check():
    global URL
    load_dotenv(Path.cwd() / ".env")
    port = int(os.getenv("MCP_PORT", "8765"))
    if not 1 <= port <= 65535:
        raise ValueError("Invalid MCP port")
    URL = f"http://127.0.0.1:{port}/mcp"
    profile, expected = expected_catalogue()
    init = rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                              'clientInfo': {'name': 'kairo-launcher-probe', 'version': '4.0'}})
    if init.get('serverInfo', {}).get('name') != 'KAIRO Control':
        raise RuntimeError('Unexpected MCP server identity')
    headers['MCP-Protocol-Version'] = init['protocolVersion']
    rpc('notifications/initialized', ident=None)
    tools = rpc('tools/list', ident=2).get('tools', [])
    names = [t['name'] for t in tools]
    if len(names) != len(expected) or set(names) != expected:
        raise RuntimeError('MCP catalogue differs from configured profile')
    status_result = 'not registered by configuration'
    if 'pc_status' in expected:
        status = rpc('tools/call', {'name': 'pc_status', 'arguments': {}}, ident=3)
        if status.get('isError'):
            raise RuntimeError('pc_status returned error')
        data = status.get("structuredContent")
        if not isinstance(data,dict) or "mode" not in data:
            data = json.loads(status["content"][0]["text"])
        if data.get("mode") != profile:
            raise RuntimeError("Unexpected access profile")
        status_result = "ok"
    print(json.dumps({'ok': True, 'protocol': init['protocolVersion'], 'tools': len(tools),
                      'profile': profile, 'pc_status': status_result}))

def main():
    try:
        check()
    except Exception as exc:
        print(json.dumps({'ok': False, 'error_type': type(exc).__name__}))
        return 1
    finally:
        if URL and headers.get('Mcp-Session-Id'):
            try:
                with opener.open(urllib.request.Request(URL, headers=headers, method='DELETE'), timeout=2):
                    pass
            except Exception:
                pass
    return 0

if __name__ == "__main__":
    sys.exit(main())
