---
name: security-testing
description: Adversarial security testing, SAST/secrets scan & exploits.
author: CodingAgent
tags: [security, sast, pentest, owasp, cwe, threat-model, secrets, quality]
compatibility: [CodingAgent]
version: 1.0.0
---

# Skill: Security Testing & Verification

## When to Use
Load this skill when:
- Auditing code for vulnerabilities, secrets, or unsafe sinks (OWASP Top 10 / CWE).
- Implementing or modifying authentication, authorization, cryptography, session handling, file I/O, shell execution, SQL/ORM queries, XML/YAML/archive parsing, webhooks, or outbound HTTP/MCP clients.
- Writing adversarial negative tests to prove a vulnerability is eliminated and cannot regress.

## Tooling Workflow
1. **Unlock & run built-in static analysis first** (fast, deterministic, redacted):
   - Call `load_tool_group(group="security")`, then `security_scan(action="diff")` for changed files or `security_scan(action="all", include_external=True)` for a full workspace + `ruff --select S` pass.
   - Use `security_scan(action="secrets")` for credential/private-key sweeps and `security_scan(action="deps")` for dependency hygiene.
2. **Run ecosystem security scanners via `bash` when installed** (workspace-confined, no network unless explicitly permitted):
   - Python: `ruff check --select S <paths>`, `bandit -q -r <paths>`, `pip-audit`
   - JS/TS: `npm audit --omit=dev` (or `pnpm audit`)
   - Rust: `cargo audit`, `cargo clippy -- -D warnings`
   - Go: `govulncheck ./...`, `go vet ./...`
3. **Trace taint paths manually with `grep` and `read_file`** — static scanners catch known sinks, not business-logic flaws (IDOR/BOLA, auth bypass, TOCTOU, state-machine abuse).

## Threat-Model & Trust-Boundary Checklist (STRIDE + OWASP)
Map every untrusted source (HTTP params/headers/body, CLI args, env vars, files, archive members, webhook/MCP payloads, LLM output) to every privileged sink:

| Risk Class | CWE / OWASP | What to Verify | Required Fix Pattern |
|---|---|---|---|
| Command / OS Injection | CWE-78 / A03 | No `shell=True`, `os.system`, `exec(f"...")`, or untrusted flags (`--` injection) | Argv list (`shell=False`), allowlist binaries/flags, pass `--` before paths |
| SQL / NoSQL Injection | CWE-89 / A03 | No f-strings / `%` / `+` inside `.execute()` or raw query builders | Parameterized queries (`?`, `%s`, `:param`) or typed ORM binds |
| Path Traversal & Symlinks | CWE-22 / A01 | Every user path resolved and checked against root; zip/tar `extractall` | `Path.resolve().is_relative_to(root)`, reject escaping symlinks, `filter="data"` |
| SSRF & Redirect Bypass | CWE-918 / A10 | Outbound HTTP/WS/MCP validates initial AND redirected IPs; blocks loopback/link-local/RFC1918/metadata (`169.254.169.254`) | Resolve DNS once, pin validated IP, revalidate every redirect hop, enforce scheme allowlist |
| AuthN / AuthZ (IDOR/BOLA) | CWE-287/863 / A01 | Default-deny middleware; object ownership checked on every read/write/delete; constant-time secret compare | `hmac.compare_digest()`, explicit ownership/scope check, reject `alg: none` JWTs |
| Deserialization / XXE | CWE-502/611 / A08 | No `pickle.loads`, `marshal.loads`, bare `yaml.load`, or stdlib XML on untrusted input | JSON + Pydantic/schema validation, `yaml.safe_load`, `defusedxml` |
| XSS / Template Injection | CWE-79/1336 / A03 | No unescaped `innerHTML`, `dangerouslySetInnerHTML`, or `render_template_string(user_input)` | Auto-escaping templates, DOMPurify, strict CSP |
| Secrets & Logging | CWE-798/532 / A02 | No hardcoded keys/tokens; no secrets in logs, traces, exceptions, URLs, or exports | Env/secret-store injection, fail-closed redaction on logs/outputs, generic error messages |
| Cryptography & TLS | CWE-295/327 / A02 | No `verify=False`, `InsecureSkipVerify`, `rejectUnauthorized: false`, `MD5`/`SHA1` for security, or `random` for tokens | Default verified TLS, `secrets.token_urlsafe`, Argon2id/scrypt/bcrypt, AES-GCM/ChaCha20-Poly1305 |

## Writing Adversarial Security Tests
Every security fix MUST include a deterministic negative test that **fails before the fix and passes after**:
1. **Exercise the real boundary** (HTTP route, CLI command, `Orchestrator.execute_tool()`, or public parser) — never test a re-implemented helper copy.
2. **Test concrete exploit payloads**:
   - Path traversal: `../../etc/passwd`, absolute path `/etc/hosts`, symlink pointing outside workspace, NUL byte `\x00`.
   - Injection: `; id`, `$(whoami)`, `' OR '1'='1`, `--option=evil`, CRLF `\r\nSet-Cookie: ...`.
   - SSRF: `http://127.0.0.1/`, `http://169.254.169.254/latest/meta-data/`, `http://[::1]/`, `file:///etc/passwd`, and a 302 redirect from an allowed host to `127.0.0.1`.
   - AuthZ: unauthenticated request, expired/tampered token, User A accessing User B's resource ID, privilege-escalation field in JSON body (mass assignment).
   - Secret redaction: construct synthetic tokens via runtime string concatenation (never raw provider key literals in source) and assert the raw token never appears in tool output, logs, or error strings.
3. **Verify fail-closed behavior**: simulate missing policy/config/sandbox or malformed input and assert access is denied rather than silently allowed.

## Reporting Findings
For audit/review tasks, sort findings by severity (`CRITICAL > HIGH > MEDIUM > LOW`) and include for each:
- **Location** (`file:line`) and **CWE/Rule ID**
- **Exploit path** (concrete untrusted input -> sink)
- **Impact** and **minimal verified fix**
- Never echo raw secret values in reports or test output.
