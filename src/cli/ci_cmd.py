"""``codingagent ci`` — the commands for people (CI-3, CI-4).

``codingagent ci report PATH`` reads a CI test report from a folder, one
file or a zip and prints the overview: every total, the failure groups
largest first, and what to do now.  ``--json`` gives the data.  PATH may
also be the address (http or https) of one Jenkins build (CI-4), read
with the saved Jenkins settings of the user.

``codingagent ci add ADDRESS``, ``ci test`` and ``ci remove`` keep the
settings of the user, never of the project: address, user name and API
token.  The token is asked for without showing it, or comes from
``CODINGAGENT_JENKINS_TOKEN``; it is stored with the key store (TUI-8),
never in the address.

Written from the public pattern of the other ``codingagent`` subcommands
(``skill``, ``doctor``, ``context-report``); the reports themselves are
read by ``src.core.ci`` so the commands and the tool can never disagree.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Any, Dict
from urllib.parse import urlparse


def run_ci(args: argparse.Namespace) -> int:
    """Run the ``ci`` subcommand.  Returns the process exit code."""
    action = getattr(args, "ci_action", None)
    if action is None:
        print(_usage(), file=sys.stderr)
        return 2
    if action == "report":
        return _ci_report(args)
    if action == "add":
        return _ci_add(args)
    if action == "test":
        return _ci_test(args)
    if action == "remove":
        return _ci_remove(args)
    print(f"Unknown ci action {action!r}.\n{_usage()}", file=sys.stderr)
    return 2


def _usage() -> str:
    return (
        "Usage: codingagent ci ACTION [ARGUMENT]\n"
        "\n"
        "  report PATH   print the overview of a CI test report: a folder, one\n"
        "                junit*.xml file, a zip of them, or the address (http or\n"
        "                https) of one Jenkins build.  --json gives the data.\n"
        "  add ADDRESS   save a Jenkins server: address, user name and API token\n"
        "                (the token is asked for without showing it).\n"
        "  test          check the Jenkins sign-in: who is signed in, whether\n"
        "                jobs can be read.\n"
        "  remove        forget the saved Jenkins settings."
    )


# --------------------------------------------------------------------------
# report — a local report, or the address of one Jenkins build.
# --------------------------------------------------------------------------


def _ci_report(args: argparse.Namespace) -> int:
    path = getattr(args, "path", None)
    if not path:
        print(_usage(), file=sys.stderr)
        return 2
    path = str(path)
    if path.lower().startswith(("http://", "https://")):
        if getattr(args, "teams", False):
            return _ci_report_master(path, args)
        return _ci_report_jenkins(path, args)
    if getattr(args, "teams", False):
        print(
            "--teams needs the address (http or https) of a master build, not a "
            "local path. Leave it out for a local report.",
            file=sys.stderr,
        )
        return 1

    from src.tools.ci_tools import render_overview, test_report

    result: Dict[str, Any] = test_report(path)
    if result.get("status") == "error":
        print(result.get("error", "The report could not be read."), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(render_overview(result))
    return 0


def _ci_report_jenkins(address: str, args: argparse.Namespace) -> int:
    from src.core.ci.jenkins_reader import load_jenkins_settings, read_build

    settings = load_jenkins_settings()
    if not settings.address and not settings.token:
        print(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment.",
            file=sys.stderr,
        )
        return 1
    result = read_build(address, settings)
    if result.get("status") == "error":
        print(result.get("error", "The build could not be read."), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_render_build(result))
    return 0


def _render_build(result: Dict[str, Any]) -> str:
    """One Jenkins build as a person reads it: what happened, what to do."""
    from src.tools.ci_tools import render_overview

    build = result.get("build") or {}
    header = f"Jenkins build #{build.get('number')}"
    outcome = build.get("result")
    header += f": {outcome}" if outcome else ": (no result yet)"
    where = build.get("url")
    if where:
        header += f" at {where}"
    duration = build.get("duration_ms")
    if isinstance(duration, int):
        header += f" ({duration / 1000:.0f} s)"
    lines = [header + "."]
    lines.append(render_overview(dict(result.get("overview") or {})))
    stages = build.get("stages") or []
    if stages:
        lines.append(
            "Stages: "
            + ", ".join(f"{stage.get('name')} {stage.get('status')}" for stage in stages)
            + "."
        )
    for note in result.get("omitted") or []:
        text = str(note)
        lines.append(text if text.endswith(".") else text + ".")
    return "\n".join(lines)


def _ci_report_master(address: str, args: argparse.Namespace) -> int:
    from src.core.ci.jenkins_reader import load_jenkins_settings
    from src.core.ci.jenkins_tree import read_master

    settings = load_jenkins_settings()
    if not settings.address and not settings.token:
        print(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment.",
            file=sys.stderr,
        )
        return 1
    result = read_master(address, settings)
    if result.get("status") == "error":
        print(result.get("error", "The master build could not be read."), file=sys.stderr)
        return 1
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_render_master(result))
    return 0


def _render_master(result: Dict[str, Any]) -> str:
    """One master build and its teams as a person reads them."""
    master = result.get("master") or {}
    header = f"Jenkins master build #{master.get('number')}"
    if master.get("result"):
        header += f": {master['result']}"
    lines = [f"{header} — teams found as {result.get('teams_from')}."]
    rows = result.get("teams") or []
    if rows:
        lines.append(f"{len(rows)} team(s), one line each:")
        for row in rows:
            line = (
                f"  {row.get('team')}: {row.get('result') or 'no result'}"
                f" — {row.get('total', 0)} test(s), {row.get('failed', 0)} failed,"
                f" {row.get('broken', 0)} broken."
            )
            state = row.get("state")
            if state == "running":
                line += " Still running — the result is not final."
            elif state == "no report":
                line += " No test report was found."
            elif state == "not started":
                line += " The job never started."
            elif state == "aborted":
                line += " The job broke off."
            elif state == "could not be read":
                line += " The build could not be read."
            if row.get("address"):
                line += f" {row['address']}"
            lines.append(line)
    else:
        lines.append(str(result.get("message", "No teams were found.")))
    groups = result.get("groups") or []
    if groups:
        lines.append(f"{len(groups)} failure group(s) over all teams, largest first:")
        for entry in groups:
            teams = ", ".join(entry.get("teams") or [])
            line = f"  {entry['number']}. {entry['cause']} — {entry['size']} test(s)"
            if teams:
                line += f" [teams: {teams}]"
            lines.append(line)
            if entry.get("examples"):
                lines.append(f"     examples: {', '.join(entry['examples'])}")
    for note in result.get("omitted") or []:
        text = str(note)
        lines.append(text if text.endswith(".") else text + ".")
    lines.append(
        "For the data as JSON: codingagent ci report <address> --teams --json. "
        "In an agent task, the test_report tool with teams=True gives the same answer."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# add / test / remove — the settings of the user (CI-4 item 1).
# --------------------------------------------------------------------------


def _ci_add(args: argparse.Namespace) -> int:
    from src.core.ci.jenkins_reader import save_jenkins_settings

    address = str(getattr(args, "path", "") or "").strip()
    if not address:
        print(
            "Usage: codingagent ci add ADDRESS\n"
            "\n"
            "  ADDRESS  the address of your Jenkins server, for example "
            "https://jenkins.example.com",
            file=sys.stderr,
        )
        return 2
    parsed = urlparse(address)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        print(
            f"{address!r} does not look like an address. Use http:// or https:// "
            "with a host name, for example https://jenkins.example.com",
            file=sys.stderr,
        )
        return 1
    user = os.environ.get("CODINGAGENT_JENKINS_USER", "").strip()
    if not user:
        user = input("User name on the Jenkins server: ").strip()
    token = os.environ.get("CODINGAGENT_JENKINS_TOKEN", "").strip()
    if not token:
        token = getpass.getpass("API token (it is not shown): ").strip()
    if not user or not token:
        print(
            "Both a user name and an API token are needed. Run again: "
            "codingagent ci add ADDRESS",
            file=sys.stderr,
        )
        return 1
    save_jenkins_settings(address, user, token)
    print(
        f"Saved the Jenkins settings for {address} (user {user}). The token is "
        "stored with the other keys, never in the address."
    )
    print("Run: codingagent ci test  to check the sign-in.")
    return 0


def _ci_test(args: argparse.Namespace) -> int:
    from src.core.ci.jenkins_reader import load_jenkins_settings, test_connection

    settings = load_jenkins_settings()
    answer = test_connection(settings)
    if getattr(args, "json", False):
        print(json.dumps(answer, ensure_ascii=False, indent=2))
    elif answer.get("status") == "ok":
        print(f"Signed in as {answer.get('signed_in_as')} at {settings.address}.")
        if answer.get("jobs_readable"):
            print("The job list can be read.")
        else:
            print(f"Jobs: {answer.get('jobs_message')}.")
    else:
        print(
            answer.get("message", "The Jenkins server could not be checked."),
            file=sys.stderr,
        )
    return 0 if answer.get("status") == "ok" else 1


def _ci_remove(args: argparse.Namespace) -> int:
    from src.core.ci.jenkins_reader import clear_jenkins_settings
    from src.core.user_prefs import UserPrefs

    if not UserPrefs.load().get_jenkins_settings().get("address"):
        print("No Jenkins server is saved; nothing to remove.")
        return 0
    clear_jenkins_settings()
    print("Removed the saved Jenkins settings: address, user name and token.")
    return 0
