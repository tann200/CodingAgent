"""The master job and its teams (CI-5, day ticket D4).

A master build starts teams.  It is not known whether the teams are jobs
of their own or stages of one pipeline, so both are supported and the
answer says which one was found (``teams_from``: "downstream jobs",
"pipeline stages" or "none").

The builds of the teams are found in this order:

1. from the actions of the master build (an action that names the
   downstream builds it triggered);
2. else from the cause that each downstream build names: the job page of
   the master names the downstream projects, the latest build of each
   project is read, and its cause (``upstreamUrl``, ``upstreamProject``,
   ``upstreamBuild``) must name this master run;
3. else the pipeline stages are the teams, and the cases of the one
   report are attributed to a stage by the good start rule: the suite or
   the full name of a case holds the stage name (or a ``team`` label
   does).

Further levels are followed up to a limit.  Several teams load at the
same time, but only a few.  A team without a report, a job that broke
off, a job that never started, a build that runs still and a child that
cannot be read are each named as such; none of them is green.
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from src.core.ci import jenkins_reader
from src.core.ci.jenkins_reader import JenkinsSettings
from src.core.ci.overview import FAILING_STATUSES, filter_by_team, groups_of
from src.core.ci.report_files import TestCase, read_report

#: Several teams load at the same time, but only a few.
_MAX_WORKERS = 4
#: Further levels of the tree are followed up to this limit.
_MAX_TREE_DEPTH = 2
#: At most this many teams are read in one answer; the rest is named.
_MAX_TEAMS = 20
#: At most this many example test names per group in the answer.
_MAX_EXAMPLES = 2
#: The stage status that means "still running".
_RUNNING_STATUSES = ("IN_PROGRESS", "RUNNING", "QUEUED")

_BUILD_NUMBER_AT_END = re.compile(r"/(\d+)/?$")


def _error(message: str) -> Dict[str, Any]:
    return {"status": "error", "error": message}


def _team_name_from_url(url: str) -> str:
    """The job name of a Jenkins address.

    A build address ends with the build number (``.../job/team-beta/3/``);
    the job name is the part after the last ``job/`` that is not the build
    number.  A job address without a build number gives its own name.
    """
    parts = [part for part in urlparse(url).path.split("/") if part]
    name = ""
    for index in range(len(parts) - 1):
        if parts[index] == "job" and not parts[index + 1].isdigit():
            name = parts[index + 1]
    if name:
        return name
    for part in reversed(parts):
        if not part.isdigit():
            return part
    return parts[-1] if parts else url


def _project_of(job_url: str) -> str:
    """The Jenkins project name of a job address (``shop/release``)."""
    path = urlparse(job_url).path
    path = re.sub(r"^(?:/job/)+", "", path)
    return path.replace("/job/", "/")


def _job_url_of_build(build_url: str) -> str:
    """The address of the job a build belongs to."""
    return re.sub(r"/\d+/?$", "", build_url) + "/"


def _names_upstream(
    build_data: Dict[str, Any],
    master_number: Any,
    master_job_path: str,
    master_project: str,
) -> bool:
    """True when a build's cause names this master run."""
    actions = build_data.get("actions")
    if not isinstance(actions, list):
        return False
    for action in actions:
        if not isinstance(action, dict):
            continue
        causes = action.get("causes")
        if not isinstance(causes, list):
            continue
        for cause in causes:
            if not isinstance(cause, dict):
                continue
            if master_number is not None and cause.get("upstreamBuild") != master_number:
                continue
            upstream_url = str(cause.get("upstreamUrl") or "").rstrip("/")
            upstream_project = str(cause.get("upstreamProject") or "")
            if upstream_url.endswith(master_job_path.rstrip("/")):
                return True
            if master_project and upstream_project.endswith(master_project):
                return True
    return False


# --------------------------------------------------------------------------
# The paths to the children.
# --------------------------------------------------------------------------


