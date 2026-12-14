# KAIRO Control

**Local-first MCP tooling for AI-assisted software engineering on Windows.**

KAIRO Control connects compatible AI clients to local developer workflows through the Model Context Protocol (MCP). It combines source intelligence, desktop observation, isolated browser inspection and verified file operations in one modular service.

> Development preview. Windows only. No hosted service or security certification is claimed. Read [Security](SECURITY.md) before enabling tools.

## Implemented capabilities

| Area | Capabilities |
| --- | --- |
| Code intelligence | Python and TypeScript/JavaScript AST indexing, content-hash caches, dependency graphs |
| Verified file operations | Hash manifests, chunk verification, atomic edit preview/apply/restore, backups |
| Visual intelligence | Screen capture, OCR, visual diff, template matching and bounded GUI action sequences |
| Browser intelligence | Isolated browser inspection, DOM diagnostics and batch workflows |
| Execution infrastructure | Access profiles, process diagnostics, queues, recovery and audit logging |
| Optional integrations | Local dashboard and read-only adapter for an independently installed KAIRO Terminal |

This repository contains development source and regression tests. Private deployment configuration, credentials, logs, proprietary tunnel binaries, benchmark dumps and KAIRO Terminal source are excluded. The public distribution uses its own TypeScript dependency and disables tool registration by default.

## Quick start

Requirements: Windows, Python 3.14, Node.js 24 and npm. Run in PowerShell:

    git clone https://github.com/furyner/kairo-control.git
    cd kairo-control
    py -3.14 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
    npm ci
    Copy-Item .env.example .env
    .\.venv\Scripts\python.exe server.py

The endpoint is http://127.0.0.1:8765/mcp. The default off profile registers no tools. For a trusted local client, stop the server, review SECURITY.md, explicitly select a profile and acknowledge local access in .env. Observe is the recommended initial evaluation mode. Never expose the endpoint directly to the Internet.

## Architecture

Trusted local MCP client -> loopback server -> access profiles -> orchestration -> source intelligence, verified file operations, desktop/browser adapters, queues and diagnostics.

See [Architecture](docs/architecture.md), [Roadmap](ROADMAP.md) and [Contributing](CONTRIBUTING.md).

## Verification

A curated regression suite is defined in the Windows CI workflow. Additional tests cover Windows-specific and integration behavior; complete validation of every environment is not claimed.

## Long-term direction

KAIRO Control is moving toward a measured polyglot architecture: assign each bounded subsystem to the language and runtime best suited to its workload. Priorities include stronger permission boundaries, typed contracts, native performance for proven bottlenecks, reproducible tests and a developer SDK.

OpenAI Codex would help maintain this project through code review, migration planning, regression tests, dependency analysis, security hardening and documentation. The goal is maintainable open-source tooling that other developers can install, inspect, extend and improve.

## License

MIT. See [LICENSE](LICENSE). Third-party dependencies retain their respective licenses.
