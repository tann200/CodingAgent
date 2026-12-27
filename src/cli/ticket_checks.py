"""The ticket loop checks the work itself (HL-3).

The ``verify`` commands of a ticket decide whether it is done, not the word of
the model.  They run through ``Orchestrator.execute_tool`` like every command of
the agent: the same safety checks, sandbox and audit, and only these exact
commands are approved.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence

from src.core.security.redaction import redact_secrets

CHECK_TIMEOUT_S = 600
_OUTPUT_TAIL_CHARS = 3_000


@dataclass(frozen=True)
class CheckResult:
    """The result of one command."""

    command: str
    passed: bool
    output: str = ""


CheckFn = Callable[[Sequence[str], str], List[CheckResult]]
"""Run the commands in the workspace; return one result for each."""


@contextmanager
def _only_these_commands(commands: Sequence[str]) -> Iterator[None]:
    from src.tools import command_approval as approval
    from src.tools import tools_config as config

    before = (config.is_autonomous(), approval.get_autonomous_approve_commands())
    config.set_autonomous(True)
    approval.set_autonomous_approve_commands(commands)
    try:
        yield
    finally:
        config.set_autonomous(before[0])
        approval.set_autonomous_approve_commands(before[1])


def _to_result(command: str, reply: Any) -> CheckResult:
    reply = reply if isinstance(reply, dict) else {}
    inner = reply.get("result")
    data: Dict[str, Any] = inner if isinstance(inner, dict) else {}
    # Only a command that ran and returned 0 has passed; a refused one has not.
    passed = reply.get("ok") is True and data.get("status") == "ok" and data.get("returncode") == 0
    # The end is kept, and what matters most stands at the end of the normal output.
    parts = [data.get("stderr"), data.get("error"), reply.get("error"), data.get("stdout")]
    text = "\n".join(str(part).strip() for part in parts if part and str(part).strip())
    return CheckResult(command, passed, redact_secrets(text)[-_OUTPUT_TAIL_CHARS:])


def run_checks(commands: Sequence[str], workdir: str) -> List[CheckResult]:
    """Run *commands* one after the other; a problem counts as not passed."""
    if not commands:
        return []
    from src.core.orchestration.orchestrator import Orchestrator

    results: List[CheckResult] = []
    with _only_these_commands(commands):
        orchestrator: Optional[Any] = None
        try:
            orchestrator = Orchestrator(
                working_dir=workdir, answers_possible=False, defer_provider_probe=True, private=True
            )
            for command in commands:
                call = {"name": "bash", "arguments": {"command": command, "timeout_secs": CHECK_TIMEOUT_S}}
                results.append(_to_result(command, orchestrator.execute_tool(call)))
        except Exception as exc:
            missing = commands[len(results):]
            results.extend(CheckResult(c, False, redact_secrets(f"not run: {exc}")) for c in missing)
        finally:
            if orchestrator is not None:
                orchestrator.close()
    return results


def all_passed(results: Sequence[CheckResult]) -> bool:
    return bool(results) and all(result.passed for result in results)


def describe_failures(results: Sequence[CheckResult]) -> str:
    """The failed commands with the end of their output, for the next attempt."""
    return "\n\n".join(f"$ {r.command}\n{r.output}".strip() for r in results if not r.passed)


__all__ = ["CheckFn", "CheckResult", "all_passed", "describe_failures", "run_checks"]