def _child_refs_from_actions(
    build_data: Dict[str, Any], master_url: str
) -> List[Dict[str, Any]]:
    """The children the master build names in its own actions.

    An action whose list holds dictionaries with a ``url`` of a build (a
    path ending in ``/number/``) names a child directly; an entry with a
    job name and a build number is joined into a build address.  The
    exact shape differs with the trigger plugin — this is the anonymous
    example, to confirm on a real server.
    """
    from urllib.parse import urljoin

    children: List[Dict[str, Any]] = []
    actions = build_data.get("actions")
    if not isinstance(actions, list):
        return children
    for action in actions:
        if not isinstance(action, dict):
            continue
        for value in action.values():
            if not isinstance(value, list):
                continue
            for item in value:
                if not isinstance(item, dict):
                    continue
                url = item.get("url")
                if isinstance(url, str) and url:
                    joined = urljoin(master_url, url)
                    match = _BUILD_NUMBER_AT_END.search(urlparse(joined).path)
                    if match:
                        children.append(
                            {
                                "team": _team_name_from_url(joined),
                                "build_url": joined,
                                "number": int(match.group(1)),
                            }
                        )
                    continue
                name = item.get("jobName") or item.get("projectName")
                number = item.get("buildNumber") or item.get("buildId")
                if name and number:
                    job_path = "job/" + str(name).replace("/", "/job/")
                    build_url = urljoin(master_url, f"/{job_path}/{number}/")
                    children.append(
                        {
                            "team": str(name).split("/")[-1],
                            "build_url": build_url,
                            "number": int(number),
                        }
                    )
    return children


def _find_job_children(
    job_json: Dict[str, Any],
    master_number: Any,
    master_job_path: str,
    master_project: str,
    settings: JenkinsSettings,
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """The latest build of every downstream project that names this master.

    Returns ``(children, notes)``: a child without a build is "not
    started", a child whose build cannot be read is named as such, and a
    child whose cause names another build is left out with a note.
    """
    children: List[Dict[str, Any]] = []
    notes: List[str] = []
    projects = job_json.get("downstreamProjects")
    if not isinstance(projects, list):
        return children, notes
    for entry in projects:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        project_url = str(entry.get("url") or "")
        if not name or not project_url:
            continue
        if not project_url.endswith("/"):
            project_url += "/"
        response, _final, failure = jenkins_reader._fetch(
            project_url + "api/json", settings
        )
        if failure is not None or response.status_code != 200:
            code = response.status_code if failure is None else "?"
            children.append(
                {"team": name, "build_url": None, "number": None,
                 "problem": f"the job page could not be read (HTTP {code})"}
            )
            if failure is None:
                response.close()
            continue
        try:
            job_data = json.loads(response.text)
        except ValueError:
            job_data = {}
        response.close()
        last_build = job_data.get("lastBuild") if isinstance(job_data, dict) else None
        if not isinstance(last_build, dict) or not last_build.get("url"):
            children.append(
                {"team": name, "build_url": None, "number": None,
                 "problem": "never started: the job has no build yet"}
            )
            continue
        build_url = str(last_build["url"])
        response2, _final2, failure2 = jenkins_reader._fetch(
            build_url + "api/json", settings
        )
        if failure2 is not None or response2.status_code != 200:
            code = response2.status_code if failure2 is None else "?"
            children.append(
                {"team": name, "build_url": build_url, "number": None,
                 "problem": f"the build could not be read (HTTP {code})"}
            )
            if failure2 is None:
                response2.close()
            continue
        try:
            build_data = json.loads(response2.text)
        except ValueError:
            build_data = {}
        response2.close()
        number = build_data.get("number") if isinstance(build_data, dict) else None
        if isinstance(build_data, dict) and _names_upstream(
            build_data, master_number, master_job_path, master_project
        ):
            children.append(
                {"team": name, "build_url": build_url,
                 "number": number if isinstance(number, int) else None,
                 "problem": None}
            )
        else:
            notes.append(
                f"{name}: the latest build was started by another build; it is "
                "not a team of this master run"
            )
    return children, notes


# --------------------------------------------------------------------------
# One team: its build, its report, its state.
# --------------------------------------------------------------------------


def _row(team: str, state: str, result: Any, address: str,
         totals: Optional[Dict[str, int]] = None, note: Optional[str] = None) -> Dict[str, Any]:
    totals = totals or {}
    row: Dict[str, Any] = {
        "team": team,
        "state": state,
        "result": result,
        "total": totals.get("tests", 0),
        "failed": totals.get("failed", 0),
        "broken": totals.get("broken", 0),
        "passed": totals.get("passed", 0),
        "skipped": totals.get("skipped", 0),
        "address": address,
        "green": bool(
            state == "finished"
            and result == "SUCCESS"
            and totals.get("failed", 0) == 0
            and totals.get("broken", 0) == 0
        ),
    }
    if note:
        row["note"] = note
    return row


def _load_child(
    child: Dict[str, Any], settings: JenkinsSettings
) -> Tuple[Dict[str, Any], List[TestCase], List[str]]:
    """Read one team's build; returns the row, its cases and notes.

    Only readable children come here; the callers handle the problems.
    """
    team = str(child["team"])
    build_url = child.get("build_url")
    if not build_url:
        return _row(team, "could not be read", None, ""), [], []
    result = jenkins_reader.read_build(str(build_url), settings)
    if result.get("status") == "error":
        return (
            _row(team, "could not be read", None, str(build_url)),
            [],
            [f"{team}: {result.get('error', 'the build could not be read')}"],
        )
    build = result.get("build") or {}
    overview = result.get("overview") or {}
    totals = overview.get("totals") or {}
    outcome = build.get("result")
    address = str(build.get("url") or build_url)
    try:
        cases = list(read_report(result["cache_dir"]).cases)
    except Exception:
        cases = []
    if outcome == "ABORTED":
        state = "aborted"
    elif outcome is None:
        return (
            _row(team, "running", None, address, totals,
                 note="still running — the result is not final"),
            cases,
            [],
        )
    elif not cases and not totals.get("files"):
        state = "no report"
    else:
        state = "finished"
    return _row(team, state, outcome, address, totals), cases, []


def _load_children(
    children: List[Dict[str, Any]], settings: JenkinsSettings
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, List[TestCase]]], List[str]]:
    """Read the teams at the same time, but only a few."""
    rows: List[Dict[str, Any]] = []
    loaded: List[Tuple[str, List[TestCase]]] = []
    notes: List[str] = []
    if not children:
        return rows, loaded, notes
    with ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, len(children))) as pool:
        for row, cases, row_notes in pool.map(
            lambda child: _load_child(child, settings), children
        ):
            rows.append(row)
            if cases:
                loaded.append((str(row["team"]), cases))
            notes.extend(row_notes)
    return rows, loaded, notes


