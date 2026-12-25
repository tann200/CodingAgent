"""``codingagent ticket-loop`` — outer driver for unattended ticket runs.

Phase D of the long-horizon autonomy plan
(``docs/analysis/2026-12-22-long-horizon-autonomy-plan.md``). This is a
process-level CLI service, not a graph node: it reads the durable todo
artifact, picks the next ticket, spawns ONE fresh headless autonomous run
scoped to that ticket, then re-checks the step status and repeats.

Safety properties (mirroring the plan's non-negotiables):

* The bash allowlist for each run is derived from the ticket's declared
  ``verify`` commands only — exact match, canonicalized through the shared
  ``canonicalize_shell_command`` path, fail-closed on malformed entries.
  The driver never widens approvals beyond the operator's ``--approve``
  passthrough plus the plan's own commands.
* The driver never executes ticket-declared commands itself (no raw
  subprocess for model-generated input); verification happens inside the
  spawned run through the normal bash tool pipeline.
* A per-ticket attempt budget and a blocked-step budget bound the loop
  (goal-drift chain bound). Attempts persist in a small ledger next to the
  todo artifact so crash-resume keeps its bearings.
* Goal text, ticket fields and tool output are treated as untrusted input:
  they are embedded into the spawned run's task text, never evaluated here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.core.security.redaction import redact_secrets
from src.tools._todo_tickets import (
    TODO_ARTIFACT_MISSING,
    TODO_ARTIFACT_OK,
    load_todo_json_strict,
)
from src.tools.todo_tools import _load_todo_json, manage_todo
from src.tools.tools_config import agent_context_path

_LEDGER_NAME = "ticket_loop_ledger.json"

SpawnFn = Callable[[List[str], str, float], int]
"""Spawn one headless run; return its exit code. ``cwd`` is the workdir."""


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------


def build_planning_prompt(goal_text: str, workdir: str, rejection: Optional[str] = None) -> str:
    """Task text for the one-shot planning run that creates the tickets.

    When ``rejection`` is given, the previous plan was structurally invalid;
    the prompt tells the agent exactly what was wrong and requires a full
    re-create with properly typed ticket dicts.
    """
    correction = ""
    if rejection:
        correction = (
            "\nA previous planning attempt was REJECTED by schema validation:\n"
            f"{rejection}\n"
            "Call manage_todo(action=\"create\", ...) again with the FULL corrected\n"
            "ticket list. Every step MUST be a JSON object (never a bare string).\n"
        )
    return (
        "[TICKET-LOOP PLANNING] There is no user available during this run.\n"
        f"Working directory: {workdir}\n\n"
        "Read the goal below and create a small ticket plan (2-8 tickets) with\n"
        "manage_todo(action=\"create\", workdir=..., goal=..., steps=[...], depends_on=[...])."
        f"{correction}"
        "Each step MUST be a ticket dict — a bare string is rejected by validation. Schema:\n"
        "  {\n"
        "    \"description\": \"one concrete outcome\",\n"
        "    \"acceptance_criteria\": [\"objectively checkable statement\", ...],\n"
        "    \"verify\": [\"exact shell command proving completion\", ...],\n"
        "    \"deliverables\": [\"file or artifact\", ...],\n"
        "    \"assumptions\": [\"assumption\", ...],\n"
        "    \"research_mode\": \"repo\"\n"
        "  }\n"
        "Rules for verify entries: exact commands only (no wildcards, no pipes,\n"
        "no &&); they become the exact-match bash allowlist for that ticket.\n"
        "Do NOT execute the work yet; only create the plan.\n\n"
        f"GOAL:\n{goal_text}"
    )


def build_ticket_prompt(
    goal_text: str,
    step: Dict[str, Any],
    step_id: int,
    total: int,
    attempt: int,
    retries: int,
) -> str:
    """Task text for one scoped, unattended ticket run."""
    lines = [
        "[TICKET-LOOP] Unattended run — one ticket, no user available.",
        f"GOAL: {goal_text}" if goal_text else "",
        "",
        f"TICKET {step.get('ticket_id', '?')} (step {step_id + 1} of {total}, "
        f"attempt {attempt} of {retries}):",
        f"  {step.get('description', '')}",
    ]
    criteria = step.get("acceptance_criteria") or []
    if criteria:
        lines.append("Acceptance criteria (all must hold before you mark done):")
        lines.extend(f"  - {c}" for c in criteria)
    verify = step.get("verify") or []
    if verify:
        lines.append(
            "Verification commands (pre-approved exact match — run these to prove completion):"
        )
        lines.extend(f"  - `{v}`" for v in verify)
    deliverables = step.get("deliverables") or []
    if deliverables:
        lines.append("Deliverables: " + ", ".join(deliverables))
    assumptions = step.get("assumptions") or []
    if assumptions:
        lines.append("Assumptions: " + "; ".join(assumptions))
    mode = step.get("research_mode")
    if mode:
        lines.append(f"Research mode: {mode} (do not exceed it; no web unless 'web').")
    if attempt > 1:
        lines.append(
            "A previous attempt did not complete this ticket. Re-read the artifact,\n"
            "fix what is missing, and verify again."
        )
    lines.extend(
        [
            "",
            "Rules:",
            "- Stay inside the working directory; never widen approvals or sandboxing.",
            "- Never ask the user questions (none are available); record assumptions instead.",
            f"- Mark this step done with manage_todo(action=\"check\", step_id={step_id}) only",
            "  after every verification command succeeded. Never fabricate evidence.",
            "- If you cannot complete it, leave the step as-is and summarize what is missing.",
        ]
    )
    return "\n".join(line for line in lines if line != "")


# ---------------------------------------------------------------------------
# Allowlist derivation (fail-closed)
# ---------------------------------------------------------------------------


def derive_bash_allowlist(step: Dict[str, Any]) -> tuple[List[str], List[str]]:
    """Return ``(commands, rejected)`` from the ticket's declared verify list.

    Each command is canonicalized through the shared exact-match path; the
    same parser the executor uses rejects wildcards and malformed shell text,
    so a ticket cannot smuggle an over-broad entry into the allowlist.
    """
    from src.tools.command_approval import canonicalize_shell_command

    commands: List[str] = []
    rejected: List[str] = []
    for raw in step.get("verify") or []:
        if not isinstance(raw, str) or not raw.strip():
            rejected.append(repr(raw))
            continue
        try:
            commands.append(canonicalize_shell_command(raw))
        except ValueError:
            rejected.append(raw.strip())
    return commands, rejected


# ---------------------------------------------------------------------------
# Ledger (durable attempt counts for crash-resume)
# ---------------------------------------------------------------------------


def _ledger_path(workdir: str) -> Path:
    return agent_context_path(Path(workdir)) / _LEDGER_NAME


def _load_ledger(workdir: str) -> Dict[str, Any]:
    path = _ledger_path(workdir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {"attempts": {}, "blocked": []}


def _save_ledger(workdir: str, ledger: Dict[str, Any]) -> None:
    path = _ledger_path(workdir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Goal + step helpers
# ---------------------------------------------------------------------------


def _read_goal(workdir: str) -> str:
    """Best-effort goal: persisted sidecar first, Markdown header fallback."""
    from src.tools._todo_tickets import read_goal_sidecar

    ctx_dir = agent_context_path(Path(workdir))
    goal = read_goal_sidecar(ctx_dir)
    if goal:
        return goal
    md = ctx_dir / "TODO.md"
    try:
        for line in md.read_text(encoding="utf-8").splitlines():
            if line.startswith("Goal:"):
                return line[len("Goal:") :].strip()
    except OSError:
        pass
    return ""


def _step_status(step: Dict[str, Any]) -> str:
    status = step.get("status")
    if isinstance(status, str):
        return status
    return "done" if step.get("done") else "pending"


def _repo_root() -> str:
    """Repo root (parent of ``src/``); children need it importable for -m src.main."""
    return str(Path(__file__).resolve().parents[2])


def _planning_rejection(steps: List[Dict[str, Any]]) -> str:
    """Schema-violation summary for a planning artifact, or "" when valid."""
    from src.tools._todo_tickets import validate_ticket_schema

    return "\n".join(f"- {e}" for e in validate_ticket_schema(steps))


def _run_planning(
    goal_text: str,
    workdir: str,
    timeout: float,
    args: Any,
    spawn: SpawnFn,
    log: Callable[[str], None],
) -> Optional[List[Dict[str, Any]]]:
    """Materialize tickets via planning run(s). Returns steps or None on failure.

    Success is judged by the durable artifact (``todo.json`` with valid ticket
    schema), not the child's exit code: a run can end ``failed`` in settlement
    while its ``manage_todo`` writes are fully persisted. One correction retry
    is allowed when the artifact exists but fails schema validation (e.g. the
    model flattened tickets into plain strings); the retry prompt carries the
    exact violations so the agent can repair without asking the user.
    """
    rejection: Optional[str] = None
    for attempt in (1, 2):
        prompt = build_planning_prompt(goal_text, workdir, rejection=rejection)
        cmd = _build_run_cmd(prompt, workdir, [], args)
        log(f"planning run (attempt {attempt}): creating tickets from goal file")
        # FU23-M9: a spawn timeout is a failed attempt, not a crash.
        try:
            rc = spawn(cmd, workdir, timeout)
        except subprocess.TimeoutExpired:
            log(
                f"planning run (attempt {attempt}) timed out after {timeout:.0f}s; "
                "child tree terminated; attempt failed."
            )
            continue
        # FU23-M8: judge the artifact strictly — a corrupt/unreadable artifact
        # must not masquerade as "nothing planned" nor as a valid plan.
        steps, status, detail = load_todo_json_strict(workdir)
        if status != TODO_ARTIFACT_OK:
            log(
                f"planning run (exit {rc}) left an unusable artifact ({status}): "
                f"{detail}; aborting."
            )
            return None
        if not steps:
            log(f"planning run (exit {rc}) produced no ticket artifact; aborting.")
            return None
        if rc != 0:
            log(f"planning run exited {rc} but the ticket artifact persisted; continuing.")
        rejection = _planning_rejection(steps)
        if not rejection:
            log(f"planning run validated: {len(steps)} ticket(s) with full schema.")
            return steps
        log(f"planning artifact failed schema validation:\n{rejection}")
        if attempt == 2:
            log("planning retry also invalid; aborting.")
    return None


def _ensure_utf8_stdio() -> None:
    """Best-effort UTF-8 reconfigure of the driver's own output streams.

    Driver logs embed goal text and ticket fields, which can contain any
    Unicode the model produced; on a legacy Windows console codepage (e.g.
    cp1257) a plain ``print`` raises UnicodeEncodeError mid-run. Streams
    replaced by test harnesses may lack ``reconfigure`` or reject it; in that
    case the existing stream is kept unchanged.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def _kill_process_tree(proc: subprocess.Popen) -> None:
    """Best-effort termination of a timed-out child and its descendants.

    Windows: ``taskkill /PID <pid> /T /F`` walks the child tree; a plain
    ``proc.kill()`` follows as a belt-and-braces fallback. POSIX: only
    ``proc.kill()`` — the child is deliberately NOT started in its own
    session (no ``start_new_session``), so Ctrl-C keeps propagating to the
    whole foreground process group during interactive use.
    """
    pid = getattr(proc, "pid", None)
    if pid is None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _default_spawn(cmd: List[str], cwd: str, timeout: float) -> int:
    """Spawn one headless run in a fresh process; stream output, return rc.

    The process cwd stays the target workspace so bash tool commands inherit
    it; ``PYTHONPATH`` points at the repo root so ``python -m src.main``
    resolves regardless of cwd. ``PYTHONIOENCODING``/``PYTHONUTF8`` are set
    unconditionally so the child's console I/O is UTF-8 even when the parent
    console runs on a legacy codepage (e.g. cp1257 on Windows).

    FU23-M9: on timeout the child's process tree is terminated and
    ``subprocess.TimeoutExpired`` is re-raised so the caller can count the
    attempt as failed instead of crashing the driver.

    SEC23-M5: child stdio is intentionally inherited, not captured — the
    child runs ``--output json`` and headless_runner passes that envelope
    through ``redact_data`` before printing. Capturing pipes here would risk
    buffer deadlocks and complicate the process-group kill design with no
    redaction gain; driver-side echoes are redacted by the caller's ``log()``.
    """
    env = dict(os.environ)
    root = _repo_root()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = root if not existing else os.pathsep.join([root, existing])
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    proc = subprocess.Popen(cmd, cwd=cwd, env=env)
    try:
        return int(proc.wait(timeout=timeout))
    except subprocess.TimeoutExpired:
        _kill_process_tree(proc)
        try:
            proc.wait(timeout=30)  # reap; ignore a stuck reaper
        except subprocess.TimeoutExpired:
            pass
        raise


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def run_ticket_loop(args: Any, *, spawn_fn: Optional[SpawnFn] = None) -> int:
    """Run the outer ticket loop. Returns 0 when all steps completed."""
    _ensure_utf8_stdio()
    spawn = spawn_fn or _default_spawn

    def log(msg: str) -> None:
        # SEC23-M5: single redaction chokepoint — every driver echo (schema
        # rejections quoting model-written fields, blocking reasons, artifact
        # details, ticket ids) passes through here before terminal/CI sees it.
        print(f"[ticket-loop] {redact_secrets(msg)}", flush=True)

    workdir = str(Path(getattr(args, "workdir", None) or os.getcwd()).resolve())
    retries = max(1, int(getattr(args, "retries", 2)))
    max_blocks = max(0, int(getattr(args, "max_blocks", 1)))
    max_tickets = max(0, int(getattr(args, "max_tickets", 0)))
    timeout = float(getattr(args, "timeout", 3600))
    dry_run = bool(getattr(args, "dry_run", False))

    # FU23-M8: strict entry read. A corrupt/unreadable artifact must abort —
    # planning over it would destroy evidence and the lenient reader would
    # report "nothing to do". Only a genuinely missing artifact takes the
    # planning path.
    steps, status, detail = load_todo_json_strict(workdir)
    if status not in (TODO_ARTIFACT_OK, TODO_ARTIFACT_MISSING):
        log(f"error: todo artifact {status}; refusing to continue: {detail}")
        return 1
    if status != TODO_ARTIFACT_OK:
        steps = []
    goal_text = _read_goal(workdir)

    # No artifact yet: planning run(s) materialize the tickets from --goal-file.
    if not steps:
        goal_file = getattr(args, "goal_file", None)
        if not goal_file:
            log("error: no TODO artifact found; pass --goal-file GOAL.md to plan first.")
            return 1
        goal_path = Path(goal_file)
        if not goal_path.is_file():
            log(f"error: goal file not found: {goal_file}")
            return 1
        goal_text = goal_path.read_text(encoding="utf-8").strip()
        if dry_run:
            plan_cmd = _build_run_cmd(build_planning_prompt(goal_text, workdir), workdir, [], args)
            log(f"[dry-run] would spawn planning run: {_redact_cmd(plan_cmd)}")
            return 0
        planned = _run_planning(goal_text, workdir, timeout, args, spawn, log)
        if planned is None:
            return 1
        steps = planned

    ledger = _load_ledger(workdir)
    attempts: Dict[str, int] = ledger.get("attempts") or {}
    blocked_ids: List[str] = ledger.get("blocked") or []
    spawned = 0

    while True:
        nxt = manage_todo("next", workdir)
        # FU23-M8: a non-ok selection is a driver-facing error (e.g. the
        # artifact became unreadable mid-loop); never treat it as "all done".
        if nxt.get("status") != "ok":
            log(f"error: manage_todo('next') failed: {nxt.get('error', 'unknown error')}")
            return 1
        if nxt.get("step_id") is None:
            break
        step_id = int(nxt["step_id"])
        step = nxt.get("step") or {}
        tid = str(step.get("ticket_id") or f"step-{step_id}")
        total = len(_load_todo_json(workdir))

        allowlist, rejected = derive_bash_allowlist(step)
        if rejected:
            reason = "verify commands rejected as non-exact shell: " + "; ".join(rejected)
            log(f"{tid}: blocking — {reason}")
            manage_todo("block", workdir, step_id=step_id, reason=reason)
            blocked_ids.append(tid)
            _save_ledger(workdir, {"attempts": attempts, "blocked": blocked_ids})
            if len(blocked_ids) >= max(1, max_blocks):
                log(f"blocked-step budget reached ({len(blocked_ids)}); stopping.")
                return 1
            continue

        used = int(attempts.get(tid, 0))
        if used >= retries:
            reason = f"attempt budget exhausted ({used}/{retries}) without completion"
            log(f"{tid}: blocking — {reason}")
            manage_todo("block", workdir, step_id=step_id, reason=reason)
            blocked_ids.append(tid)
            _save_ledger(workdir, {"attempts": attempts, "blocked": blocked_ids})
            if len(blocked_ids) >= max(1, max_blocks):
                log(f"blocked-step budget reached ({len(blocked_ids)}); stopping.")
                return 1
            continue

        if max_tickets and spawned >= max_tickets:
            log(f"max-tickets budget reached ({max_tickets}); stopping with work left.")
            return 1

        prompt = build_ticket_prompt(goal_text, step, step_id, total, used + 1, retries)
        cmd = _build_run_cmd(prompt, workdir, allowlist, args)
        log(f"{tid}: attempt {used + 1}/{retries} (allowlist: {len(allowlist)} command(s))")
        if dry_run:
            log(f"[dry-run] would spawn: {_redact_cmd(cmd)}")
            return 0

        attempts[tid] = used + 1
        _save_ledger(workdir, {"attempts": attempts, "blocked": blocked_ids})
        spawned += 1
        # FU23-M9: timeout = failed attempt. The attempt is already persisted
        # above, so the loop re-selects the same ticket and the attempt budget
        # blocks it once exhausted.
        try:
            rc = spawn(cmd, workdir, timeout)
        except subprocess.TimeoutExpired:
            log(
                f"{tid}: run timed out after {timeout:.0f}s; child tree "
                f"terminated; attempt {used + 1}/{retries} counted as failed."
            )
            continue
        log(f"{tid}: run exited {rc}")

        # Re-read the artifact: the run itself decides done via manage_todo.
        fresh = _load_todo_json(workdir)
        if 0 <= step_id < len(fresh) and _step_status(fresh[step_id]) in ("done", "verified"):
            log(f"{tid}: completed.")
            continue
        # Otherwise the loop re-selects the same ticket; the attempt budget
        # (checked at the top) blocks it once exhausted.

    # FU23-M8: the loop broke because the artifact claims "nothing left" —
    # but that claim is only trustworthy if the artifact itself is healthy.
    # A corrupt/vanished artifact reads as [] and would fake completion.
    final_steps, status, detail = load_todo_json_strict(workdir)
    if status != TODO_ARTIFACT_OK:
        log(f"error: loop ended but the todo artifact is {status}: {detail}")
        return 1
    remaining = [
        s.get("ticket_id", "?")
        for s in final_steps
        if _step_status(s) not in ("done", "verified")
    ]
    if remaining:
        log(f"stopped with incomplete tickets: {', '.join(remaining)}")
        return 1
    log("all tickets completed.")
    return 0


