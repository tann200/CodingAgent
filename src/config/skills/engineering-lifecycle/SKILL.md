---
name: engineering-lifecycle
description: Choose engineering practices and evidence for the current stage of a change.
compatibility: [CodingAgent]
---

# Skill: Engineering Lifecycle

Use the section for the work in front of you. A checklist is not evidence.

## Scope
Identify the observable outcome, the existing contract, and one check that would distinguish success from the current behavior. For an inspection request, answer without editing.

Read the relevant implementation, callers, and nearest tests. Name the boundary most likely to break. For a bug, reproduce the symptom if practical; for a feature, identify an example and a counterexample. Keep this proportional: a typo needs no test plan.

## Implement
Change the smallest unit that owns the behavior. Preserve its public contract and error handling. Test a changed behavior through its caller, not a copy of the implementation.

Follow existing ownership, naming, dependency, and cleanup patterns. Consider empty inputs, failure paths, and partial writes. Prefer a simple local change over a speculative abstraction. If fixing a defect, use an assertion that would fail for the original defect. Leave unrelated changes alone.

Follow `atomic-edit-rollback` for actual file mutations: read before write, exact-match replacement, pre-write syntax validation, and deferred rollback.

## Review
Compare the diff to the requested behavior. Check one normal case and the riskiest boundary or failure case. Distinguish an observed failure from a suspected gap.

For review-only requests, report findings; after your own edit, keep fixing. Lead with impact, location, and a concrete input or sequence that exposes the problem. For test work, exercise the real contract; mock external boundaries, not the code under test. Include concurrency, compatibility, or security checks when the change touches those properties. A syntax pass is not a behavioral test.

## Repair
Identify the first relevant failed check and its expected versus observed behavior. Verify current disk state, fix the cause, then rerun that check after the last edit.

Separate a pre-existing failure, an unavailable runner, and a regression. Preserve a meaningful failing assertion; do not delete, skip, or weaken it to turn the run green. Broaden testing when the fix affects other callers.

## Approval
Inspect the result of the resumed action. An operator decision applies to the displayed action only; a changed target, argument, or side effect requires its own authorization.

Do not infer approval from a plan, checkpoint, or successful prior call. If execution failed or was denied, report that outcome and pick an allowed next step.

## Resume
Reconcile the active goal, edited files, last failed check, and remaining acceptance criteria with the current workspace before continuing. A checkpoint is context, not proof.

Use the latest tool outcome and verification state; reread any target whose contents may have changed. Preserve pending approvals and unresolved validation debt. Do not repeat a mutation just because its tool output was compacted.

## Acceptance
Compare each requested deliverable with observed evidence. Complete missing work first; report what changed, what checks actually ran, and anything skipped, failed, or unverified.

Review the final diff for unintended scope and changed contracts. Distinguish edits on disk from edits retained after verification. Never substitute a model verdict for a test result, infer coverage from a test filename, or claim that a disabled check passed.

## Security
Map every trust boundary before editing or auditing: untrusted inputs, auth checks, filesystem/shell/SQL/network sinks, and secret handling. Unlock `security` with `load_tool_group` and run `security_scan` on modified or target paths.

Verify security fixes with adversarial regression tests that fail on the vulnerable path (injection, traversal, SSRF/redirect bypass, broken authorization, or secret leakage). Fail closed on missing validators, never echo raw credentials, and separate confirmed exploits from hardening notes.