# --------------------------------------------------------------------------
# The groups over all teams.
# --------------------------------------------------------------------------


def _groups_over_teams(
    loaded: List[Tuple[str, List[TestCase]]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """One group per cause, however many teams it spans."""
    team_of: Dict[Tuple[str, str], Set[str]] = {}
    failing: List[TestCase] = []
    for team, cases in loaded:
        for case in cases:
            if case.status in FAILING_STATUSES:
                failing.append(case)
                team_of.setdefault((case.name, case.full_name), set()).add(team)
    groups, _failing = groups_of(failing, None)
    entries: List[Dict[str, Any]] = []
    for index, item in enumerate(groups):
        teams: Set[str] = set()
        for case in item.cases:
            teams |= team_of.get((case.name, case.full_name), set())
        entries.append(
            {
                "number": index + 1,
                "cause": item.cause,
                "size": len(item.cases),
                "teams": sorted(teams),
                "examples": [case.name for case in item.cases[:_MAX_EXAMPLES]],
            }
        )
    return entries, []


def _cases_by_team(
    rows: List[Dict[str, Any]],
    loaded: List[Tuple[str, List[TestCase]]],
) -> Dict[str, Dict[str, Any]]:
    """Each loaded team's cases with the address of its build (D9b item 1).

    Only the tool's filtered master path asks for this
    (``read_master(..., include_cases=True)``); the answer a person reads
    does not carry it, so the extra keys never reach a rendered report.
    """
    address_of = {str(row["team"]): str(row.get("address") or "") for row in rows}
    return {
        team: {"address": address_of.get(team, ""), "cases": list(cases)}
        for team, cases in loaded
    }


def _totals_over_teams(
    rows: List[Dict[str, Any]], groups: List[Dict[str, Any]]
) -> Dict[str, int]:
    return {
        "teams": len(rows),
        "tests": sum(row["total"] for row in rows),
        "failed": sum(row["failed"] for row in rows),
        "broken": sum(row["broken"] for row in rows),
        "passed": sum(row["passed"] for row in rows),
        "skipped": sum(row["skipped"] for row in rows),
        "groups": len(groups),
    }


# --------------------------------------------------------------------------
# The stages model: the teams are the pipeline stages.
# --------------------------------------------------------------------------


def _teams_from_stages(
    stages: List[Any], cases: List[TestCase], master_url: str
) -> Tuple[List[Dict[str, Any]], List[Tuple[str, List[TestCase]]]]:
    """One team per stage; the cases of the one report are attributed.

    The good start rule is the same rule as the ``team`` filter of the
    report itself (``overview.filter_by_team``): a case belongs to a
    stage when the suite or the full name holds the stage name, or a
    ``team`` label does.  The rule is a setting later; this is its good
    start value, shared by construction with the tool's ``team`` filter.
    """
    rows: List[Dict[str, Any]] = []
    loaded: List[Tuple[str, List[TestCase]]] = []
    for stage in stages:
        if not isinstance(stage, dict):
            continue
        name = str(stage.get("name") or "")
        if not name:
            continue
        matched = filter_by_team(tuple(cases), name)
        status = str(stage.get("status") or "")
        totals = {
            "tests": len(matched),
            "failed": sum(1 for case in matched if case.status == "failed"),
            "broken": sum(1 for case in matched if case.status == "broken"),
            "passed": sum(1 for case in matched if case.status == "passed"),
            "skipped": sum(1 for case in matched if case.status == "skipped"),
            "files": 1 if matched else 0,
        }
        if status.upper() in _RUNNING_STATUSES:
            row = _row(name, "running", status, master_url, totals,
                       note="the stage is still running — the result is not final")
        elif not matched:
            row = _row(name, "no report", status, master_url, totals)
        else:
            row = _row(name, "finished", status, master_url, totals)
        rows.append(row)
        loaded.append((name, matched))
    return rows, loaded


# --------------------------------------------------------------------------
# The master build and its teams.
# --------------------------------------------------------------------------


def read_master(
    url: str,
    settings: JenkinsSettings,
    max_depth: int = _MAX_TREE_DEPTH,
    max_teams: int = _MAX_TEAMS,
    include_cases: bool = False,
) -> Dict[str, Any]:
    """The master build and its teams (CI-5): one line per team, then the
    groups over all teams.  The answer says which model was found.

    ``include_cases`` (D9b item 1) adds ``cases_by_team`` — each loaded
    team's cases with the address of its build — so the tool can apply its
    group/test/status/team filters to the cases of all teams.  The default
    answer a person reads does not carry it.
    """
    master_url = (url or "").strip()
    if not master_url:
        return _error(
            "No build address given. Point at one build of a Jenkins job."
        )
    if not master_url.endswith("/"):
        master_url += "/"
    parsed = urlparse(master_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return _error(
            f"'{master_url}' is not an http or https address. Check the address "
            "of the Jenkins server: codingagent ci add ADDRESS"
        )
    match = _BUILD_NUMBER_AT_END.search(parsed.path)
    if not match:
        return _error(
            f"'{master_url}' does not end with a build number. Point at one "
            "build of a Jenkins job, for example .../job/shop/12/"
        )
    if not (settings.address or "").strip():
        return _error(
            "No Jenkins server is saved. Run: codingagent ci add ADDRESS, or set "
            "CODINGAGENT_JENKINS_ADDRESS, CODINGAGENT_JENKINS_USER and "
            "CODINGAGENT_JENKINS_TOKEN in the environment."
        )

    job_url = _job_url_of_build(master_url)
    job_path = urlparse(job_url).path
    project = _project_of(job_url)

    response, final, failure = jenkins_reader._fetch(
        master_url + "api/json", settings
    )
    if failure is not None:
        return failure
    if response.status_code == 401:
        response.close()
        return _error(
            f"The server at {final} refused the sign-in (401). The address or "
            "the token is wrong. Run: codingagent ci add ADDRESS to save the "
            "right ones."
        )
    if response.status_code != 200:
        code = response.status_code
        response.close()
        return _error(
            f"The server answered HTTP {code} for the build at {final}. Check "
            "that the address is the master build of a Jenkins job."
        )
    try:
        master_data = json.loads(response.text)
    except ValueError:
        response.close()
        return _error(
            f"The build at {final} did not answer with JSON. Point the address "
            "at the master build itself."
        )
    response.close()
    if not isinstance(master_data, dict):
        return _error(f"The build at {final} answered with unexpected data.")

    number = master_data.get("number")
    omitted: List[str] = []

    # 1. The children the master names in its own actions.
    children = _child_refs_from_actions(master_data, master_url)
    # 2. Else the cause each downstream build names.
    if not children:
        response, _final, failure = jenkins_reader._fetch(
            job_url + "api/json", settings
        )
        if failure is None and response.status_code == 200:
            try:
                job_data = json.loads(response.text)
            except ValueError:
                job_data = {}
            response.close()
            found, notes = _find_job_children(
                job_data if isinstance(job_data, dict) else {},
                number,
                job_path,
                project,
                settings,
            )
            children = found
            omitted.extend(notes)
        elif failure is not None:
            pass  # the failure surfaces through the stages check below
        else:
            code = response.status_code
            response.close()
            if code not in (403, 404):
                omitted.append(
                    f"the job page of the master answered HTTP {code}; the "
                    "downstream projects could not be read"
                )

    # 3. Else the stages are the teams.
    if not children:
        master_result = jenkins_reader.read_build(master_url, settings)
        if master_result.get("status") == "error":
            return _error(str(master_result.get("error", "The build could not be read.")))
        stages = (master_result.get("build") or {}).get("stages") or []
        if not stages:
            return {
                "status": "ok",
                "master": {
                    "url": master_url,
                    "number": number,
                    "result": (master_result.get("build") or {}).get("result"),
                },
                "teams_from": "none",
                "teams": [],
                "groups": [],
                "message": (
                    "No downstream builds and no pipeline stages were found; "
                    "this is a single build. Read it with the test_report tool "
                    "or with: codingagent ci report " + master_url
                ),
                "omitted": omitted,
            }
        try:
            cases = list(read_report(master_result["cache_dir"]).cases)
        except Exception:
            cases = []
        rows, loaded = _teams_from_stages(stages, cases, master_url)
        if len(rows) > max_teams:
            omitted.append(
                f"only the first {max_teams} team(s) were read; the rest were "
                "left out (the limit is a limit)"
            )
            rows = rows[:max_teams]
            loaded = loaded[:max_teams]
        groups, _ = _groups_over_teams(loaded)
        return {
            "status": "ok",
            "master": {
                "url": master_url,
                "number": number,
                "result": (master_result.get("build") or {}).get("result"),
            },
            "teams_from": "pipeline stages",
            "teams": rows,
            "groups": groups,
            "totals": _totals_over_teams(rows, groups),
            "omitted": omitted,
            "next": (
                "One line per team, then the groups over all teams. Ask for one "
                "team's cases with the test_report tool and team=<name>; the "
                "cases of one group with group=<number>."
            ),
            **({"cases_by_team": _cases_by_team(rows, loaded)} if include_cases else {}),
        }

    # The jobs model: follow further levels up to a limit, then load.
    all_rows: List[Dict[str, Any]] = []
    all_loaded: List[Tuple[str, List[TestCase]]] = []
    frontier = children
    depth = 1
    while frontier:
        # The team limit is applied before loading, and names the rest.
        room = max_teams - len(all_rows)
        if room <= 0:
            for child in frontier:
                omitted.append(
                    f"{child['team']}: left out — the limit is {max_teams} team(s)"
                )
            break
        kept = frontier[:room]
        for child in frontier[room:]:
            omitted.append(
                f"{child['team']}: left out — the limit is {max_teams} team(s)"
            )
        readable = [child for child in kept if not child.get("problem")]
        # One row per kept child, in the order the job page names them: a
        # problem child gets its row now; a readable child gets its row
        # from the parallel load, and the two are merged back into this
        # order, so a person reads the list in job order.
        level_rows: List[Optional[Dict[str, Any]]] = []
        for child in kept:
            if not child.get("problem"):
                level_rows.append(None)
                continue
            problem = str(child["problem"])
            state = "not started" if "never started" in problem else "could not be read"
            level_rows.append(
                _row(
                    str(child["team"]),
                    state,
                    None,
                    str(child.get("build_url") or ""),
                )
            )
            omitted.append(f"{child['team']}: {problem}")
        rows, loaded, notes = _load_children(readable, settings)
        row_iter = iter(rows)
        for slot in level_rows:
            all_rows.append(slot if slot is not None else next(row_iter))
        all_loaded.extend(loaded)
        omitted.extend(notes)
        if depth >= max_depth:
            break
        # The next level: the job page of every readable child.
        next_frontier: List[Dict[str, Any]] = []
        for child in readable:
            child_url = str(child.get("build_url") or "")
            child_number = child.get("number")
            if not child_url:
                continue
            child_job_url = _job_url_of_build(child_url)
            response, _final, failure = jenkins_reader._fetch(
                child_job_url + "api/json", settings
            )
            if failure is not None or response.status_code != 200:
                if failure is None:
                    response.close()
                continue
            try:
                child_job = json.loads(response.text)
            except ValueError:
                child_job = {}
            response.close()
            if not isinstance(child_job, dict):
                continue
            found, child_notes = _find_job_children(
                child_job,
                child_number,
                urlparse(child_job_url).path,
                _project_of(child_job_url),
                settings,
            )
            next_frontier.extend(found)
            omitted.extend(child_notes)
        if not next_frontier:
            break
        frontier = next_frontier
        depth += 1

    groups, _ = _groups_over_teams(all_loaded)
    return {
        "status": "ok",
        "master": {
            "url": master_url,
            "number": number,
            "result": master_data.get("result"),
        },
        "teams_from": "downstream jobs",
        "teams": all_rows,
        "groups": groups,
        "totals": _totals_over_teams(all_rows, groups),
        "omitted": omitted,
        "next": (
            "One line per team, then the groups over all teams. Ask for one "
            "team's cases with the test_report tool and team=<name>; the "
            "cases of one group with group=<number>."
        ),
        **({"cases_by_team": _cases_by_team(all_rows, all_loaded)} if include_cases else {}),
    }
