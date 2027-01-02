---
name: requirements_grill
description: Grill underspecified multi-part requirements into documented assumptions and decisions, then churn away on small focused tickets.
triggers: [requirements, specification, ambiguous, underspecified, multi-part, multiple tasks, clarify, scope]
roles: [operational, operational-small, operational-gemma4, coding]
---
# Skill: Requirements Grill

## When to Use
Apply before executing an underspecified or multi-part task: the goal names
several deliverables, or a requirement leaves behavior open. Get as much
detail as the model needs, then churn away on the task (owner contract,
2026-12-25).

## Grill discipline (CONTRA)
- Walk the decision tree one question at a time, each with a recommended answer.
- Ask only behavior-changing questions (CONTRA qualification): a wrong
  assumption changes what the system does, not how it looks.
- Check the codebase before asking — every answerable question is answered,
  not asked.

## Interactive mode
- Ask the qualifying questions one at a time; never batch.
- Each question carries a recommended answer so the user can accept in one word.
- Resolve every answer into an explicit decision record.

## Unattended mode (never asks)
- There is no user during the run: pre-answer every qualifying question
  yourself with a documented assumption.
- Record the assumption in each ticket's `assumptions` field and put the
  grounded checks in `acceptance_criteria` + `verify`.
- Mid-run unknowns become documented defaults plus a flag — no mid-run stalls.

## Decision record
- Every grill decision lands in `.codingAgent/decisions.json` (the session
  decision store): question, chosen answer, rationale, assumed defaults,
  open risks.
- Secrets never enter: the store redacts every field at the sink.

## Churn away
- After the grill, churn silently through small focused tickets — one fix,
  one ticket, small edits. No mid-run stalls, no re-grilling.

## Tier differentiation
- SMALL (9–15B): exhaustive front-load — the harness trigger fires on
  multi-part prompts; grill every part before touching code.
- MEDIUM: verbal clarification, leaner ceremony — leanness preserved; grill
  only what a wrong assumption would change.
