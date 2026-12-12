---
name: runtime_incident
description: Triage runtime/provider incidents.
triggers: [timeout, provider error, circuit breaker, quota, auth, 401, 429, 500, model error, empty response, ValueError, traceback, benchmark failure]
roles: [debugger, operational]
---
# Skill: Runtime Incident Triage

## When to Use
Apply when a run fails before/during model execution or benchmark results look wrong (timeouts, auth/quota errors, empty responses, circuit breaker opens, provider/model-format errors, unexplained `ValueError`/tracebacks).

## Strategy
Classify the failure by evidence first. Do not blame prompt/skill/code changes until the same failure reproduces in a minimal controlled run.

## Execution Steps

1. **Capture the evidence.**
   Record exact command, cwd/workdir, provider/model, exit code, final JSON/status, and stderr tail (traceback + first relevant error). Never log secrets/tokens.

2. **Classify the signature.**
   - Auth/quota/rate limit (`401/403/429`, quota exceeded): environment/credential issue.
   - Network/endpoint unreachable/DNS/TLS: connectivity/config issue.
   - Circuit breaker open / empty model response / provider schema-format error: provider/model runtime issue; retry once only if safe and isolated.
   - `Graph execution interrupted: <Exception>` / traceback: reproduce with minimal task; inspect the throwing boundary.
   - Tests fail after edits / rollback: code or verification issue, not provider transport.

3. **Minimize and reproduce.**
   Re-run the smallest equivalent task in a clean temp workspace with the same provider/model and explicit flags. If it passes, the original failure was environmental, task-shape-specific, or load-related.

4. **Compare controlled variables.**
   Change one variable at a time (workspace, model, provider, prompt, timeout, sandbox/policy). Note which change removes or reproduces the failure.

5. **Report with confidence limits.**
   State observed facts, suspected cause, and what was/was not reproduced. Do not claim certification or provider/platform stability from a single local run.
