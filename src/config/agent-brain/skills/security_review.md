---
name: security_review
description: Short security review: the OWASP Top 10:2025 as questions with proof.
triggers: [security, vulnerability, injection, XSS, CSRF, SSRF, auth, credentials, secrets, CVE, CWE, OWASP, SAST]
roles: [reviewer, analyst, operational]
---
# Skill: Security Review

## When to Use
Apply when reviewing or changing code that crosses a trust boundary, and when a change review asks for it. Short by design: the OWASP Top 10:2025 becomes questions, and every answer carries proof.

## Strategy
Security bugs are correctness bugs with exploitability. Assume the caller, the repository files and the remote responses are hostile. Review with adversarial intent, and answer with evidence — never with a comment.

## Execution Steps

1. **Supply chain (A03).** Is the source of every package trusted and pinned? Run the installed scanners and look at the new packages; install nothing.
2. **Trust boundaries and misconfiguration (A02).** Mark every untrusted entry point and trace it to the privileged sinks. Is the setting safe by default, and can the outside turn it off?
3. **Injection and foreign data (A05, A08).** Can the text carry another command or break out of its place? Is the kind of the data checked before it is used?
4. **Rights, sign-in and secrets (A01, A04, A07).** Who is allowed to reach the new route, and where is that checked? Compare secrets with `hmac.compare_digest()`, use Argon2id/scrypt/bcrypt for passwords, and keep the value out of the log. What happens when the sign-in fails?
5. **Logging and errors (A09, A10).** Does the log record the failures without leaking a secret? Does the failure path keep its limits and give a clean error?
6. **Proof — the questions of S2.** Answer each open area with `SAFE | <file:line> | <the code>` or `OPEN | <what is missing>`; the quoted code must really be there, code rather than a comment, and a `SAFE` without real code counts as `OPEN`. Show each open question with a test, then repair it.