def _build_run_cmd(
    prompt: str,
    workdir: str,
    allowlist: List[str],
    args: Any,
) -> List[str]:
    """Assemble the child-process command line (list form; never a shell)."""
    cmd = [
        sys.executable,
        "-m",
        "src.main",
        "--task",
        prompt,
        "--workdir",
        workdir,
        "--output",
        "json",
        "--autonomous",
    ]
    approve = getattr(args, "approve", None)
    if approve:
        cmd.extend(["--autonomous-approve", *approve])
    if allowlist:
        cmd.extend(["--autonomous-approve-bash", *allowlist])
    extra_bash = getattr(args, "approve_bash", None)
    if extra_bash:
        for group in extra_bash:
            if isinstance(group, (list, tuple)):
                cmd.extend(["--autonomous-approve-bash", *group])
            elif group:
                cmd.extend(["--autonomous-approve-bash", str(group)])
    # TG-8: forward the permissive unattended policy to child runs.
    if getattr(args, "autonomous_permissive", False):
        cmd.append("--autonomous-permissive")
    provider = getattr(args, "provider", None)
    if provider:
        cmd.extend(["--provider", str(provider)])
    model = getattr(args, "model", None)
    if model:
        cmd.extend(["--model", str(model)])
    return cmd


def _redact_cmd(cmd: List[str]) -> str:
    """Render a command for logs with the (potentially long) task text elided."""
    out: List[str] = []
    skip_next = False
    for part in cmd:
        if skip_next:
            skip_next = False
            out.append("<task text>")
            continue
        if part == "--task":
            skip_next = True
            out.append(part)
            continue
        out.append(part)
    return " ".join(out)
