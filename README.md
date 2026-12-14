# KAIRO Control

**Local-first, open-source MCP infrastructure for AI-assisted software engineering and controlled desktop automation.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Windows regression](https://github.com/furyner/kairo-control/actions/workflows/ci.yml/badge.svg)](https://github.com/furyner/kairo-control/actions/workflows/ci.yml)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D4)](#getting-started)
[![Status](https://img.shields.io/badge/status-development%20preview-orange)](#project-status)

[Overview](#overview) · [Current capabilities](#current-capabilities) · [Architecture](#current-architecture) · [Getting started](#getting-started) · [Development vision](#development-vision-and-roadmap) · [Security](#security-and-privacy) · [Contributing](#contributing)

> **Development preview:** the current implementation targets Windows. It is intended for trusted local environments and has not undergone an independent security audit. Tool registration is disabled by default. Read [SECURITY.md](SECURITY.md) before enabling any access profile.

## Overview

KAIRO Control is a modular service that connects compatible AI clients to local software engineering workflows through the [Model Context Protocol (MCP)](https://modelcontextprotocol.io/).

AI coding assistants can reason about code, but many real development tasks also require inspecting a running application, understanding an unfamiliar repository, checking whether a file changed, comparing UI states, or investigating a failing process. These operations often require separate tools, repeated context collection and manual handoffs.

KAIRO Control brings these capabilities together behind a common tool interface. Its purpose is not to replace an AI model, IDE, operating system or version control system. It provides the execution and observation layer that allows a trusted AI client to work with them more systematically.

### Mission

Build an extensible, inspectable and measurable open-source foundation for AI-assisted development, where local operations are observable, changes can be verified, failures are explicit, and access remains under the operator's control.

The long-term objective is to make this infrastructure useful beyond its original development environment: independent developers, maintainers, tool builders, QA engineers and researchers should be able to install it, understand its behavior, adapt its components and contribute improvements.

### Design principles

- **Local-first:** processing and execution should remain local where practical; no mandatory hosted service.
- **Explicit authority:** access must be deliberately granted, with increasingly granular permission boundaries as the project matures.
- **Structured observations:** prefer machine-readable source, file and UI information over guesses.
- **Verifiable changes:** use hashes, previews, backups and postconditions where implemented.
- **Bounded operations:** expose limits, partial results and errors rather than silently presenting incomplete information as complete.
- **Interoperability:** use documented MCP contracts instead of tying the core to a single AI vendor.
- **Measured engineering:** improve correctness, latency, resource consumption and maintainability using reproducible tests.

## Project status

The repository contains the working development source, automated tests, dependency lockfiles and documentation. It is an early public distribution of a project originally developed for local use.

| Item | Current state |
| --- | --- |
| Platform | Windows |
| Core implementation | Python with JavaScript/Node.js and PowerShell helpers |
| Interface | MCP over local Streamable HTTP |
| Tool catalogue | 67 tools in FULL, 38 in READ, 10 in OBSERVE, 0 in OFF, as checked by catalogue regression tests |
| Verification | 138 selected regression tests passed locally during preparation of the initial public snapshot; the initial Windows CI workflow also succeeded |
| License | MIT |
| Security posture | Development preview; explicit local opt-in, coarse access profiles, no independent security certification |
| Public adoption | Early-stage project; community adoption and external compatibility are not yet established |

See the live [GitHub Actions results](https://github.com/furyner/kairo-control/actions) for current CI status. The test count above describes the initial selected regression suite, not every test or every runtime environment.

Private deployment configuration, credentials, local logs, cached data, virtual environments, dependency folders, proprietary tunnel binaries and the separate KAIRO Terminal source are intentionally excluded from this distribution.

## Current capabilities

The following subsystems are represented in the published source. Their availability depends on the configured access profile, installed dependencies and runtime environment.

### 1. MCP integration and execution layer

The server registers structured tools for a compatible client. The client supplies tool arguments; the server selects the appropriate implementation and returns the result. Blocking operations are offloaded from the MCP event loop where implemented.

This separation allows AI reasoning to remain in the client while local implementation details stay in the service. Access profiles determine which tools are exposed. The default configuration exposes none.

Key source: [server.py](server.py), [kairo_pc_addon.py](kairo_pc_addon.py), [kairo_pc_tools.py](kairo_pc_tools.py), [kairo_pc_v3_tools.py](kairo_pc_v3_tools.py).

### 2. Source code intelligence

Python and TypeScript/JavaScript source analysis uses abstract syntax trees (ASTs) to identify symbols, source locations and syntactic imports. This helps a client navigate larger repositories without reading every file in full.

Content-hash-based metadata caching avoids unnecessary repeated parsing when inputs have not changed. Dependency analysis builds on source inspection to identify relationships between files and support investigation of potential change impact.

The public distribution installs its own pinned TypeScript compiler; the separate KAIRO Terminal project is not required for this feature. Scans have explicit size, time and result limits. Syntactic indexing is not equivalent to complete semantic analysis, type checking or proof of runtime behavior.

Key source: [project_index.py](kairo_pc_full/project_index.py), [ts_index.py](kairo_pc_full/ts_index.py), [ts_cache.py](kairo_pc_full/ts_cache.py), [dep_graph.py](kairo_pc_full/dep_graph.py), [test_impact.py](kairo_pc_full/test_impact.py).

### 3. Verified file operations

The file layer supports directory inspection, file manifests, chunked transfers, hash verification, backup-related operations and atomic edit workflows.

For supported edits, a preview describes the proposed change and its content identity. Application can check the expected hash before replacing the file, helping detect stale input. Backup and restore functions support recovery when changes need to be reversed.

These mechanisms reduce accidental corruption and make selected changes easier to review. They do not provide a filesystem sandbox or eliminate every race involving external writers.

Key source: [atomic_edit.py](kairo_pc_full/atomic_edit.py), [core.py](kairo_pc_full/core.py), [v3.py](kairo_pc_full/v3.py).

### 4. Visual intelligence and desktop observation

The visual subsystem combines screen capture, Windows UI Automation metadata, OCR, frame comparisons, visual maps, template matching and adaptive template matching.

The goal is to help a client understand a graphical application when source code alone cannot describe its current state. Visual comparison can support UI regression investigation, while OCR and accessibility information can provide additional context for visible elements.

A bounded GUI action engine supports explicitly ordered operations and final postconditions. It is not a universal autonomous interface recognizer. Desktop focus, display scaling, custom-rendered controls, OCR quality and transient UI changes can affect results.

Key source: [screen_v4.py](kairo_pc_full/screen_v4.py), [ocr_engine.py](kairo_pc_full/ocr_engine.py), [visual_diff.py](kairo_pc_full/visual_diff.py), [visual_map.py](kairo_pc_full/visual_map.py), [visual_template.py](kairo_pc_full/visual_template.py), [action_v4.py](kairo_pc_full/action_v4.py).

### 5. Browser intelligence

Browser adapters use isolated browser contexts for supported inspection workflows. Capabilities include DOM diagnostics, element observations, page and console diagnostics, browser inventory and batched inspections.

This is intended for web development and reproducible debugging: inspect a test page, investigate rendering problems, compare browser behavior or collect structured observations.

The isolated browser workflows do not automatically attach to personal authenticated browser profiles. Support for particular browsers, complex embedded frames and dynamically rendered interfaces requires environment-specific verification.

Key source: [browser_intelligence.py](kairo_pc_full/browser_intelligence.py), [desktop_v3.py](kairo_pc_full/desktop_v3.py).

### 6. Task execution, monitoring and recovery

The execution subsystem includes process diagnostics, background job handling, queue operations, batch inspection, resource monitoring and audit logging. These mechanisms provide visibility into local operations rather than treating execution as a black box.

The optional dashboard presents local operational information. Queue status and diagnostic results can help a client distinguish completed work, incomplete work and failures.

Cancellation, cleanup and recovery have implementation-specific limits. The project does not claim that every interrupted external operation is reversible or that arbitrary commands are safely isolated.

Key source: [queue_v3.py](kairo_pc_full/queue_v3.py), [batch.py](kairo_pc_full/batch.py), [worker.py](kairo_pc_full/worker.py), [kairo_dashboard.py](kairo_dashboard.py).

### 7. Optional application adapters

KAIRO Control includes a narrow read-only integration for an independently installed KAIRO Terminal and offline market-data validation utilities. The integration illustrates how domain-specific applications can expose structured capabilities without embedding their entire source in the MCP service.

Terminal market-data access requires separate owner-enabled local configuration. The adapter does not provide trading operations. KAIRO Terminal is not needed to run the core service.

Key source: [terminal_contract.py](kairo_pc_full/terminal_contract.py), [terminal_read.py](kairo_pc_full/terminal_read.py), [market_validation.py](kairo_pc_full/market_validation.py).

## Current architecture

```mermaid
flowchart TD
    Client["Trusted AI / MCP client"] --> MCP["Local MCP server"]
    MCP --> Profiles["Access profile and explicit opt-in"]
    Profiles --> Core["Python orchestration and tool adapters"]
    Core --> Code["Source intelligence"]
    Core --> Files["Verified file operations"]
    Core --> Visual["Visual and desktop observation"]
    Core --> Browser["Isolated browser workflows"]
    Core --> Jobs["Queues, monitoring and diagnostics"]
    Core --> App["Optional application adapters"]
    Code --> TS["Pinned TypeScript compiler / Node.js"]
    Visual --> Windows["Windows APIs / OCR helpers"]
    Jobs --> Audit["Local operational records"]
```

| Layer | Responsibility |
| --- | --- |
| Transport | MCP requests, tool schemas and responses |
| Access configuration | Select exposed tools and require local opt-in |
| Orchestration | Dispatch operations and coordinate implementations |
| Domain modules | Source analysis, files, browser, visual and task operations |
| Runtime adapters | Node.js compiler helpers and Windows-specific services |
| Verification | Regression tests, file identity checks, diagnostics and applicable postconditions |

See [Architecture notes](docs/architecture.md) for the repository's baseline architecture.

### Intended usage examples

- A maintainer investigates an unfamiliar module by combining symbol indexing and dependency analysis before reviewing a proposed change.
- A UI developer compares captured application states to investigate a visual regression.
- A web developer inspects a locally hosted test page and its browser diagnostics.
- A developer verifies a proposed file edit against the expected content hash and reviews the resulting change.
- A tool builder studies how a domain-specific adapter can expose a bounded interface through MCP.

These examples describe workflows supported by the available components, not guarantees of end-to-end autonomy.

## Getting started

### Requirements

Windows, Git, Python 3.14, Node.js 24 and npm. Some desktop features require an interactive Windows session; browser inspection requires an installed supported browser.

Run in PowerShell:

```powershell
git clone https://github.com/furyner/kairo-control.git
cd kairo-control
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
npm ci
Copy-Item .env.example .env
.\.venv\Scripts\python.exe server.py
```

Default endpoint: `http://127.0.0.1:8765/mcp`.

The default OFF profile registers no tools. To evaluate a trusted local client, first stop the service, read [SECURITY.md](SECURITY.md), explicitly choose a profile and acknowledge local access in the configuration. OBSERVE is the recommended initial evaluation profile.

| Profile | Exposed capabilities |
| --- | --- |
| OFF | No tools |
| OBSERVE | Operational diagnostics and observation |
| READ | Includes source, file and screen inspection |
| FULL | Includes powerful local execution and modification operations |

Profiles are coarse tool filters, not isolation boundaries. Loopback binding is not authentication. Do not publish or directly forward the unauthenticated endpoint to the Internet.

### Verification

The following curated regression command mirrors the initial Windows CI test selection:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_project_index.py tests/test_ts_index.py tests/test_ts_cache.py tests/test_ts_dependencies.py tests/test_dep_graph.py tests/test_market_validation.py tests/test_visual_diff.py tests/test_terminal_contract.py tests/test_pc_only_server.py
```

Other tests cover additional behaviors and environment-specific integrations. Running live desktop or integration tests requires reviewing their prerequisites and using a dedicated test environment.

## Development vision and roadmap

The project is intended to evolve from a Windows-focused MCP toolkit into modular infrastructure for reliable AI-assisted software engineering. The roadmap below separates planned work from exploratory directions. None of these proposed capabilities should be interpreted as already implemented.

Priorities: **P0** = security and reliable foundations; **P1** = core engineering improvements; **P2** = ecosystem growth and research. Priorities are proposed, not release-date commitments.

### 1. Hybrid / polyglot architecture (P1)

**Why:** different workloads have different requirements. A single language is convenient for orchestration but may not be optimal for native desktop integration, CPU-intensive image processing or compiler tooling.

**Plan:** progressively redesign individual bounded components in the language best suited to their actual workload. Preserve existing behavior and MCP compatibility rather than rewriting everything at once.

| Candidate technology | Proposed responsibility | Why it may be suitable |
| --- | --- | --- |
| Python | MCP orchestration, workflow composition, high-level adapters, testing | Readable coordination logic, flexible integration and AI ecosystem |
| Rust | Profiled CPU-intensive hashing, image comparison, bounded parsers, queue primitives | Memory safety, native performance and concurrency |
| C# / .NET | Windows UI Automation, accessibility and native OS adapters | Mature Windows interoperability and typed platform APIs |
| TypeScript / Node.js | Browser tooling, web interfaces, JS/TS compiler integration and extension APIs | Native web ecosystem and typed interfaces |
| PowerShell | Installation, diagnostics and lifecycle administration | Windows-native administration; not the default for hot paths |
| C++ | Selective GPU or native library integrations only where justified | Access to specialized native ecosystems, with additional safety review |

**Proposed data flow:** a versioned MCP request enters the orchestration layer; a bounded operation is dispatched to a suitable worker; a typed result reports output, timing, status and errors. Workers should have explicit resource and permission boundaries. Interface formats and IPC mechanisms will be selected after prototyping and review.

**Validation:** baseline each subsystem, prototype alternatives, run behavioral parity tests, measure p50/p95 latency, throughput, CPU, memory and failure recovery, then adopt a replacement only when benefits justify added packaging and maintenance cost. Maintain rollback paths. Language choices are candidates, not fixed commitments.

### 2. Capability-based security and privacy (P0)

**Current gap:** access profiles are coarse and the local HTTP transport is not independently authenticated.

**Plan:** introduce granular permissions for workspaces, tools and operation types; design authenticated local communication; improve consent boundaries for sensitive operations; add secret-aware logging, safer handling of untrusted content, and explicit separation between observation and modification.

**Expected value:** enable narrower access for everyday development and make security assumptions easier to inspect. Future remote connectivity, if pursued, must depend on reviewed authentication and authorization rather than direct exposure of the existing endpoint.

**Validation:** negative permission tests, denied-path tests, session-boundary checks, log-redaction tests, threat modeling, dependency review and independent review where available.

### 3. Advanced code intelligence (P1)

**Current gap:** AST and dependency analysis provide valuable structural information, but do not cover all semantic relationships, dynamic imports or language ecosystems.

**Plan:** extend symbol resolution, references, call relationships, module resolution, test-impact analysis and incremental indexing. Evaluate language server integration and adapters for Rust, C#, C++, Go and other languages according to demand. Consider workspace-scoped indexes with explicit invalidation and optional local semantic search.

**Expected value:** help maintainers understand unfamiliar code, locate relevant tests, estimate change scope and reduce redundant context collection.

**Validation:** compare results against compiler or language-server references and synthetic fixtures; track accuracy, coverage, cache correctness, partial-result reporting and resource usage. Avoid representing static predictions as proof of runtime behavior.

### 4. Visual intelligence and accessibility (P1)

**Current gap:** screen capture, OCR and UI metadata are sensitive to timing, display configuration and custom controls.

**Plan:** improve frame consistency, DPI and multi-monitor mapping, accessibility-tree reconciliation, visual change detection, OCR confidence reporting and adaptive template matching. Explore optional accelerated image processing and local vision models when they improve verified results.

**Expected value:** more reproducible UI diagnostics, fewer stale observations, and more useful feedback during visual regression testing.

**Validation:** synthetic UI fixtures, display-scaling matrices, OCR accuracy measurements, screenshot comparison datasets and explicit tests for stale or ambiguous observations. Uncertain results should be surfaced rather than triggering unverified actions.

### 5. Browser intelligence and web QA (P1)

**Current gap:** dynamic pages, nested frames, browser differences and asynchronous state can make UI diagnostics incomplete.

**Plan:** improve DOM and accessibility-tree correlation, iframe-aware inspection, page lifecycle handling, browser compatibility and console/network diagnostic summaries for authorized test environments. Add reproducible page-state captures and local web QA scenarios.

**Expected value:** more reliable debugging of modern web applications and fewer manual browser inspection steps.

**Validation:** local test websites with dynamic content, nested frames and known failures; cross-browser test matrices; resource cleanup and timeout tests. Personal authenticated sessions remain outside isolated test workflows unless separately supported through explicit consent and reviewed boundaries.

### 6. Performance, caching and resource management (P1)

**Current gap:** repeated parsing, image operations, browser startup and serialization can introduce latency and resource overhead.

**Plan:** profile hot paths, optimize bounded caches and batching, evaluate native workers, reduce redundant data transfers, and improve process startup and idle resource consumption. Introduce representative benchmark suites with cold and warm runs.

**Expected value:** responsive interaction with AI clients and more predictable operation on ordinary developer machines.

**Validation:** publish reproducible p50/p95 latency, throughput, peak and idle RAM, CPU usage, cache-hit behavior and regression comparisons. No speedup is promised before measurement.

### 7. Reliable workflows, task queues and recovery (P1)

**Current gap:** long-running tasks can fail, time out or leave external state partially changed.

**Plan:** strengthen task lifecycle modeling, bounded concurrency, cancellation, dependency-aware scheduling, checkpoints, explicit failure classification and cleanup. Evaluate durable job metadata and replayable test workflows. Retry only operations whose semantics allow it; ambiguous or irreversible operations should require review.

**Expected value:** easier diagnosis of multi-step development tasks, fewer resource leaks and more predictable recovery.

**Validation:** fault injection, interrupted-job tests, cancellation tests, resource exhaustion scenarios, long-running soak tests and recovery consistency checks.

### 8. Verified editing and engineering workflows (P1)

**Current gap:** the existing atomic-edit mechanisms cover selected file operations, not arbitrary multi-file changes.

**Plan:** extend reviewed change sets, multi-file previews, change identity checks, workspace-scoped transactions where feasible and optional Git-aware diff/review integration. Add configurable preflight checks, targeted test selection and clearer rollback reports.

**Expected value:** improve the quality and traceability of AI-assisted refactoring and maintenance.

**Validation:** stale-content tests, concurrent-writer fixtures, simulated interrupted changes, backup integrity checks and comparisons with Git state. Do not promise transactional guarantees across unsupported external operations.

### 9. Observability and developer dashboard (P1)

**Current gap:** local diagnostics exist, but are not yet a standardized observability platform.

**Plan:** expand structured metrics, operation timelines, error classification, resource graphs, queue visualization and benchmark history. Add privacy-preserving diagnostic exports and optional integration with established telemetry formats.

**Expected value:** make regressions easier to detect and performance problems easier to investigate without relying on opaque logs.

**Validation:** verify metric accuracy, bounded log retention, low monitoring overhead, redaction and clear representation of failed or incomplete operations.

### 10. SDK, plugins and MCP interoperability (P2)

**Why:** the project will be more useful if developers can add application-specific capabilities without modifying its core.

**Plan:** design a versioned extension SDK, typed request/response contracts, adapter interfaces, example plugins and a compatibility policy. Evaluate per-plugin capabilities, isolation and lifecycle handling before introducing any plugin registry.

**Expected value:** enable IDE, testing, build-system, documentation and other application integrations while keeping the core modular.

**Validation:** sample extensions, contract tests, compatibility matrices and permission-boundary tests. Extensions should declare their dependencies and required permissions.

### 11. Agent collaboration and workflow composition (P2, exploratory)

**Why:** complex software engineering tasks may benefit from separating analysis, implementation and verification responsibilities.

**Plan:** explore explicit task graphs, scoped worker responsibilities, shared structured results, read-only review stages and human-controlled checkpoints. Investigate interoperability with compatible agent clients rather than building a mandatory model provider.

**Expected value:** better coordination of complex engineering workflows and reduced duplication of analysis.

**Validation:** compare single-agent and coordinated workflows on fixed development tasks for correctness, cost, time, reproducibility and conflicting-change handling. Multi-agent autonomy is not an existing feature.

### 12. Cross-platform support and distribution (P2)

**Current gap:** current desktop and runtime assumptions are Windows-specific.

**Plan:** separate portable analysis modules from platform adapters. Evaluate Linux and macOS implementations where equivalent APIs and permission models exist. Improve clean installation, dependency verification, signed or verifiable release artifacts where practical, versioning and upgrade/rollback documentation.

**Expected value:** lower onboarding friction and broader accessibility for open-source developers.

**Validation:** clean-machine CI, platform-specific test matrices, dependency audits and compatibility reports. Windows remains the initial supported platform until other implementations are validated.

### 13. Testing, reproducibility and open-source maintenance (P0/P1)

**Plan:** expand the curated CI suite, add security regression tests, dependency and secret scanning, test coverage reporting, synthetic test fixtures, reproducible benchmark instructions and documented release criteria. Maintain a public issue tracker, review contributions and publish known limitations rather than concealing them.

**Expected value:** make improvements reviewable by others and reduce maintenance burden as the project grows.

**Validation:** CI results, reproducible clean installations, reviewed changes, documented regressions and fixes, and contributor feedback. Community adoption will be measured through real usage and contributions, not assumed.

## Proposed delivery sequence

| Milestone | Scope | Exit criteria |
| --- | --- | --- |
| A — Public baseline | Documentation, clean setup, test suite and security boundaries | Reproducible setup and documented risks |
| B — Reliable core | Granular permissions, recovery, diagnostics and performance baselines | Security and reliability regression tests |
| C — Hybrid prototypes | Profiled Rust, .NET and other candidate components | Behavioral parity and demonstrated net benefit |
| D — Developer experience | Improved code/visual/browser analysis, dashboard and verified workflows | Reproducible use cases and compatibility tests |
| E — Extensible ecosystem | SDK, adapters and public release processes | Contract tests and contributor-ready documentation |
| F — Exploration | Cross-platform adapters and coordinated agent workflows | Feasibility, safety and maintenance review before adoption |

See also [ROADMAP.md](ROADMAP.md). This sequence expresses development intent; it is not a fixed schedule or a claim of delivered functionality.

## Why OpenAI Codex would help

As an independently maintained project, KAIRO Control has a growing maintenance surface spanning multiple runtimes, Windows APIs, browser automation, MCP interfaces and regression tests.

Codex could support practical open-source maintenance in several ways:

| Maintenance need | Intended use of Codex |
| --- | --- |
| Architecture migration | Identify module boundaries, review alternatives, maintain parity tests and reduce regressions during incremental migration |
| Security engineering | Review permission checks, sensitive interfaces, unsafe assumptions and dependency changes |
| Code quality | Assist with focused refactoring, bug investigation and review of proposed changes |
| Testing | Develop synthetic fixtures, fault-injection cases, compatibility matrices and regression tests |
| Performance | Analyze profiling evidence, compare implementations and review benchmark methodology |
| Documentation | Maintain setup guides, tool contracts, architecture decisions and contribution instructions |
| Community maintenance | Assist with issue triage, reproduction steps and review of incoming contributions |

The aim is to turn development assistance into durable public improvements: reviewed commits, reproducible tests, clearer documentation and more reliable releases. AI-generated changes must still be reviewed and verified. The project is not affiliated with or endorsed by OpenAI; access to Codex is not a requirement for installing the current service.

## Security and privacy

KAIRO Control is not a sandbox. FULL access is powerful and can execute operations with the permissions of the local Windows account. Use a trusted client, a dedicated least-privilege account and a disposable test workspace. Do not run elevated or expose the unauthenticated endpoint.

The default OFF profile intentionally registers no tools. Treat all file, screen and browser content as untrusted data. Protect local logs and backups, which may contain sensitive information. Local-first operation does not guarantee that an external AI client keeps returned data on the device.

Read [SECURITY.md](SECURITY.md) for the current trust model and private vulnerability reporting guidance.

## Contributing

Contributions are welcome in the form of reproducible bug reports, regression fixtures, documentation, code review, performance measurements and focused pull requests.

Start with [Issues](https://github.com/furyner/kairo-control/issues) and [CONTRIBUTING.md](CONTRIBUTING.md). Use synthetic data and dedicated test workspaces; do not include credentials, private files or personal runtime logs.

## Repository guide

| Path | Contents |
| --- | --- |
| [kairo_pc_full/](kairo_pc_full/) | Core subsystem implementations and adapters |
| [tests/](tests/) | Unit and regression tests |
| [docs/](docs/) | Architecture documentation |
| [ROADMAP.md](ROADMAP.md) | Development milestones and design direction |
| [SECURITY.md](SECURITY.md) | Trust model and reporting guidance |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contribution guidelines |
| [GitHub Actions](https://github.com/furyner/kairo-control/actions) | Automated verification results |

## License

KAIRO Control is distributed under the [MIT License](LICENSE). Third-party dependencies remain subject to their respective licenses.
