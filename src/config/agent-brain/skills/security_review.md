---
name: security_review
description: Security audit & SAST checklist (auth, injection, SSRF).
triggers: [security, vulnerability, injection, XSS, CSRF, SSRF, auth, credentials, secrets, CVE, CWE, OWASP, SAST]
roles: [reviewer, analyst, operational]
---
# Skill: Security Review

## When to Use
Apply when reviewing authentication, authorization, file/network I/O, user-input handling, subprocess execution, deserialization, or cryptography code, or when asked to audit for vulnerabilities. For deep adversarial test design, also load `load_skill("security-testing")`.

## Strategy
Security bugs are correctness bugs with exploitability. Review with adversarial intent: assume the caller, repository files, and remote responses are hostile.

## Execution Steps

1. **Run automated static & secret scanning first.**
   - Call `load_tool_group(group="security")`, then run `security_scan(action="diff")` (for active changes) or `security_scan(action="all", include_external=True)` (full workspace + `ruff --select S`).
   - Run ecosystem scanners via `bash` if available (`pip-audit`, `bandit`, `npm audit`, `cargo audit`, `govulncheck`).

2. **Map trust boundaries.**
   - Mark every untrusted entry point (HTTP requests, CLI args, env vars, files, archives, webhooks, MCP/LLM payloads) and trace data flow to privileged sinks with `grep` and `read_file`.

3. **Injection & traversal checks.**
   - **Shell injection (CWE-78)**: No `shell=True`, `os.system()`, `os.popen()`, or interpolated shell commands; use explicit argv lists (`shell=False`) and `--` option terminators.
   - **SQL injection (CWE-89)**: Use parameterized queries; never format/concatenate user data into SQL.
   - **Path traversal (CWE-22)**: Resolve paths with `Path.resolve()` + `is_relative_to(root)`, reject escaping symlinks, and pass `filter="data"` to `tarfile.extractall()`.
   - **SSRF & redirects (CWE-918)**: Validate both initial and final redirect targets; block loopback, link-local, RFC1918, and cloud metadata IPs.
   - **XSS / Deserialization / XXE (CWE-79/502/611)**: Escape HTML output; forbid `pickle.loads`, bare `yaml.load`, and stdlib XML on untrusted data.

4. **Authentication, authorization & cryptography.**
   - Enforce default-deny auth and per-object ownership checks (no IDOR/BOLA).
   - Compare secrets with `hmac.compare_digest()`; use `secrets` for tokens, Argon2id/scrypt/bcrypt for passwords, and verified TLS (no `verify=False` / `InsecureSkipVerify`).

5. **Secrets & redaction hygiene.**
   - Never commit hardcoded secrets or emit credentials in logs, traces, error strings, or exports.

6. **Verify with adversarial tests & report findings.**
   - Write a failing negative test for every confirmed vulnerability before fixing it.
   - Report findings ranked `CRITICAL > HIGH > MEDIUM > LOW` with `file:line`, CWE, concrete exploit input, and minimal fix (never echo raw secret values).
