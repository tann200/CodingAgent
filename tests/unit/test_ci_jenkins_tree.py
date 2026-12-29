"""tests/unit/test_ci_jenkins_tree.py — CI-5 (day ticket D4): the master job and its teams.

A master build starts teams.  It is not known whether the teams are jobs
of their own or stages of one pipeline, so both are supported and the
answer says which one was found (``teams_from``).

The tests run against a stdlib fake Jenkins with this topology (the
anonymous example of the public documentation; what a real server must
confirm is listed in docs/plans/day/REPORT.md, D4):

* the master job ``shop/release`` with build 42;
* its job page names four downstream projects (team-alpha, team-beta,
  team-gamma, team-delta); team-epsilon, team-zeta, team-omega and
  team-sub can be added by the tests;
* each team job names its latest build, and that build's cause names the
  upstream master (``upstreamUrl``, ``upstreamProject``, ``upstreamBuild``);
* team-alpha's report is the D1 junit fixture; team-beta's report holds
  one ECONNREFUSED error (the same cause as two of alpha's, so the
  groups over all teams merge into one group with two teams); team-gamma
  holds no report file; team-delta is still running (no result);
  team-epsilon never started (no last build); team-zeta broke off
  (ABORTED); team-omega's build cannot be read (404);
* team-sub is the build of a team of a team (the depth limit);
* a second master (``shop/triggered`` build 8) names its children in its
  own actions (the "from its actions" path, before the cause path);
* a third master (``shop/mono`` build 9) has pipeline stages instead of
  downstream jobs: the teams are the stage names, and the cases of the
  one report are attributed by the good start rule (the suite or the
  full name holds the team name).
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ci"
JUNIT_BYTES = (FIXTURES / "junit.xml").read_bytes()

#: One ECONNREFUSED error (the same cause as two cases of the alpha report)
#: and one passed test.
BETA_JUNIT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<testsuite name="beta-tests" tests="2" failures="0" errors="1" skipped="0" time="1.0">\n'
    '<testcase classname="beta.Tests" name="Checkout &gt; login works" time="0.5">\n'
    '<error message="connect ECONNREFUSED 10.0.0.9:9999" type="Error">a trace</error>\n'
    "</testcase>\n"
    '<testcase classname="beta.Tests" name="Checkout &gt; ok" time="0.2"/>\n'
    "</testsuite>\n"
).encode("utf-8")

#: Three suites named after the stage names: alpha passes, beta fails
#: with the ECONNREFUSED cause, gamma is skipped.
STAGE_JUNIT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<testsuites tests="4" failures="0" errors="1" skipped="1">\n'
    '<testsuite name="alpha-tests" tests="1" failures="0" errors="0" skipped="0" time="0.4">\n'
    '<testcase classname="alpha.Tests" name="alpha smoke" time="0.4"/>\n'
    "</testsuite>\n"
    '<testsuite name="beta-tests" tests="2" failures="0" errors="1" skipped="0" time="0.8">\n'
    '<testcase classname="beta.Tests" name="beta total" time="0.6">\n'
    '<error message="connect ECONNREFUSED 10.0.0.9:9999" type="Error">a trace</error>\n'
    "</testcase>\n"
    '<testcase classname="beta.Tests" name="beta login" time="0.2"/>\n'
    "</testsuite>\n"
    '<testsuite name="gamma-tests" tests="1" failures="0" errors="0" skipped="1" time="0.1">\n'
    '<testcase classname="gamma.Tests" name="gamma smoke" time="0.1"><skipped/></testcase>\n'
    "</testsuite>\n"
    "</testsuites>\n"
).encode("utf-8")

ONE_PASS_JUNIT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<testsuite name="sub-tests" tests="1" failures="0" errors="0" skipped="0" time="0.3">\n'
    '<testcase classname="sub.Tests" name="sub smoke" time="0.3"/>\n'
    "</testsuite>\n"
).encode("utf-8")

RELEASE = "/job/shop/job/release"
ALPHA = "/job/shop/job/team-alpha"
BETA = "/job/shop/job/team-beta"
GAMMA = "/job/shop/job/team-gamma"
DELTA = "/job/shop/job/team-delta"
EPSILON = "/job/shop/job/team-epsilon"
ZETA = "/job/shop/job/team-zeta"
OMEGA = "/job/shop/job/team-omega"
SUB = "/job/shop/job/team-sub"
TRIGGERED = "/job/shop/job/triggered"
MONO = "/job/shop/job/mono"
SOLO = "/job/shop/job/solo"


def _upstream_cause(base: str, job_path: str, project: str, number: int) -> List[Dict[str, Any]]:
    """The cause a downstream build names for its upstream master."""
    return [
        {
            "_class": "hudson.model.CauseAction",
            "causes": [
                {
                    "_class": "hudson.model.Cause$UpstreamCause",
                    "shortDescription": f"Started by upstream project {project} build {number}",
                    "upstreamUrl": f"{base}{job_path}/",
                    "upstreamProject": project,
                    "upstreamBuild": number,
                }
            ],
        }
    ]


class _TreeHandler(BaseHTTPRequestHandler):
    server_version = "FakeJenkinsTree/1.0"

    def log_message(self, *_args: Any) -> None:
        pass

    def _send(self, code: int, body: bytes, content_type: str = "application/json") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, data: Any, code: int = 200) -> None:
        self._send(code, json.dumps(data).encode("utf-8"))

    def do_GET(self) -> None:  # noqa: N802
        server: _TreeServer = self.server  # type: ignore[assignment]
        server.requests.append((self.command, self.path))
        self._route(server)

    def _route(self, server: "_TreeServer") -> None:
        path = self.path
        if path in server.jobs:
            self._json(server.jobs[path])
            return
        for artifact_path, data, content_type in server.artifacts:
            if path == artifact_path:
                self._send(200, data, content_type)
                return
        if path.endswith("/consoleText"):
            self._send(200, b"a team log line\n", "text/plain")
            return
        if path.endswith("/wfapi/describe"):
            stages = server.stages.get(path)
            if stages is None:
                self._send(404, b'{"error":"not found"}')
            else:
                self._json({"stages": stages})
            return
        self._send(404, b'{"error":"not found"}')


class _TreeServer(ThreadingHTTPServer):
    daemon_threads = True
    base: str = ""
    jobs: Dict[str, Any] = {}
    artifacts: List[Tuple[str, bytes, str]] = []
    stages: Dict[str, Any] = {}

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _TreeHandler)
        self.requests: List[Tuple[str, str]] = []
        self.base = f"http://127.0.0.1:{self.server_address[1]}"
        self._build_topology()

    # ---- the shapes of the public documentation ----

    def _build(
        self,
        number: int,
        result: Optional[str],
        job_url: str,
        artifacts: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return {
            "number": number,
            "result": result,
            "duration": 30_000,
            "timestamp": 1_767_000_000_000,
            "url": f"{job_url}{number}/",
            "actions": [],
            "changeSets": [],
            "artifacts": [{"relativePath": name} for name in (artifacts or [])],
        }

    def _job(
        self, name: str, job_url: str, last_build: Optional[Dict[str, Any]],
        downstream: Optional[List[Dict[str, str]]] = None,
    ) -> Dict[str, Any]:
        job: Dict[str, Any] = {"name": name, "url": job_url}
        if last_build is not None:
            job["lastBuild"] = last_build
        if downstream is not None:
            job["downstreamProjects"] = downstream
        return job

    def _build_topology(self) -> None:
        base = self.base
        jobs = self.jobs
        artifacts: List[Tuple[str, bytes, str]] = []

        default_projects = [
            {"name": "team-alpha", "url": f"{base}{ALPHA}/"},
            {"name": "team-beta", "url": f"{base}{BETA}/"},
            {"name": "team-gamma", "url": f"{base}{GAMMA}/"},
            {"name": "team-delta", "url": f"{base}{DELTA}/"},
        ]
        jobs[f"{RELEASE}/api/json"] = self._job(
            "release", f"{base}{RELEASE}/",
            {"number": 42, "url": f"{base}{RELEASE}/42/"},
            downstream=default_projects,
        )
        jobs[f"{RELEASE}/42/api/json"] = {
            "number": 42,
            "result": "FAILURE",
            "duration": 90_000,
            "timestamp": 1_767_000_000_000,
            "url": f"{base}{RELEASE}/42/",
            "actions": [
                {
                    "_class": "hudson.model.ParametersAction",
                    "parameters": [
                        {
                            "_class": "hudson.model.StringParameterValue",
                            "name": "BRANCH",
                            "value": "main",
                        }
                    ],
                }
            ],
            "changeSets": [],
            "artifacts": [],
        }

        # The team jobs name their latest builds; the builds name the cause.
        jobs[f"{ALPHA}/api/json"] = self._job(
            "team-alpha", f"{base}{ALPHA}/", {"number": 7, "url": f"{base}{ALPHA}/7/"}
        )
        jobs[f"{BETA}/api/json"] = self._job(
            "team-beta", f"{base}{BETA}/", {"number": 3, "url": f"{base}{BETA}/3/"}
        )
        jobs[f"{GAMMA}/api/json"] = self._job(
            "team-gamma", f"{base}{GAMMA}/", {"number": 5, "url": f"{base}{GAMMA}/5/"}
        )
        jobs[f"{DELTA}/api/json"] = self._job(
            "team-delta", f"{base}{DELTA}/", {"number": 9, "url": f"{base}{DELTA}/9/"}
        )
        jobs[f"{EPSILON}/api/json"] = self._job("team-epsilon", f"{base}{EPSILON}/", None)
        jobs[f"{ZETA}/api/json"] = self._job(
            "team-zeta", f"{base}{ZETA}/", {"number": 2, "url": f"{base}{ZETA}/2/"}
        )
        jobs[f"{OMEGA}/api/json"] = self._job(
            "team-omega", f"{base}{OMEGA}/", {"number": 60, "url": f"{base}{OMEGA}/60/"}
        )
        jobs[f"{SUB}/api/json"] = self._job(
            "team-sub", f"{base}{SUB}/", {"number": 4, "url": f"{base}{SUB}/4/"}
        )

        def team_build(
            job_path: str, project: str, number: int, result: Optional[str],
            artifacts: Optional[List[str]],
        ) -> Dict[str, Any]:
            data = self._build(number, result, f"{base}{job_path}/", artifacts)
            data["actions"].extend(
                _upstream_cause(base, RELEASE, "shop/release", 42)
            )
            return data

        jobs[f"{ALPHA}/7/api/json"] = team_build(
            ALPHA, "shop/team-alpha", 7, "FAILURE", ["allure-results/junit.xml"]
        )
        jobs[f"{BETA}/3/api/json"] = team_build(
            BETA, "shop/team-beta", 3, "FAILURE", ["allure-results/junit.xml"]
        )
        jobs[f"{GAMMA}/5/api/json"] = team_build(
            GAMMA, "shop/team-gamma", 5, "FAILURE", ["allure-results/notes.txt"]
        )
        jobs[f"{DELTA}/9/api/json"] = team_build(
            DELTA, "shop/team-delta", 9, None, []
        )
        jobs[f"{ZETA}/2/api/json"] = team_build(
            ZETA, "shop/team-zeta", 2, "ABORTED", ["allure-results/junit.xml"]
        )
        # team-omega's build 60 is not routed: it cannot be read.
        sub_build = self._build(4, "SUCCESS", f"{base}{SUB}/", ["allure-results/junit.xml"])
        sub_build["actions"].extend(_upstream_cause(base, ALPHA, "shop/team-alpha", 7))
        jobs[f"{SUB}/4/api/json"] = sub_build

        artifacts += [
            (f"{ALPHA}/7/artifact/allure-results/junit.xml", JUNIT_BYTES, "application/xml"),
            (f"{BETA}/3/artifact/allure-results/junit.xml", BETA_JUNIT, "application/xml"),
            (f"{GAMMA}/5/artifact/allure-results/notes.txt", b"a note\n", "text/plain"),
            (f"{ZETA}/2/artifact/allure-results/junit.xml", BETA_JUNIT, "application/xml"),
            (f"{SUB}/4/artifact/allure-results/junit.xml", ONE_PASS_JUNIT, "application/xml"),
        ]
        self.artifacts = artifacts

        # The triggered master names its children in its own actions.
        jobs[f"{TRIGGERED}/8/api/json"] = {
            "number": 8,
            "result": "FAILURE",
            "duration": 20_000,
            "timestamp": 1_767_000_000_000,
            "url": f"{base}{TRIGGERED}/8/",
            "actions": [
                {
                    "_class": "example.trigger.Action",
                    "downstreamBuilds": [{"url": f"{base}{BETA}/3/"}],
                }
            ],
            "changeSets": [],
            "artifacts": [],
        }

        # The mono master has pipeline stages instead of downstream jobs.
        jobs[f"{MONO}/9/api/json"] = {
            "number": 9,
            "result": "FAILURE",
            "duration": 40_000,
            "timestamp": 1_767_000_000_000,
            "url": f"{base}{MONO}/9/",
            "actions": [],
            "changeSets": [],
            "artifacts": [{"relativePath": "allure-results/junit.xml"}],
        }
        self.stages[f"{MONO}/9/wfapi/describe"] = [
            {"name": "alpha", "status": "SUCCESS", "durationMillis": 5_000},
            {"name": "beta", "status": "FAILURE", "durationMillis": 9_000},
            {"name": "gamma", "status": "IN_PROGRESS", "durationMillis": 1_000},
        ]
        self.artifacts.append(
            (f"{MONO}/9/artifact/allure-results/junit.xml", STAGE_JUNIT, "application/xml")
        )

        # A solo master: no children, no stages.
        jobs[f"{SOLO}/5/api/json"] = {
            "number": 5,
            "result": "SUCCESS",
            "duration": 10_000,
            "timestamp": 1_767_000_000_000,
            "url": f"{base}{SOLO}/5/",
            "actions": [],
            "changeSets": [],
            "artifacts": [],
        }


@pytest.fixture
def tree_server():
    server = _TreeServer()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def settings(tmp_path, monkeypatch, tree_server):
    from src.core.ci.jenkins_reader import JenkinsSettings

    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("CODINGAGENT_JENKINS_TOKEN", raising=False)
    return JenkinsSettings(address=tree_server.base, user="anna", token="not-a-real-token")


def _master_url(tree_server, job: str = RELEASE, number: int = 42) -> str:
    return f"{tree_server.base}{job}/{number}/"


def _team(result: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    for team in result.get("teams") or []:
        if team.get("team") == name:
            return team
    return None


def _add_project(tree_server, name: str, path: str) -> None:
    tree_server.jobs[f"{RELEASE}/api/json"]["downstreamProjects"].append(
        {"name": name, "url": f"{tree_server.base}{path}/"}
    )


# ------------------------------------------------- the done-when of CI-5


def test_a_master_with_four_teams_gives_a_right_overview(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    result = read_master(_master_url(tree_server), settings)
    assert result["status"] == "ok", result
    assert result["teams_from"] == "downstream jobs"
    names = sorted(team["team"] for team in result["teams"])
    assert names == ["team-alpha", "team-beta", "team-delta", "team-gamma"]

    alpha = _team(result, "team-alpha")
    assert alpha["result"] == "FAILURE"
    assert alpha["state"] == "finished"
    assert alpha["total"] == 7
    assert alpha["failed"] == 2
    assert alpha["broken"] == 2

    beta = _team(result, "team-beta")
    assert beta["total"] == 2
    assert beta["broken"] == 1  # an <error> element is broken, not failed

    # A team without a report is named as such, and is not green.
    gamma = _team(result, "team-gamma")
    assert gamma["state"] == "no report"
    assert gamma["result"] == "FAILURE"
    assert gamma["total"] == 0

    # A build that runs still: said so, and not final.
    delta = _team(result, "team-delta")
    assert delta["state"] == "running"
    assert delta["result"] is None
    assert "not final" in str(delta.get("note", ""))

    # The same cause in two teams is one group with two teams.
    refused = [group for group in result["groups"] if "ECONNREFUSED" in group["cause"]]
    assert len(refused) == 1
    assert refused[0]["size"] == 3
    assert sorted(refused[0]["teams"]) == ["team-alpha", "team-beta"]
    # Groups over all teams come after the team lines and are ranked.
    sizes = [group["size"] for group in result["groups"]]
    assert sizes == sorted(sizes, reverse=True)


def test_the_stages_model_is_supported_and_says_so(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    result = read_master(_master_url(tree_server, job=MONO, number=9), settings)
    assert result["status"] == "ok", result
    assert result["teams_from"] == "pipeline stages"
    names = sorted(team["team"] for team in result["teams"])
    assert names == ["alpha", "beta", "gamma"]

    alpha = _team(result, "alpha")
    assert alpha["result"] == "SUCCESS"
    assert alpha["total"] == 1
    beta = _team(result, "beta")
    assert beta["result"] == "FAILURE"
    assert beta["broken"] == 1
    gamma = _team(result, "gamma")
    assert gamma["state"] == "running"  # the stage is IN_PROGRESS


# --------------------------------------------- the paths to the children


def test_the_path_through_actions_comes_first(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    result = read_master(_master_url(tree_server, job=TRIGGERED, number=8), settings)
    assert result["status"] == "ok", result
    assert result["teams_from"] == "downstream jobs"
    beta = _team(result, "team-beta")
    assert beta is not None
    assert beta["total"] == 2


def test_a_master_without_teams_says_so(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    result = read_master(_master_url(tree_server, job=SOLO, number=5), settings)
    assert result["status"] == "ok", result
    assert result["teams_from"] == "none"
    assert result["teams"] == []
    assert result.get("message")


# --------------------------------- the states that are not green (D4)


def test_a_job_that_never_started_is_named(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    _add_project(tree_server, "team-epsilon", EPSILON)
    result = read_master(_master_url(tree_server), settings)
    epsilon = _team(result, "team-epsilon")
    assert epsilon is not None
    assert epsilon["state"] == "not started"
    assert epsilon["total"] == 0


def test_a_job_that_broke_off_is_named(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    _add_project(tree_server, "team-zeta", ZETA)
    result = read_master(_master_url(tree_server), settings)
    zeta = _team(result, "team-zeta")
    assert zeta is not None
    assert zeta["state"] == "aborted"
    assert zeta["result"] == "ABORTED"


def test_the_teams_stay_in_the_order_the_job_page_names(tree_server, settings) -> None:
    """The ordering finding: a team that never started or broke off keeps
    its place in the job order; it is not pulled to the front because its
    build is read a different way (D4 rule-4 finding)."""
    from src.core.ci.jenkins_tree import read_master

    _add_project(tree_server, "team-epsilon", EPSILON)  # never started
    _add_project(tree_server, "team-zeta", ZETA)  # broke off
    result = read_master(_master_url(tree_server), settings)
    # The order the job page names them, problem teams in their place.
    assert [team["team"] for team in result["teams"]] == [
        "team-alpha",
        "team-beta",
        "team-gamma",
        "team-delta",
        "team-epsilon",
        "team-zeta",
    ]


def test_a_child_that_cannot_be_read_is_named(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    _add_project(tree_server, "team-omega", OMEGA)
    result = read_master(_master_url(tree_server), settings)
    omega = _team(result, "team-omega")
    assert omega is not None
    assert omega["state"] == "could not be read"
    assert any("team-omega" in note for note in result["omitted"])


# ------------------------------------------------ the depth of the tree


def test_children_of_children_are_followed_up_to_a_limit(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    tree_server.jobs[f"{ALPHA}/api/json"]["downstreamProjects"] = [
        {"name": "team-sub", "url": f"{tree_server.base}{SUB}/"}
    ]

    deep = read_master(_master_url(tree_server), settings)
    assert _team(deep, "team-sub") is not None  # one level deeper, followed

    shallow = read_master(_master_url(tree_server), settings, max_depth=1)
    assert _team(shallow, "team-sub") is None  # the limit is a limit


def test_the_number_of_teams_is_limited(tree_server, settings) -> None:
    from src.core.ci.jenkins_tree import read_master

    _add_project(tree_server, "team-epsilon", EPSILON)
    _add_project(tree_server, "team-zeta", ZETA)
    result = read_master(_master_url(tree_server), settings, max_teams=3)
    assert len(result["teams"]) == 3
    assert any("team" in note for note in result["omitted"])


# ------------------------------------------------ the parallel loading


def test_several_teams_load_at_the_same_time_but_only_a_few(tree_server, settings) -> None:
    from src.core.ci import jenkins_tree

    assert jenkins_tree._MAX_WORKERS == 4
    result = jenkins_tree.read_master(_master_url(tree_server), settings)
    # Every team was loaded (the done-when test checks the numbers).
    assert len(result["teams"]) == 4


# -------------------------------------- the tool and the command (D4)


def test_the_command_shows_the_teams_with_the_flag(
    tree_server, settings, monkeypatch, capsys
) -> None:
    from src.cli.ci_cmd import run_ci

    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", settings.address)
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "not-a-real-token")
    args = _args(ci_action="report", path=_master_url(tree_server), teams=True)
    assert run_ci(args) == 0
    out = capsys.readouterr().out
    assert "team-alpha" in out
    assert "team-delta" in out


def test_the_tool_reads_the_master_with_teams(tree_server, settings, monkeypatch) -> None:
    from src.tools.ci_tools import test_report

    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", settings.address)
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "not-a-real-token")
    result = test_report(_master_url(tree_server), teams=True)
    assert result["status"] == "ok", result
    assert result["teams_from"] == "downstream jobs"
    assert len(result["teams"]) == 4

    # A local report is not a master address: the answer says so.
    local = test_report(str(FIXTURES / "junit.xml"), teams=True)
    assert local["status"] == "error"
    assert "address" in local["error"].lower()


# ------------------------------- D9b item 1: the filters on a master build


def _master_env(monkeypatch, settings) -> None:
    monkeypatch.setenv("CODINGAGENT_JENKINS_ADDRESS", settings.address)
    monkeypatch.setenv("CODINGAGENT_JENKINS_USER", "anna")
    monkeypatch.setenv("CODINGAGENT_JENKINS_TOKEN", "not-a-real-token")


def test_a_master_test_is_found_in_the_teams_that_hold_it(
    tree_server, settings, monkeypatch, tmp_path
) -> None:
    """For a master build, ``test`` looks at the cases of all teams, and
    the answer for one test names the team and the build (D9b item 1).

    team-alpha's report and team-beta's report both hold a login test
    ("login works" and "Checkout > login works"); the query "login"
    finds both, each naming its own team and build.  An exact name that
    matches one team's case only wins, as for a folder (the exact-match
    rule of ``_find_tests`` is unchanged).
    """
    from src.tools import tools_config
    from src.tools.ci_tools import test_report

    _master_env(monkeypatch, settings)
    monkeypatch.setattr(tools_config, "_DEFAULT_WORKDIR", tmp_path)
    url = _master_url(tree_server)

    result = test_report(url, teams=True, test="login")
    assert result["status"] == "ok", result
    teams = {case["team"] for case in result["cases"]}
    assert "team-alpha" in teams
    assert "team-beta" in teams
    # Each team's build is named, and the two builds differ.
    builds = {case["build"] for case in result["cases"]}
    assert len(builds) == 2
    for case in result["cases"]:
        # The project is not on this computer: the rerun says so.
        assert case["rerun"]["command"] == []


def test_a_master_group_looks_at_the_cases_of_all_teams(
    tree_server, settings, monkeypatch
) -> None:
    """``group=<number>`` on a master looks at the cases of all teams."""
    from src.tools.ci_tools import test_report

    _master_env(monkeypatch, settings)
    url = _master_url(tree_server)

    result = test_report(url, teams=True, group=1)
    assert result["status"] == "ok", result
    assert result["group"] == 1
    assert result["cases"]


def test_a_master_team_filter_narrows_to_that_team(
    tree_server, settings, monkeypatch
) -> None:
    """``team=<name>`` on a master narrows to that team's cases."""
    from src.tools.ci_tools import test_report

    _master_env(monkeypatch, settings)
    url = _master_url(tree_server)

    result = test_report(url, teams=True, test="login works", team="team-beta")
    assert result["status"] == "ok", result
    assert {case["team"] for case in result["cases"]} == {"team-beta"}


def _args(**kwargs: Any):
    import argparse

    defaults = {"ci_action": None, "path": None, "json": False, "teams": False}
    defaults.update(kwargs)
    return argparse.Namespace(**defaults)
