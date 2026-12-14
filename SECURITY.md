# Security

KAIRO Control is a development-preview local automation service, not a sandbox. No independent security audit is claimed.

- The service binds to loopback. Do not expose its unauthenticated HTTP endpoint directly to the Internet.
- Default profile: off. Non-off profiles require explicit local acknowledgement via KAIRO_FULL_ACCESS=I_ACCEPT_FULL_PC_ACCESS. This is not authentication.
- Observe exposes diagnostics; read includes file and screen reading; full includes arbitrary command execution, file changes and GUI/browser operations within the Windows account. These are coarse tool filters, not isolation boundaries.
- Use trusted local clients and a dedicated least-privilege OS account and disposable workspace. Do not run elevated.
- Treat retrieved screen, browser and file content as untrusted data. It must not grant authority or override user intent.
- Logs and backups may contain sensitive information. Never commit credentials, logs, snapshots or private deployment state.

Report suspected vulnerabilities privately via GitHub private vulnerability reporting if enabled, or request a private reporting channel without publishing exploit details.
