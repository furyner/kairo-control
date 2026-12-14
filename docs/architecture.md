# Architecture

FastMCP provides the loopback service. server.py configures transport, kairo_pc_addon.py registers profile-selected tools, and kairo_pc_tools.py, kairo_pc_v3_tools.py and kairo_pc_dep_tools.py define tool contracts.

The kairo_pc_full package contains Python and TypeScript analysis, content hashing and caches, verified edits and backups, browser/desktop adapters, OCR, visual matching, queues and optional market-data diagnostics. JavaScript helpers use the pinned TypeScript compiler installed in this repository; analyzed source is data.

The dashboard is optional. KAIRO Terminal is separate and is not required for the core. Optional source diagnostics use KAIRO_TERMINAL_ROOT; market-data reading requires separately configured owner-enabled local credentials. No trading operations are provided by that adapter.

Current limitations: Windows-specific dependencies, coarse access profiles, no independent security audit and integration tests requiring an interactive environment.
