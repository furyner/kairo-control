# Contributing

Use a dedicated branch and disposable test workspace. Open a focused issue or pull request with the problem, change, trade-offs and verification.

- Preserve MCP schemas unless a breaking change is documented.
- Add regression tests using synthetic inputs; avoid live credentials or personal paths.
- Never commit local state, secrets, logs, caches or binaries.
- Measure performance changes against a reproducible baseline.
- Review new native dependencies and security-sensitive changes carefully.

Contributions are licensed under the repository MIT license.
