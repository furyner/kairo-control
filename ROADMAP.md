# Development roadmap

These are proposed milestones, not claims of completed features. Priorities may change based on benchmarks, security review and contributor feedback.

## 1. Establish the open-source baseline
- [ ] Expand documentation, MCP schemas, compatibility and clean-install testing.
- [ ] Improve isolated fixtures, Windows CI and release criteria.
- [ ] Add dependency and secret scanning and security regression tests.
- [ ] Publish reproducible latency, CPU, memory and correctness benchmarks.

## 2. Hybrid / polyglot architecture

The existing implementation combines Python, JavaScript and PowerShell. The planned redesign assigns each bounded subsystem to the most appropriate language based on measured performance, ecosystem maturity, memory safety, portability and maintenance cost.

| Proposed technology | Candidate responsibility | Rationale |
| --- | --- | --- |
| Python | MCP orchestration, workflow composition, integrations, test tooling | Readable coordination logic, mature AI ecosystem |
| Rust | Hot-path file hashing, image comparisons, bounded parsers and queue primitives | Memory safety, predictable resource use, native concurrency |
| C# / .NET | Windows UI Automation, native desktop and accessibility adapters | Strong Windows API interoperability |
| TypeScript / Node.js | Browser and web tooling, TS/JS compiler integration, typed extension APIs | Fit for browser automation and web tooling |
| PowerShell | Installation, diagnostics and lifecycle administration | OS-native automation outside latency-critical paths |
| C++ (selective) | Optional native or GPU integrations if safer alternatives are insufficient | Access to native libraries; isolate and audit unsafe boundaries |

Choices are candidates, not commitments. Avoid adding runtimes without a demonstrated benefit. Use versioned schemas and typed request/response boundaries and isolated workers where appropriate. Compare each migration against baseline correctness, p50/p95 latency, memory, startup time, failure recovery and packaging complexity. Preserve MCP compatibility, rollback paths and tests through incremental migration.

## 3. Security and reliability
- [ ] Granular capability and workspace policies.
- [ ] Authenticated local transport, explicit consent, audit redaction and least-privilege execution.
- [ ] Stronger file identity, transactional edits, recovery, cancellation and resource limits.
- [ ] Threat models and tests for untrusted browser, file and screen content.

## 4. Developer ecosystem
- [ ] Stable extension SDK and versioned MCP contracts.
- [ ] Semantic source navigation, dependency diagnostics and test-impact analysis.
- [ ] Reproducible examples, contributor guides and transparent issue triage.
- [ ] Evaluate cross-platform adapters after Windows baseline and security requirements are met.

## How Codex can help

Codex can assist with decomposing legacy modules, preserving behavioral parity across language boundaries, regression fixtures, reviewing sensitive interfaces, CI and documentation. Performance and security improvements must be validated, not assumed.
