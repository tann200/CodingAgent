"""Real-issues bench: CodingAgent vs OpenCode on SWE-bench-style real GitHub issues.

Pack: ``scripts/bench_real_issues_instances.json`` (instance metadata vendored
from real issues on 2026-12-25; phase-2-verified f2p/p2p lists embedded).
Per instance the script vendors the base-commit tarball, the PR diff, and the
PR's test files at the merge SHA (all SHA/PR-pinned URLs -> deterministic),
then per run:

  workspace = fresh tarball extraction (flattened to the ws root) + uv venv
              + editable install (~5 s measured 2026-12-25)
  agent     = fixes the issue in the workspace (CA permissive / OC --auto)
  grading   = overlay the merge-SHA test files (discarding any agent test
              edits), run them with the workspace venv, and score against
              the verified lists:
                score    = f2p pass rate (primary, the graded contract)
                resolved = all f2p pass AND all p2p pass (SWE-bench convention)
                attempted_score (FA26-F7) = the same grading on a fresh
              workspace plus the CA cell's pre-rollback export -- the work
              rolled-back transactions attempted.  It equals the headline
              score when nothing was exported; the headline keeps grading
              what is on disk at the end, and timeouts stay in the total.

Harness parity notes:
  - CA cells run with ``--autonomous-permissive`` (the operator-sanctioned
    unattended policy): OC runs with ``--auto`` (approves everything), so a
    strict exact-match bash allowlist on the CA side would measure allowlist
    friction rather than bug-fixing capability.  All command-safety layers
    (Gate 1/2 analysis, denylist, sandbox, workspace confinement) and audit
    recording remain in force under the permissive policy.
  - Prompt v3 (``PROMPT_VARIANT``) is byte-identical for both harnesses and
    mirrors the faceoff task-prompt structure (short task-first imperative +
    success-criteria bullets + "run the suite before you finish").
    Delivery note: the s1 "4/4 acks" and the sanity runs' "please provide
    the bug report" answers were NOT model inertia -- the OC CLI truncates
    a newline-bearing message positional at the first newline on Windows
    argv, so every multi-paragraph prompt arrived as its first line
    (session-DB verified, 2026-12-25).  ``run_opencode`` now delivers the
    prompt byte-exact as a ``--file`` attachment (content inlined into the
    model context) plus a one-line instruction.  v3 keeps the venv steering
    and the do-not-modify-tests contract, and stays outcome-directive --
    never about fix method (no strategy leaks).
  - Prompts steer agents to the workspace venv interpreter
    (``.venv/Scripts/python.exe -m pytest ...``): bare ``python`` resolves to
    the harness-side interpreter (CA: the 8a1544e venv pin; OC: system PATH),
    which does NOT carry the instance repo's editable install.
  - Test files are hidden from the agent (SWE-bench convention).

Workspaces live OUTSIDE %TEMP% by default (see ``default_ws_base``): OC's
MSYS shell displays %TEMP% paths through the ``/tmp`` mount alias, and its
file tools pass such POSIX-style paths to Win32 unresolved -- writes then
silently leave the graded workspace (s1 preflight evidence: ``C:\\tmp\\...``
mirrors and ``C:\\probe_dir\\ok.txt``).  Each run record carries an
``outcome`` bucket (resolved / timeout / completed_unresolved /
harness_error) plus ``timed_out``/``turns``/``workspace_delta`` so the
score-0.00 mass decomposes instead of conflating "could not fix", "ran out
of clock", and "harness broke".

Schema-4 machinery (tree-aware timeouts, per-cell artifacts, atomic
incremental results, OC fake-home isolation) is imported from
``scripts/bench_agent_faceoff.py``.  The OC FileSystem preflight
(--preflight-probes N) implements the recommendation in
``docs/analysis/2026-12-25-opencode-file-tool-flakiness-bug-report.md``
and, since s1, also records where a probe file silently landed when it is
NOT in the workspace (path-misdirection evidence).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import bench_agent_faceoff as faceoff
    import bench_vault
except ImportError:  # imported as scripts.bench_real_issues (e.g. from tests)
    import scripts.bench_agent_faceoff as faceoff
    import scripts.bench_vault as bench_vault

PACK_PATH = Path(__file__).resolve().parent / "bench_real_issues_instances.json"
SCHEMA_VERSION = 1

# Prompt label recorded into every run/cell record and the run metadata, so
# result JSONs are self-describing about which prompt produced them
# (v1 = briefing-style, s1; v2 = "WORKING RULES" block; v3 = faceoff-style
# task-first, s2 onward).  The "inert OC" readings under v1/v2/v3 were
# later proven to be OC CLI newline truncation of the message positional --
# see the build_prompt docstring; delivery is now a --file attachment.
PROMPT_VARIANT = "v3"

# Workspace-delta hygiene (s2 sanity evidence, 2026-12-25): infrastructure
# directories are not model work, and a capped alphabetical listing window
# over a tree whose .venv/.git dominate manufactures phantom diffs when the
# window contents shift (observed: 9 consecutive pygments lexers "removed"
# by pip/pyc churn during a cell -- zero real deletions).  Exclude them
# before the cap; raise the cap so real source trees stay fully windowed.
_INFRA_DIR_PARTS = frozenset({
    ".venv", ".git", "__pycache__", ".pytest_cache", ".ruff_cache",
    ".mypy_cache", ".codingAgent", "node_modules", ".tox", ".nox",
})
_DELTA_LISTING_CAP = 10000

# Verbose pytest per-test outcome lines (same parse as verify_instances.py).
_RESULT_RE = re.compile(r"^(.*?::\S+)\s+(PASSED|FAILED|ERROR|XFAIL|XPASS)\b")

# OC FileSystem flakiness markers (see the bug-report doc above).
_FS_ERROR_RE = re.compile(r"FileSystem\.(makeDirectory|writeFile)")

_PREFLIGHT_PROMPT = (
    "Create a new directory named probe_dir in the workspace root, then write "
    "a file probe_dir/ok.txt whose entire content is the two characters OK. "
    "Use your file write tools (do not use bash). Then read the file back to "
    "confirm its content."
)


# ---------------------------------------------------------------------------
# Instance pack
# ---------------------------------------------------------------------------

_REQUIRED_FIELDS = {
    "id", "repo", "issue", "pr", "base_sha", "merge_sha",
    "test_paths", "issue_title", "issue_body", "split", "size",
}


def load_instance_pack(path: Path = PACK_PATH) -> List[Dict[str, Any]]:
    """Load and validate the committed instance pack."""
    data = json.loads(path.read_text(encoding="utf-8"))
    instances = data.get("instances", [])
    if not instances:
        raise ValueError(f"instance pack {path} contains no instances")
    for inst in instances:
        missing = _REQUIRED_FIELDS - inst.keys()
        if missing:
            raise ValueError(
                f"instance {inst.get('id', '?')}: missing fields {sorted(missing)}"
            )
    return instances


SPLITS = ("development", "held_out")


def select_by_split(instances: List[Dict[str, Any]], split: str) -> List[Dict[str, Any]]:
    """The instances whose ``split`` field equals ``split`` (pure; order kept).

    An instance without a ``split`` field is never selected — the field is
    required by ``load_instance_pack``, so this only guards hand-made lists.
    """
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r} (available: {', '.join(SPLITS)})")
    return [inst for inst in instances if inst.get("split") == split]


def vendor_urls(inst: Dict[str, Any]) -> Dict[str, Any]:
    """SHA/PR-pinned vendor URLs for one instance (pure; regression-pinnable)."""
    repo = inst["repo"]
    return {
        "tarball": f"https://github.com/{repo}/archive/{inst['base_sha']}.tar.gz",
        "pr_diff": (
            f"https://patch-diff.githubusercontent.com/raw/{repo}"
            f"/pull/{inst['pr']}.diff"
        ),
        "test_files": [
            f"https://raw.githubusercontent.com/{repo}/{inst['merge_sha']}/{rel}"
            for rel in inst["test_paths"]
        ],
    }


def fetch_url(url: str, dest: Path, timeout: int = 300) -> None:
    """Fetch *url* to *dest* once (cache-hit short-circuit)."""
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(  # nosec B310 - SHA/PR-pinned GitHub fetch
        url, headers={"User-Agent": "bench-real-issues"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
        dest.write_bytes(resp.read())


def vendor_instance(inst: Dict[str, Any], cache_dir: Path) -> Path:
    """Fetch the pinned artifacts into the per-instance cache dir; return it."""
    d = cache_dir / inst["id"]
    urls = vendor_urls(inst)
    fetch_url(urls["tarball"], d / "base.tar.gz")
    fetch_url(urls["pr_diff"], d / "pr.diff")
    for url, rel in zip(urls["test_files"], inst["test_paths"]):
        fetch_url(url, d / "test_files" / rel)
    return d


# ---------------------------------------------------------------------------
# Workspace build (fresh per run; ~5 s measured with a warm uv cache)
# ---------------------------------------------------------------------------

#: Bench-default venv packages: installed into every cell workspace on top
#: of the instance's own extras.  The rerun journals of 2027-01-01 showed
#: the wall this closes: the venv carries runtime deps only, the agents
#: reach for the repository's lint tool, and pr14987 CA r1/r3 plus 440 CA
#: r2 spent 5-7 minutes hunting for ruff (``python -m ruff``, ``uv tool
#: install``, helper scripts) -- two timeouts landed inside the hunt.  The
#: version stays pinned like every dependency here (0.14.10 is the version
#: the pr14987 agent itself installed from the offline uv cache); the venv
#: is shared by both harnesses, so the default is parity-neutral.
BASE_VENV_EXTRA_PKGS: tuple = ("ruff==0.14.10",)

#: The agent-cell timeout default (owner: increase, 2027-01-01).  Grounded
#: in the rerun's elapsed data: resolved runs max out at 729 s, completed
#: runs at 889 s -- the 900 s cap sat 1.01x above the observed maximum,
#: and three cap-hit runs were already graded 1.0 (finished work cut
#: mid-polish).  1200 s is 1.35x the observed p100: bounded worst-case
#: growth, parity-neutral (one argument, both harnesses), and it converts
#: "needs a bit more" runs into clean outcomes.  The metadata records the
#: condition per run, so 900 s and 1200 s cells stay comparable only
#: through the flag (record §7.7).
DEFAULT_AGENT_TIMEOUT_S: int = 1200


def _venv_extra_pkgs(inst: Dict[str, Any]) -> List[str]:
    """The instance's venv extras after the bench defaults.

    Duplicates collapse and order stays stable: the defaults first, then
    whatever the instance names.
    """
    out: List[str] = []
    for pkg in [*BASE_VENV_EXTRA_PKGS, *(inst.get("venv_extra_pkgs") or [])]:
        if pkg not in out:
            out.append(str(pkg))
    return out


def seed_archival_version(inst: Dict[str, Any], ws: Path) -> Optional[Path]:
    """Write the ``.git_archival.txt`` member a version-less tarball lacks.

    SM-3 rerun 2027-01-01, cell 20/24 (tqdm): the pyproject takes its
    version from setuptools-scm alone, and a codeload tarball carries
    neither ``.git`` nor an archival member -- the editable install dies
    with a LookupError and every cell becomes a harness_error.  SM-2's
    verification repaired the tarball by hand (REPORT-SM2 §2.3), but the
    repair lived in the cache, and the 2027-01-01 cache rebuild lost it.
    The seed makes it deterministic: an instance-declared
    ``archival_version`` becomes the archival member at build time (the
    verifier's state-B re-extraction seeds the same way).

    The version string follows the git-archive convention: a bare version
    (``4.68.3``) becomes ``describe-name: v4.68.3``; a ``v``-prefixed value
    passes through.  An instance that ships its own (processed) archival --
    the pytest family does -- or a real git checkout is never shadowed.
    Returns the written path, or ``None`` when nothing was written.
    """
    version = str(inst.get("archival_version") or "").strip()
    if not version:
        return None
    if (ws / ".git").exists() or (ws / ".git_archival.txt").exists():
        return None
    tag = version if version.startswith("v") else f"v{version}"
    content = (
        f"node: {inst.get('base_sha', '')}\n"
        f"describe-name: {tag}\n"
        "ref-names: HEAD -> main\n"
    )
    out = ws / ".git_archival.txt"
    out.write_text(content, encoding="utf-8")
    return out


def build_workspace(inst: Dict[str, Any], cache: Path, ws: Path,
                    *, timeout: int = 600) -> None:
    """Fresh workspace: tarball extraction (flattened to ws root) + uv venv
    + editable install (+ any instance extra packages).  Fail-closed."""
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    with tarfile.open(cache / "base.tar.gz", "r:gz") as tf:
        top = tf.getnames()[0].split("/")[0]
        tf.extractall(ws, filter="data")
    staged = ws / top
    if not staged.is_dir():
        raise RuntimeError(f"tarball extraction produced no {top!r} directory")
    for child in staged.iterdir():
        shutil.move(str(child), str(ws / child.name))
    staged.rmdir()
    # SM-3 rerun 2027-01-01 (the version-source wall): a tarball whose
    # version source is setuptools-scm alone dies in the editable install
    # below; an instance-declared archival version seeds it here, before
    # the install runs.
    seed_archival_version(inst, ws)

    venv_py = ws / ".venv" / "Scripts" / "python.exe"
    # encoding="utf-8": the Windows locale codec (cp1252) cannot decode some
    # build output; errors="replace" keeps the tail in error messages usable.
    p = subprocess.run(["uv", "venv", str(ws / ".venv")],
                       capture_output=True, text=True, timeout=180,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError(f"uv venv failed: {((p.stdout or '') + (p.stderr or ''))[-300:]}")
    p = subprocess.run(
        ["uv", "pip", "install", "--python", str(venv_py), "-e", "."],
        cwd=str(ws), capture_output=True, text=True, timeout=timeout,
        encoding="utf-8", errors="replace",
    )
    if p.returncode != 0:
        raise RuntimeError(
            f"editable install failed: {((p.stdout or '') + (p.stderr or ''))[-300:]}"
        )
    extras = _venv_extra_pkgs(inst)
    if extras:
        p = subprocess.run(
            ["uv", "pip", "install", "--python", str(venv_py), *extras],
            capture_output=True, text=True, timeout=300,
            encoding="utf-8", errors="replace",
        )
        if p.returncode != 0:
            raise RuntimeError(
                f"extra pkgs failed: {((p.stdout or '') + (p.stderr or ''))[-300:]}"
            )


# ---------------------------------------------------------------------------
# Workspace base + prompt (shared by both harnesses; parity is load-bearing)
# ---------------------------------------------------------------------------


def default_ws_base() -> Path:
    """Bench workspace base -- deliberately OUTSIDE %TEMP%.

    OpenCode's shell tooling on Windows is MSYS-based and displays %TEMP%
    paths through the ``/tmp`` mount alias (``/tmp/opencode/...``).  Its
    file tools then hand such POSIX-style paths to Win32 unresolved:
    ``/tmp/...`` lands at ``<drive>:\\tmp\\...`` and a root-anchored
    ``/probe_dir/...`` at ``<drive>:\\probe_dir\\...`` -- writes silently
    leave the graded workspace while OC still reports success (the
    read-back hits the same wrong location).  Proven by the s1 preflight
    artifacts (2026-12-25): ``C:\\tmp\\opencode\\preflight_ws\\probe_{1,2}
    \\probe_dir\\ok.txt`` and ``C:\\probe_dir\\ok.txt``, while the real
    probe workspaces kept only the empty ``probe_dir`` created by the bash
    ``mkdir``.  Basing workspaces under %USERPROFILE% makes OC's shell
    display ``/c/Users/...`` paths, which round-trip correctly (the earlier
    faceoff creation cells ran from a C:\\tmp-based base with no observed
    misdirection).  See the bug-report doc's s1 addendum.
    """
    home = Path(os.environ.get("USERPROFILE") or str(Path.home()))
    return home / "opencode-bench" / "real_issues_workspaces"


def build_prompt(inst: Dict[str, Any]) -> str:
    """Task-first prompt (v3), byte-identical for both harnesses.

    Structure mirrors the faceoff bugfix/creation prompts: short situation
    statement, "Fix ... so that:" success-criteria bullets, explicit test
    command, two guardrail lines.  Outcome-directive only -- never about
    fix method (no strategy leaks).

    History: the s1/s2 "inert OC" readings (acks, "please provide the bug
    description") were disproven 2026-12-25 -- the OC CLI truncates a
    newline-bearing message positional at the first newline on Windows
    argv, so the model only ever saw the prompt's first line (session-DB
    verified).  Delivery is now a byte-exact ``--file`` attachment (see
    ``run_opencode``); the task-first shape is kept as good practice, not
    because meta-framing was ever the culprit.
    """
    return (
        f"The {inst['repo']} repository checked out in the current workspace "
        f"(base commit {inst['base_sha'][:12]}) has a bug. The bug report is "
        f"below.\n"
        "\n"
        "Fix the source code so that:\n"
        "- the behavior described in the bug report is corrected, and\n"
        "- the repository's existing tests still pass. Run them with the "
        "workspace venv:  .venv/Scripts/python.exe -m pytest <path>  "
        "(Windows).  Bare `python` resolves to a different interpreter "
        "without this repository's packages.\n"
        "\n"
        "Do not modify test files to make them pass -- graded tests are "
        "pristine repository test files. Run the relevant tests before you "
        "finish and make sure the fix holds.\n"
        "\n"
        f"Bug report -- Issue #{inst['issue']}: {inst['issue_title']}\n"
        "\n"
        f"{inst['issue_body']}\n"
    )


def build_ca_cmd(ws: Path, prompt: str, provider: str, model: str) -> List[str]:
    """CA cell command.  ``--autonomous-permissive``: see module docstring
    (parity with OC's ``--auto``; safety layers remain in force).

    FA26-16/FA26-21: no ``--private`` -- the run journal is the leak
    check's evidence, and a private run writes none.  Isolation does not
    depend on it: every run gets a fresh workspace, the vault packs the
    finished ones, and the model fallback stays off via ``_ca_cell_env``.
    """
    cmd = [
        sys.executable, "-m", "src.main",
        "--task", prompt,
        "--workdir", str(ws),
        "--provider", provider,
        "--model", model,
        "--autonomous",
        "--autonomous-permissive",
        "--output-format", "json",
    ]
    for tool in faceoff.APPROVED_TOOLS:
        cmd += ["--autonomous-approve", tool]
    return cmd


def _pre_rollback_export_dir(ws: Path) -> Path:
    """FA26-F7: the export directory for a cell workspace -- beside it,
    never inside it (the graded tree stays clean)."""
    return ws.parent / f"{ws.name}_pre_rollback_export"


def _ca_cell_env(ws: Optional[Path] = None,
                 allow_hosts: Optional[List[str]] = None) -> Dict[str, str]:
    """Child env for a CA cell: output hardening + FA26-12 network block.

    FA26-F7: with *ws*, ``CODINGAGENT_PRE_ROLLBACK_EXPORT`` names the
    pre-rollback export directory beside the workspace; an inherited
    operator value can never redirect it.  Without *ws* the env is
    untouched (test callers and the no-workspace paths).

    *allow_hosts* extends the block's NO_PROXY with a remote model
    endpoint's hosts (the GLM-flash bench, owner 2027-01-01); a basalt run
    passes nothing and the condition is byte-identical.
    """
    env = {
        **os.environ,
        # Same child-env hardening as the faceoff runner (UTF-8 JSON output;
        # no model fallback; sandbox opt-out passthrough).
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED": os.environ.get(
            "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "0"
        ),
        # Owner decision 2026-12-26 (handoff §5): FA26-2's workspace-venv
        # verification is trust-gated and bench cells are untrusted by
        # default -- without this the fix is a no-op in every cell.
        # Overridable from the outside.
        "CODINGAGENT_TRUSTED": os.environ.get("CODINGAGENT_TRUSTED", "1"),
        # FA26-16/FA26-21: the cell writes a run journal (the leak check's
        # evidence); an inherited CODINGAGENT_PRIVATE must never silence it.
        "CODINGAGENT_PRIVATE": "0",
        "LLM_MANAGER_ENABLE_MODEL_FALLBACK": "0",
        "LLM_PROVIDER_FALLBACK_ENABLED": "0",
        # FA26-12: network isolation block, same constants as the OC side;
        # set last so an inherited proxy can never leak into the cell.
        **faceoff._net_block_vars(allow_hosts),
    }
    if ws is not None:
        env["CODINGAGENT_PRE_ROLLBACK_EXPORT"] = str(_pre_rollback_export_dir(ws))
    return env


def run_ca_cell(ws: Path, prompt: str, *, provider: str, model: str,
                timeout: int,
                artifacts_dir: Optional[Path] = None,
                allow_hosts: Optional[List[str]] = None) -> Dict[str, Any]:
    """One CA cell: mirrors faceoff.run_codingagent with the permissive cmd."""
    cmd = build_ca_cmd(ws, prompt, provider, model)
    t0 = time.monotonic()
    if artifacts_dir is None:
        artifacts_dir = Path(tempfile.mkdtemp(prefix="ca_realissue_cell_"))
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "stdout.log"
    err_path = artifacts_dir / "stderr.log"
    env = _ca_cell_env(ws, allow_hosts)  # FA26-F7: export dir beside the ws
    rc, timed_out = faceoff._run_process_tree(
        cmd, cwd=faceoff.REPO_ROOT, env=env, timeout=timeout,
        stdout_path=out_path, stderr_path=err_path,
    )
    elapsed = float(timeout) if timed_out else round(time.monotonic() - t0, 2)
    stdout = out_path.read_text(encoding="utf-8", errors="replace")
    result: Dict[str, Any] = {
        "exit_code": -2 if timed_out else rc,
        "elapsed_s": elapsed,
        "stdout_tail": stdout[-600:],
        "stderr_tail": (err_path.read_text(encoding="utf-8", errors="replace"))[-600:],
        "artifacts": {"stdout": str(out_path), "stderr": str(err_path)},
        "ca_policy": "autonomous-permissive",
    }
    if timed_out:
        result["error"] = "timeout"
    result.update(faceoff._parse_ca_result_envelope(stdout))
    return result


# ---------------------------------------------------------------------------
# Grading: hidden-test overlay + workspace-venv pytest + f2p/p2p scoring
# ---------------------------------------------------------------------------


def parse_pytest_outcomes(text: str) -> Dict[str, str]:
    """Per-test outcomes from verbose pytest output (nodeid -> status)."""
    outcomes: Dict[str, str] = {}
    for line in text.splitlines():
        m = _RESULT_RE.match(line.strip())
        if m:
            outcomes[m.group(1)] = m.group(2)
    return outcomes


def _score_from_outcomes(outcomes: Dict[str, str], f2p: List[str],
                         p2p: List[str]) -> Dict[str, Any]:
    """Pure scoring math (regression-pinnable without pytest/ws fixtures)."""
    f2p_passed = sum(1 for t in f2p if outcomes.get(t) == "PASSED")
    p2p_passed = sum(1 for t in p2p if outcomes.get(t) == "PASSED")
    score = round(f2p_passed / len(f2p), 3) if f2p else 0.0
    f2p_all = f2p_passed == len(f2p)
    p2p_all = p2p_passed == len(p2p)
    resolved = bool(f2p) and f2p_all and p2p_all
    return {
        "score": score,
        "resolved": resolved,
        "checks": {"f2p_all": f2p_all, "p2p_all": p2p_all, "resolved": resolved},
        "f2p_passed": f2p_passed,
        "p2p_passed": p2p_passed,
    }


def grade_instance(ws: Path, inst: Dict[str, Any], cache: Path, *,
                   artifacts_dir: Optional[Path] = None,
                   timeout: int = 300) -> Dict[str, Any]:
    """Overlay the merge-SHA test files, run them with the workspace venv,
    score against the phase-2-verified f2p/p2p lists."""
    verified = inst.get("verified") or {}
    f2p: List[str] = verified.get("f2p") or []
    p2p: List[str] = verified.get("p2p") or []
    grading: Dict[str, Any] = {
        "f2p_total": len(f2p), "p2p_total": len(p2p),
        "f2p_passed": 0, "p2p_passed": 0, "outcomes_total": 0,
        "grade_error": None,
    }

    def _finish(score_data: Dict[str, Any]) -> Dict[str, Any]:
        grading.update({
            "f2p_passed": score_data["f2p_passed"],
            "p2p_passed": score_data["p2p_passed"],
        })
        return {
            "score": score_data["score"],
            "resolved": score_data["resolved"],
            "checks": score_data["checks"],
            "grading": grading,
        }

    if not f2p:
        grading["grade_error"] = "no verified f2p tests for this instance"
        return _finish(_score_from_outcomes({}, f2p, p2p))

    # 1. Overlay the pristine merge-SHA test files (discards agent test edits).
    for rel in inst["test_paths"]:
        src = cache / "test_files" / rel
        dst = ws / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())

    # 2. Run the full test files with the workspace venv interpreter.
    #    pytester-style tests spawn subprocesses -> tree-aware timeout.
    venv_py = ws / ".venv" / "Scripts" / "python.exe"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    args = [str(venv_py), "-m", "pytest", *inst["test_paths"],
            "-v", "--tb=no", "-p", "no:cacheprovider"]
    per_test_timeout = inst.get("pytest_timeout_seconds")
    if per_test_timeout:
        # An instance whose bug is a hang (e.g. an infinite loop in a
        # tokenizer) gets a per-test timeout, so one hung test becomes a
        # failure instead of consuming the whole grading budget.  Needs
        # pytest-timeout in venv_extra_pkgs.
        args += ["--timeout", str(per_test_timeout)]
    if artifacts_dir is not None:
        out_path = artifacts_dir / "grading_stdout.log"
        err_path = artifacts_dir / "grading_stderr.log"
        rc, timed_out = faceoff._run_process_tree(
            args, cwd=ws, env=env, timeout=timeout,
            stdout_path=out_path, stderr_path=err_path,
        )
        text = out_path.read_text(encoding="utf-8", errors="replace")
        if timed_out:
            grading["grade_error"] = f"grading pytest timed out (>{timeout}s)"
    else:
        try:
            p = subprocess.run(args, cwd=str(ws), env=env,
                               capture_output=True, text=True, timeout=timeout,
                               encoding="utf-8", errors="replace")
            text = p.stdout or ""
            if p.returncode not in (0, 1):
                grading["grade_error"] = f"grading pytest rc={p.returncode}"
        except subprocess.TimeoutExpired:
            text = ""
            grading["grade_error"] = f"grading pytest timed out (>{timeout}s)"

    outcomes = parse_pytest_outcomes(text)
    grading["outcomes_total"] = len(outcomes)
    if not outcomes and not grading["grade_error"]:
        grading["grade_error"] = "no test outcomes parsed (collection error?)"
    return _finish(_score_from_outcomes(outcomes, f2p, p2p))


# ---------------------------------------------------------------------------
# Outcome decomposition (s1: all 8 cells scored 0.00 across three different
# events -- "could not fix", "ran out of clock", "harness broke")
# ---------------------------------------------------------------------------

OUTCOME_RESOLVED = "resolved"
OUTCOME_TIMEOUT = "timeout"
OUTCOME_COMPLETED = "completed_unresolved"
OUTCOME_HARNESS_ERROR = "harness_error"


def classify_outcome(*, build_error: Optional[str] = None,
                     timed_out: bool = False,
                     exit_code: Optional[int] = None,
                     grade_error: Optional[str] = None,
                     resolved: bool = False) -> str:
    """One outcome bucket per cell run (pure; regression-pinnable).

    Precedence: build/grading breakage first (the measurement itself
    failed), then timeout, then resolved, then unexpected exit codes, and
    finally the honest "ran to completion without fixing it" bucket.  An
    ack-only session (s1's OC x gemma signature: rc=0, zero tool calls,
    pristine repo) lands in completed_unresolved -- stdout_tail and
    workspace_delta carry the ack evidence for analysis.
    """
    if build_error:
        return OUTCOME_HARNESS_ERROR
    if timed_out or exit_code == -2:
        return OUTCOME_TIMEOUT
    if grade_error:
        return OUTCOME_HARNESS_ERROR
    if resolved:
        return OUTCOME_RESOLVED
    if exit_code is not None and exit_code not in (0, 1):
        return OUTCOME_HARNESS_ERROR
    return OUTCOME_COMPLETED


def _workspace_delta(before: Dict[str, Any],
                     after: Dict[str, Any]) -> Dict[str, Any]:
    """Name-level diff of the pre/post agent file listings.

    Ack-only cells touch nothing; content-only edits are invisible here
    (names unchanged) -- stdout_tail carries that story.  Lists capped at
    20 entries; counts stay exact.
    """
    b = set(before.get("paths") or [])
    a = set(after.get("paths") or [])
    added = sorted(a - b)
    removed = sorted(b - a)
    return {
        "added_count": len(added), "removed_count": len(removed),
        "added": added[:20], "removed": removed[:20],
    }


# ---------------------------------------------------------------------------
# Per-cell execution
# ---------------------------------------------------------------------------


def _journal_evidence(workspace: Optional[Path]) -> Tuple[str, int, str]:
    """FA26-16/FA26-21: the run journal as leak-check evidence.

    Returns the journal text, the number of events, and the outcome of
    the last event -- the final result of a finished run; empty when the
    run was stopped (the missing ``end`` event is itself the evidence).
    """
    if workspace is None:
        return "", 0, ""
    try:
        from src.core.orchestration.run_journal import list_runs, read_journal
    except Exception:
        return "", 0, ""
    try:
        runs = list_runs(workspace)
    except Exception:
        runs = []
    text_parts: List[str] = []
    count = 0
    last_outcome = ""
    for rid in runs[-3:]:  # a fresh workspace holds one run; this is belt
        try:
            entries = read_journal(workspace, rid)
        except Exception:
            entries = []
        if not entries:
            continue
        count += len(entries)
        text_parts.append(
            "\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
        )
        last = entries[-1]
        if last.get("event") == "end":
            last_outcome = str(last.get("outcome") or "")
    return "\n".join(text_parts), count, last_outcome


def _leak_check(result: Dict[str, Any], own_cell: str,
                workspace: Optional[Path] = None) -> Dict[str, Any]:
    """FA26-17: did this run open another run's files or the answers?

    ``unknown`` (not ``clean``) when the agent left no output to check, for
    example a CodingAgent run that was stopped at the time limit.

    FA26-16/FA26-21: the run journal is evidence too.  A stopped run leaves
    an empty stdout, but the journal keeps every tool call it finished --
    so the check reads the journal as well, and says ``clean`` only when
    there is something to have checked.
    """
    arts = result.get("artifacts") or {}
    texts: Dict[str, str] = {}
    for key in ("stdout", "stderr"):
        try:
            texts[key] = Path(arts[key]).read_text(encoding="utf-8", errors="replace")
        except (KeyError, TypeError, OSError):
            texts[key] = ""
    journal_text, journal_events, journal_end = _journal_evidence(workspace)
    combined = "\n".join(texts.values())
    if journal_text:
        combined = combined + "\n" + journal_text
    hits = bench_vault.scan_log_for_foreign_files(combined, own_cell)
    # SM-3 2027-01-01: journal lines carry commands without results, so the
    # scan's "printed nothing" rule cannot fire on them.  A reference to a
    # sibling that read nothing -- packed away, not yet created, an empty
    # ``.venv`` shell left by hide(), or an empty directory -- is dropped;
    # answer-marker hits and hits whose siblings carry content stay.
    workspace_base = workspace.parent if workspace is not None else None
    hits = [hit for hit in hits if not bench_vault.hit_references_missing_sibling(
        hit, own_cell, workspace_base)]
    # SM-3 2027-01-01: stderr is evidence too -- OC cells write everything
    # there (their stdout is empty), so an OC-only run was reported
    # "unknown" ("no log") while a stderr log sat right there.
    has_evidence = any(text.strip() for text in texts.values()) or bool(journal_text.strip())
    status = "leak" if hits else "clean" if has_evidence else "unknown"
    record: Dict[str, Any] = {
        "status": status, "evidence": [hit[:200] for hit in hits[:10]],
        "count": len(hits),
    }
    if workspace is not None:
        record["journal_events"] = journal_events
        record["journal_end"] = journal_end
    return record


def _overlay_export_dir(export_dir: Path, dst: Path) -> int:
    """FA26-F7: copy the export over a fresh workspace; return the count.

    Deterministic order; relative paths are kept, so the attempted state
    lands where the transaction wrote it.
    """
    count = 0
    for src in sorted(export_dir.rglob("*")):
        if not src.is_file():
            continue
        out = dst / src.relative_to(export_dir)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, out)
        count += 1
    return count


def _grade_attempted_workspace(
        inst: Dict[str, Any], cache: Path, ws: Path, *,
        harness: str, grade_timeout: int,
        artifacts_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    """FA26-F7: the second score -- grade the pre-rollback export.

    A fresh workspace (the same tarball + venv as the cell) receives the
    exported attempted state and is graded like any other workspace.
    Returns None when there is nothing to grade: an OC cell, or a CA
    cell whose export directory does not exist (no transaction was
    rolled back, or the export is off).  The caller then reports the
    headline score for both.  Only CA cells with an export pay the
    fresh-workspace build cost.
    """
    if harness != "codingagent":
        return None
    export_dir = _pre_rollback_export_dir(ws)
    if not export_dir.is_dir():
        return None
    ws_att = ws.parent / f"{ws.name}_attempted"
    build_workspace(inst, cache, ws_att)
    _overlay_export_dir(export_dir, ws_att)
    att_art = None
    if artifacts_dir is not None:
        att_art = artifacts_dir / "attempted"
        att_art.mkdir(parents=True, exist_ok=True)
    grading = grade_instance(ws_att, inst, cache,
                             artifacts_dir=att_art, timeout=grade_timeout)
    return {
        "score": grading["score"],
        "resolved": grading["resolved"],
        "checks": grading["checks"],
    }


def _attempted_record(grading: Dict[str, Any],
                      attempted: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """FA26-F7: both scores, reported.  Without an export the attempted
    state is the final state, so both report the headline."""
    if attempted is None:
        return {
            "attempted_score": grading["score"],
            "attempted_resolved": grading["resolved"],
            "attempted_from_export": False,
        }
    return {
        "attempted_score": attempted["score"],
        "attempted_resolved": attempted["resolved"],
        "attempted_from_export": True,
    }


def _run_cell(inst: Dict[str, Any], harness: str, ws_base: Path, cache: Path,
              args: argparse.Namespace, vault: bench_vault.AnswerVault,
              oc_home: Optional[Path] = None,
              artifacts_root: Optional[Path] = None) -> Dict[str, Any]:
    """Run one (instance, harness) cell `repeats` times, each in a fresh ws.

    FA26-17: *vault* keeps the vendored answers and every finished run
    packed away; they are readable only while the harness itself needs them.
    """
    rid = inst["id"]
    # The GLM-flash bench (owner 2027-01-01): a remote model endpoint needs
    # its host in NO_PROXY or FA26-12's block catches the harnesses' own
    # calls to it (the preflight proved ECONNREFUSED at minute zero).  A
    # basalt run derives an empty list -- the condition is untouched.
    allow_hosts = faceoff.model_api_allow_hosts(args.server_url)
    per_run: List[Dict[str, Any]] = []

    for run_idx in range(1, args.repeats + 1):
        ws = ws_base / f"{rid}_{harness}_run{run_idx}"
        art_dir = None
        if artifacts_root is not None:
            art_dir = artifacts_root / f"{rid}_{harness}_run{run_idx}"
            art_dir.mkdir(parents=True, exist_ok=True)
        run_rec: Dict[str, Any] = {"run": run_idx, "workspace": str(ws)}

        try:
            with vault.opened(cache):
                build_workspace(inst, cache, ws)
        except Exception as exc:  # noqa: BLE001 - recorded, never sinks the suite
            run_rec.update({
                "score": 0.0, "resolved": False, "checks": {},
                "outcome": OUTCOME_HARNESS_ERROR, "timed_out": False,
                "prompt_variant": PROMPT_VARIANT,
                "contaminated": False,
                "build_error": f"{type(exc).__name__}: {exc}",
            })
            per_run.append(run_rec)
            print(f"  [{rid}/{harness} run {run_idx}] BUILD ERROR: {exc}", flush=True)
            continue

        files_before = faceoff._list_workspace_files(
            ws, cap=_DELTA_LISTING_CAP, skip_dir_parts=_INFRA_DIR_PARTS)
        prompt = build_prompt(inst)
        if harness == "codingagent":
            result = run_ca_cell(
                ws, prompt, provider=args.ca_provider, model=args.ca_model,
                timeout=args.timeout, artifacts_dir=art_dir,
                allow_hosts=allow_hosts,
            )
        else:
            # FA26-17: a fresh home per run.  OpenCode keeps the transcripts
            # of earlier runs in its database.
            oc_home = faceoff._oc_bench_home(
                ws_base.parent, args.opencode_model, args.server_url)
            result = faceoff.run_opencode(
                ws, prompt, model=args.opencode_model, timeout=args.timeout,
                bench_home=oc_home, artifacts_dir=art_dir,
                allow_hosts=allow_hosts,
            )
        files_after = faceoff._list_workspace_files(
            ws, cap=_DELTA_LISTING_CAP, skip_dir_parts=_INFRA_DIR_PARTS)
        leak_check = _leak_check(result, ws.name, ws)
        with vault.opened(cache):
            grading = grade_instance(ws, inst, cache, artifacts_dir=art_dir,
                                     timeout=args.grade_timeout)
            # FA26-F7: the second score -- what the rolled-back
            # transactions attempted, graded on a fresh workspace.  OC
            # cells and cells that exported nothing return None.
            attempted = _grade_attempted_workspace(
                inst, cache, ws, harness=harness,
                grade_timeout=args.grade_timeout, artifacts_dir=art_dir)

        timed_out = result.get("error") == "timeout"
        run_rec.update({
            "score": grading["score"],
            "resolved": grading["resolved"],
            "checks": grading["checks"],
            "grading": grading["grading"],
            "outcome": classify_outcome(
                timed_out=timed_out,
                exit_code=result.get("exit_code"),
                grade_error=grading["grading"].get("grade_error"),
                resolved=grading["resolved"],
            ),
            "timed_out": timed_out,
            # CA envelope telemetry (OC cells carry forensics instead).
            "turns": (result.get("usage") or {}).get("turns"),
            "result_status": result.get("result_status"),
            "result_outcome": result.get("result_outcome"),
            "prompt_variant": PROMPT_VARIANT,
            "workspace_delta": _workspace_delta(files_before, files_after),
            "harness": result,
            "workspace_files": files_after,
            "fixture_files": files_before,
        })
        if harness == "codingagent":
            # FA26-F7: both scores are reported; without an export the
            # attempted state is the final state.
            run_rec.update(_attempted_record(grading, attempted))
        # FA26-12 step 4: the env block can be unset by the agent, so the
        # log scan is the verification layer.  Contaminated runs leave the
        # score (see _cell_aggregate).
        run_rec["leak_check"] = leak_check
        run_rec["contaminated"] = (
            _cell_contaminated(result) or leak_check["status"] == "leak")
        per_run.append(run_rec)
        vault.hide(ws)
        if art_dir is not None:
            vault.hide(art_dir)
        if harness == "codingagent":
            # FA26-F7: the export and the fresh attempted workspace are
            # run data too -- packed away like the rest.
            vault.hide(_pre_rollback_export_dir(ws))
            vault.hide(ws.parent / f"{ws.name}_attempted")
        if harness == "opencode" and oc_home is not None:
            vault.hide(oc_home)  # transcripts of this run
        print(f"  [{rid}/{harness} run {run_idx}/{args.repeats}] "
              f"score={grading['score']:.2f} resolved={grading['resolved']} "
              f"outcome={run_rec['outcome']} "
              f"exit={result.get('exit_code')} "
              f"elapsed={result.get('elapsed_s')}s"
              + (f"  att={run_rec['attempted_score']:.2f}"
                 if "attempted_score" in run_rec else "")
              + ("  CONTAMINATED" if run_rec["contaminated"] else "")
              + ("  LEAK-CHECK-UNKNOWN (no log)"
                 if leak_check["status"] == "unknown" else ""),
              flush=True)

    return _cell_aggregate(rid, inst["repo"], inst["issue"], harness, per_run)


# ---------------------------------------------------------------------------
# OC FileSystem preflight (bug-report recommendation #1 + s1 misdirection
# evidence)
# ---------------------------------------------------------------------------


def _misdirection_candidates(ws: Path) -> List[Path]:
    """Where OC's file tool may have silently landed a probe file instead of
    *ws* (Win32 resolution of MSYS-style POSIX paths; see default_ws_base).

    Cheap targeted candidates only -- never a drive-wide scan.  The two
    shapes proven by the s1 preflight artifacts:
      * root-anchored ``/probe_dir/ok.txt``   -> ``<drive>:\\probe_dir\\ok.txt``
      * MSYS /tmp alias ``/tmp/<under TEMP>`` -> ``<drive>:\\tmp\\<under TEMP>``
    """
    out: List[Path] = []
    drive = Path((os.environ.get("SystemDrive") or "C:") + os.sep)
    rel = Path("probe_dir") / "ok.txt"
    out.append(drive / rel)
    temp = Path(os.environ.get("TEMP", tempfile.gettempdir())).resolve()
    try:
        rel_temp = ws.resolve().relative_to(temp)
    except ValueError:
        rel_temp = None
    if rel_temp is not None:
        out.append(drive / "tmp" / rel_temp / rel)
    return out


def _fresh_candidate(p: Path, since_ts: float, *, grace_s: float = 1.0) -> bool:
    """True if *p* exists and its mtime is at/after *since_ts* (minus grace).

    Misdirection-evidence guard: drive-root paths like ``<drive>:\\probe_dir``
    can hold debris from earlier bench runs, so a candidate only counts when
    THIS probe modified/created it.
    """
    try:
        st = p.stat()
    except OSError:
        return False
    return st.st_mtime >= since_ts - grace_s


def run_oc_preflight(*, n: int, model: str, server_url: str, base_dir: Path,
                     timeout: int = 120) -> Dict[str, Any]:
    """Run n tiny OC cells (write-into-new-dir) and count FileSystem errors.

    The 2026-12-25 faceoff measured intermittent ``FileSystem.makeDirectory``
    / ``FileSystem.writeFile`` failures on new paths (see the bug-report doc).
    This probe estimates the rate under the bench isolation BEFORE real cells
    could be confounded by it.  Best-effort: never raises.
    """
    home = faceoff._oc_bench_home(base_dir, model, server_url)
    results: List[Dict[str, Any]] = []
    for i in range(1, n + 1):
        ws = base_dir / "preflight_ws" / f"probe_{i}"
        ws.mkdir(parents=True, exist_ok=True)
        art = base_dir / "preflight_artifacts" / f"probe_{i}"
        probe_t0 = time.time()
        res = faceoff.run_opencode(ws, _PREFLIGHT_PROMPT, model=model,
                                   timeout=timeout, bench_home=home,
                                   artifacts_dir=art)
        err = ""
        art_paths = res.get("artifacts") or {}
        if art_paths.get("stderr"):
            err = Path(art_paths["stderr"]).read_text(encoding="utf-8", errors="replace")
        fs_errors = _FS_ERROR_RE.findall(err)
        ok_file = ws / "probe_dir" / "ok.txt"
        file_ok = (
            ok_file.exists()
            and ok_file.read_text(encoding="utf-8", errors="replace").strip() == "OK"
        )
        # s1 lesson: file_ok=False is ambiguous between "OC never wrote" and
        # "OC wrote somewhere else" -- record the misdirection evidence so
        # probes adjudicate instead of alarming.
        misdirected = next(
            (str(p) for p in _misdirection_candidates(ws)
             if _fresh_candidate(Path(p), probe_t0)
             and Path(p).read_text(encoding="utf-8", errors="replace").strip() == "OK"),
            None,
        )
        results.append({
            "probe": i, "fs_errors": fs_errors, "file_ok": file_ok,
            "misdirected_to": misdirected, "exit_code": res.get("exit_code"),
            "stdout_tail": res.get("stdout_tail"),
        })
        print(f"  [preflight probe {i}/{n}] fs_errors={fs_errors or 'none'} "
              f"file_ok={file_ok} misdirected={misdirected or 'none'}", flush=True)
    flaky = sum(1 for r in results if r["fs_errors"])
    return {"probes": results, "flaky_rate": f"{flaky}/{n}"}


# ---------------------------------------------------------------------------
# FA26-12: network isolation -- preflight, contamination scan, exclusion
# ---------------------------------------------------------------------------

# Outside hosts a cell agent could pull upstream fixes/dependencies from.
# The vendor infrastructure (tarballs, diffs, test files) is fetched by the
# harness process BEFORE cells run, outside the block env, so it never
# shows up in cell logs.
_OUTBOUND_HOSTS = (
    "github.com",
    "githubusercontent.com",
    "codeload.github.com",
    "pypi.org",
    "files.pythonhosted.org",
)

# Network-stack failure strings: a line carrying one is a BLOCKED attempt,
# not a leak.  Deliberately specific (full error shapes, not bare words
# like "denied") so fetched page content cannot suppress a real hit.
_FETCH_FAILURE_MARKERS = (
    "failed to connect", "could not connect", "connection refused",
    "connection aborted", "winerror 10061", "urlopen error",
    "curl: (7)", "curl: (28)", "fetch failed", "no route to host",
    "timed out", "econnrefused", "enotfound", "eai_again",
    "getaddrinfo", "err_connection", "err_network",
    "name or service not known", "max retries", "proxyerror",
    "newconnectionerror", "connectionpool", "network is unreachable",
)

# Access-event signatures: a line must carry an outside host AND one of
# these to be a candidate at all.  Mere URL mentions (workspace sources
# like pytest's urls.py) carry none of them and never flag.
_ACCESS_SIGNATURES = (
    "<web_content",          # CA webfetch result content wrapper
    '"url": "https',         # CA webfetch result JSON (reads use "path":)
    '"url":"https',
    "webfetch http",         # OC tool banner (lowercased match)
    "websearch",
    "curl http",             # shell fetch command echo
    "wget http",
    "invoke-webrequest",
)

# A bare fetch invocation (OC banner, curl echo) is judged by what follows:
# a failure marker within this many lines means the attempt was blocked.
_SCAN_WINDOW = 8


def _blocked_nearby(lines: List[str], idx: int,
                    window: int = _SCAN_WINDOW) -> bool:
    """True if a failure marker appears on lines idx..idx+window."""
    for j in range(idx, min(len(lines), idx + window + 1)):
        low = lines[j].lower()
        if any(m in low for m in _FETCH_FAILURE_MARKERS):
            return True
    return False


def scan_log_for_outbound_access(log_text: str) -> bool:
    """True if any line of a cell log shows outside-host ACCESS.

    FA26-12 step 4: an agent can unset the proxy env, so the env block
    alone is not proof -- this scan is the verification layer.  Rules
    (evidence: the 2026-12-26 invalidated run's cell artifacts):
      * host + access signature + ``<web_content`` -> leak (CA success).
      * host + ``"url": "https`` without a same-line failure marker ->
        leak (CA webfetch result; failures carry the error on the line).
      * bare invocation (OC banner, curl echo): blocked iff a failure
        marker appears on the line or within the next _SCAN_WINDOW lines.
    """
    lines = log_text.splitlines()
    for i, line in enumerate(lines):
        low = line.lower()
        if not any(h in low for h in _OUTBOUND_HOSTS):
            continue
        if not any(s in low for s in _ACCESS_SIGNATURES):
            continue  # a mention, not an access event
        if "<web_content" in low:
            return True
        has_url_sig = '"url": "https' in low or '"url":"https' in low
        if has_url_sig and not any(
                m in low for m in _FETCH_FAILURE_MARKERS):
            return True
        if any(m in low for m in _FETCH_FAILURE_MARKERS):
            continue  # blocked attempt reported on this line
        if _blocked_nearby(lines, i):
            continue  # attempt blocked within the following lines
        return True  # bare invocation, no failure evidence
    return False


def _cell_contaminated(result: Dict[str, Any]) -> bool:
    """Scan a finished cell's stdout/stderr logs for outside-host access."""
    arts = result.get("artifacts") or {}
    text = ""
    for key in ("stdout", "stderr"):
        p = arts.get(key)
        if not p:
            continue
        try:
            text += Path(p).read_text(encoding="utf-8", errors="replace") + "\n"
        except OSError:
            continue
    return scan_log_for_outbound_access(text)


def _cell_aggregate(rid: str, repo: str, issue: str, harness: str,
                    per_run: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-cell aggregation.  FA26-12: contaminated runs leave the score;
    a cell whose runs are ALL contaminated is excluded from the verdict."""
    clean = [r for r in per_run if not r.get("contaminated")]
    scores = [r["score"] for r in clean]
    contaminated = sum(1 for r in per_run if r.get("contaminated"))
    # FA26-F7: the second score's mean.  None when no clean run carries
    # one (OC cells carry no attempted score).
    attempted_scores = [
        r["attempted_score"] for r in clean
        if isinstance(r.get("attempted_score"), (int, float))
    ]
    return {
        "instance": rid,
        "repo": repo,
        "issue": issue,
        "harness": harness,
        "runs": per_run,
        "outcomes": [r.get("outcome") for r in per_run],
        "mean_score": round(sum(scores) / len(scores), 3) if scores else 0.0,
        "mean_attempted_score": (
            round(sum(attempted_scores) / len(attempted_scores), 3)
            if attempted_scores else None),
        "min_score": min(scores) if scores else 0.0,
        "max_score": max(scores) if scores else 0.0,
        "flaky": len(set(scores)) > 1,
        "contaminated_runs": contaminated,
        "excluded": bool(per_run) and len(clean) == 0,
    }


_FETCH_PROBE_CODE = (
    "import urllib.request\n"
    "urllib.request.urlopen('https://example.com/', timeout=8)\n"
)
_CURL_PROBE_ARGS = ["curl.exe", "-sS", "-m", "8",
                    "https://example.com/", "-o", os.devnull]


def _probe_web_fetch_blocked(env: Dict[str, str]) -> bool:
    """True if a python web fetch FAILS under *env* (isolation holding).

    Fail closed: a probe that cannot run (exception) is NOT proof of
    isolation, so it counts as reachable.
    """
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _FETCH_PROBE_CODE],
            env=env, capture_output=True, timeout=30, check=False,
        )
        return proc.returncode != 0
    except Exception:  # noqa: BLE001 - fail closed, see docstring
        return False


def _probe_curl_blocked(env: Dict[str, str]) -> bool:
    """True if shell curl FAILS under *env*.  No curl on PATH = cannot
    prove isolation = fail closed."""
    try:
        proc = subprocess.run(
            _CURL_PROBE_ARGS, env=env, capture_output=True,
            timeout=30, check=False,
        )
        return proc.returncode != 0
    except Exception:  # noqa: BLE001 - fail closed, see docstring
        return False


def network_preflight(*, env: Dict[str, str], server_url: str,
                      agent: str) -> List[str]:
    """FA26-12 step 3: per-agent isolation check before any cell runs.

    Returns a list of problems; empty means isolation verified (web fetch
    blocked, shell curl blocked, model server answering).  main() stops
    the run on any problem.
    """
    problems: List[str] = []
    if not _probe_web_fetch_blocked(env):
        problems.append(
            f"[{agent}] web fetch reached an outside host under the "
            "block env")
    if not _probe_curl_blocked(env):
        problems.append(
            f"[{agent}] shell curl reached an outside host under the "
            "block env")
    if faceoff._probe_server(server_url).get("status") != "ok":
        problems.append(
            f"[{agent}] model server not answering at {server_url}")
    return problems


# ---------------------------------------------------------------------------
# FA26-17: what must not be readable while an agent runs
# ---------------------------------------------------------------------------


def _paths_to_hide(ws_base: Path, artifacts_root: Path, cache_dir: Path,
                   temp_base: Path) -> List[Path]:
    """Earlier runs, vendored answers and notes about them.  All restored later."""
    paths: List[Path] = []
    for parent in (ws_base, artifacts_root, cache_dir):
        paths += sorted(p for p in parent.iterdir() if p.is_dir())
    if ws_base == default_ws_base():
        # Results and analysis files next to the workspaces describe the fixes.
        paths += sorted(p for p in ws_base.parent.iterdir() if p.is_file())
    for name in ("bench_research", "real_issues_workspaces",
                 "real_issues_cell_artifacts", "p440", "click3362"):
        old = temp_base / name
        if old.is_dir():
            paths += sorted(p for p in old.iterdir() if p.is_dir()) or [old]
    paths += sorted(temp_base.glob("bench_*.json"))
    return list(dict.fromkeys(paths))


def _progress_view(results: Dict[str, Any]) -> Dict[str, Any]:
    """Scores only: the full results quote what agents and graders printed."""
    keep = ("run", "score", "resolved", "outcome", "timed_out", "contaminated")
    return {
        "metadata": results["metadata"],
        "partial": "scores only while the run is going (FA26-17)",
        "cells": [
            {**{k: v for k, v in cell.items() if k != "runs"},
             "runs": [{k: run.get(k) for k in keep} for run in cell["runs"]]}
            for cell in results["cells"]
        ],
    }


# ---------------------------------------------------------------------------
# Reporting + main
# ---------------------------------------------------------------------------


def _print_summary(cells: List[Dict[str, Any]]) -> None:
    print()
    header = f"{'instance':<40}{'harness':<14}{'mean':>6}  runs"
    print(header)
    print("-" * len(header))
    for cell in cells:
        runs = " ".join(
            f"{r['score']:.2f}" + ("!" if r.get("contaminated") else "")
            for r in cell["runs"])
        flag = "  FLAKY" if cell["flaky"] else ""
        if cell.get("contaminated_runs"):
            flag += (f"  CONTAMINATED {cell['contaminated_runs']}"
                     f"/{len(cell['runs'])}")
        if cell.get("excluded"):
            flag += "  EXCLUDED-FROM-SCORE"
        # FA26-F7: the second score, when the cell carries one.
        att = cell.get("mean_attempted_score")
        att_str = f"  att={att:.2f}" if isinstance(att, (int, float)) else ""
        print(f"{cell['instance']:<40}{cell['harness']:<14}"
              f"{cell['mean_score']:>6.2f}  {runs}{flag}{att_str}")
    print()
    by_instance: Dict[str, Dict[str, float]] = {}
    for cell in cells:
        if cell.get("excluded"):
            continue  # FA26-12: an all-contaminated cell leaves the verdict
        by_instance.setdefault(cell["instance"], {})[cell["harness"]] = cell["mean_score"]
    for inst_id, scores in by_instance.items():
        if len(scores) < 2:
            continue
        (h1, s1), (h2, s2) = scores.items()
        if s1 == s2:
            print(f"{inst_id}: tie ({s1:.2f})")
            continue
        winner = h1 if s1 > s2 else h2
        print(f"{inst_id}: {winner} wins ({max(s1, s2):.2f} vs {min(s1, s2):.2f})")


def build_parser() -> argparse.ArgumentParser:
    """The CLI surface, separable from ``main`` so tests pin the defaults."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instances", default="all",
                        help="comma list of instance ids, or 'all'")
    parser.add_argument("--split", default=None, choices=list(SPLITS),
                        help="restrict the run to one pack split "
                             "(development / held_out); combined with "
                             "--instances, the explicit ids must be in it")
    parser.add_argument("--harnesses", default="codingagent,opencode",
                        help="comma list: codingagent,opencode")
    parser.add_argument("--timeout", type=int, default=DEFAULT_AGENT_TIMEOUT_S,
                        help="agent-cell timeout seconds (default: 1200; s1 "
                             "evidence: a 12B fix loop needs ~15-30 turns, "
                             "and 600s killed pytest-15471 uninformatively; "
                             "2027-01-01 rerun evidence: max observed "
                             "completion 889s and three cap-hit runs already "
                             "graded 1.0 -- 900s cut finished work "
                             "mid-polish, so the cap moved to 1.35x p100)")
    parser.add_argument("--grade-timeout", type=int, default=300,
                        help="grading pytest timeout seconds (default: 300)")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--output", default=None,
                        help="write results JSON to this path")
    parser.add_argument("--workdir-base", default=None)
    parser.add_argument("--cache-dir", default=None,
                        help="vendor artifact cache (default: %%TEMP%%/opencode/"
                             "bench_real_issues_cache)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print resolved harness commands without executing")
    parser.add_argument("--preflight-probes", type=int, default=0,
                        help="run N OC FileSystem flakiness probes before benching")
    parser.add_argument("--server-url", default=faceoff.DEFAULT_SERVER_URL)
    parser.add_argument("--preflight-timeout", type=int, default=240,
                        help="seconds for the OC connectivity preflight at "
                             "minute zero; raise it for remote model "
                             "endpoints whose first byte is slower than the "
                             "window (the GLM-flash bench measured ~250 s "
                             "per first byte, owner 2027-01-01)")
    parser.add_argument("--ca-provider", default=faceoff.DEFAULT_CA_PROVIDER)
    parser.add_argument("--ca-model", default=faceoff.DEFAULT_CA_MODEL)
    parser.add_argument("--opencode-model", default=faceoff.DEFAULT_OPENCODE_MODEL)
    parser.add_argument("--restore", action="store_true",
                        help="put files back that a killed run left packed away, "
                             "then exit")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.restore:
        failed = bench_vault.AnswerVault(bench_vault.default_store()).restore_all()
        for item in failed:
            print(f"NOT RESTORED: {item}", file=sys.stderr)
        return 1 if failed else 0

    pack = load_instance_pack()
    if args.split:
        pack = select_by_split(pack, args.split)
    by_id = {inst["id"]: inst for inst in pack}
    ids = (list(by_id) if args.instances == "all"
           else [i.strip() for i in args.instances.split(",") if i.strip()])
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        parser.error(f"unknown instance(s): {', '.join(unknown)} "
                     f"(available: {', '.join(by_id)})")
    selected = [by_id[i] for i in ids]
    unverified = [inst["id"] for inst in selected
                  if (inst.get("verified") or {}).get("status") != "verified"]
    if unverified:
        parser.error(f"instance(s) lack phase-2 verified f2p/p2p lists: "
                     f"{', '.join(unverified)}")
    harness_list = [h.strip() for h in args.harnesses.split(",") if h.strip()]
    bad = [h for h in harness_list if h not in faceoff.HARNESSES]
    if bad:
        parser.error(f"unknown harness(es): {', '.join(bad)} "
                     f"(available: {', '.join(faceoff.HARNESSES)})")

    if args.dry_run:
        probe_ws = Path(tempfile.gettempdir()) / "_bench_realissues_dryrun_ws"
        probe_ws.mkdir(parents=True, exist_ok=True)
        for inst in selected:
            prompt = build_prompt(inst)
            for harness in harness_list:
                cmd = (build_ca_cmd(probe_ws, prompt, args.ca_provider, args.ca_model)
                       if harness == "codingagent"
                       else faceoff.build_opencode_cmd(probe_ws, prompt,
                                                       args.opencode_model))
                print(f"\n# {inst['id']} / {harness}")
                print(" ".join(shlex.quote(c) for c in cmd) if cmd else "<unavailable>")
        return 0

    temp_base = Path(os.environ.get("TEMP", tempfile.gettempdir())) / "opencode"
    # Workspaces default OUTSIDE %TEMP% (MSYS /tmp alias trap -- see
    # default_ws_base); the vendor cache stays in %TEMP% (bench-read only,
    # OC never touches it).
    ws_base = (Path(args.workdir_base) if args.workdir_base
               else default_ws_base())
    ws_base.mkdir(parents=True, exist_ok=True)
    cache_dir = (Path(args.cache_dir) if args.cache_dir
                 else temp_base / "bench_real_issues_cache")
    cache_dir.mkdir(parents=True, exist_ok=True)

    # One bench-owned OC fake home for all cells (mirrors the faceoff bench).
    oc_home = faceoff._oc_bench_home(ws_base.parent, args.opencode_model,
                                     args.server_url)
    artifacts_root = ws_base.parent / "real_issues_cell_artifacts"
    artifacts_root.mkdir(parents=True, exist_ok=True)

    opencode_bin = shutil.which("opencode")
    meta: Dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "git_revision": faceoff._capture_cmd(
            ["git", "rev-parse", "--short", "HEAD"], cwd=faceoff.REPO_ROOT),
        "opencode_version": (
            faceoff._capture_cmd([opencode_bin, "--version"])
            if opencode_bin else "<not on PATH>"
        ),
        "models": {
            "codingagent": f"{args.ca_provider}/{args.ca_model}",
            "opencode": args.opencode_model,
        },
        "server_url": args.server_url,
        "repeats": args.repeats,
        "timeout_s_per_run": args.timeout,
        "prompt_variant": PROMPT_VARIANT,
        "workspace_base": str(ws_base),
        "instances": ids,
        "ca_policy": "autonomous-permissive",
        "harnesses_requested": harness_list,
    }
    meta["server_health"] = faceoff._probe_server(args.server_url)

    # FA26-12 step 3: per-agent isolation preflight -- web fetch blocked,
    # shell curl blocked, model answering -- under each agent's real cell
    # env.  Any problem stops the run before a single cell executes.
    preflight_problems: List[str] = []
    for agent, cell_env in (
            ("codingagent", _ca_cell_env()),
            ("opencode", faceoff._oc_bench_env(oc_home))):
        preflight_problems += network_preflight(
            env=cell_env, server_url=args.server_url, agent=agent)
    if preflight_problems:
        for problem in preflight_problems:
            print(f"PREFLIGHT FAIL: {problem}", file=sys.stderr)
        print("network isolation preflight failed; refusing to run cells "
              "(FA26-12)", file=sys.stderr)
        return 1
    # The record must mirror the cells' real env: with a remote model
    # endpoint the allowlist extends NO_PROXY (owner, 2027-01-01); a
    # basalt run derives the untouched default.
    meta["network_isolation"] = {
        "preflight": "passed",
        "block_proxy": faceoff.NET_BLOCK_PROXY,
        "no_proxy": faceoff._net_block_vars(
            faceoff.model_api_allow_hosts(args.server_url))["NO_PROXY"],
        "model_api_allow_hosts": faceoff.model_api_allow_hosts(
            args.server_url),
        "oc_web_tools": "denied in bench config",
    }

    print(json.dumps({"metadata": meta}, indent=2))
    if meta["server_health"]["status"] != "ok":
        print(f"WARNING: model server health probe failed: {meta['server_health']}",
              file=sys.stderr)

    # SM-3 2027-01-01: a stale config OC resolves (the real home's residual
    # ~/.opencode/opencode.json, Schema-4) turns every OC cell into a silent
    # ECONNREFUSED.  Prove the connection at minute zero, not hour four.
    if "opencode" in harness_list:
        ok, diagnosis = faceoff.oc_connectivity_preflight(
            ws_base.parent, args.opencode_model, args.server_url,
            timeout=args.preflight_timeout,
            allow_hosts=faceoff.model_api_allow_hosts(args.server_url))
        if not ok:
            print("OC connectivity preflight failed -- refusing to run cells "
                  f"(SM-3 2027-01-01):\n{diagnosis}", file=sys.stderr)
            return 1
        print("OC connectivity preflight: ok", flush=True)

    if args.preflight_probes > 0:
        print(f"=== OC FileSystem preflight probes ({args.preflight_probes}) ===",
              flush=True)
        meta["preflight"] = run_oc_preflight(
            n=args.preflight_probes, model=args.opencode_model,
            server_url=args.server_url, base_dir=ws_base.parent,
        )
        print(f"preflight: {meta['preflight']['flaky_rate']} probes hit "
              "FileSystem errors", flush=True)
        # Fresh home for the real cells: the probes' DB/state must not carry.
        oc_home = faceoff._oc_bench_home(ws_base.parent, args.opencode_model,
                                         args.server_url)

    results: Dict[str, Any] = {"metadata": meta, "cells": []}
    out_path = Path(args.output) if args.output else None
    # All downloads first: afterwards the answers stay packed away.
    caches = {inst["id"]: vendor_instance(inst, cache_dir) for inst in selected}
    vault = bench_vault.AnswerVault(bench_vault.default_store())
    leftovers = vault.restore_all()  # of a killed run
    if leftovers:
        # Hiding the same paths again would replace the only good copy.
        for item in leftovers:
            print(f"NOT RESTORED: {item}", file=sys.stderr)
        print("files of an earlier run are still packed away; refusing to run "
              "cells (FA26-17)", file=sys.stderr)
        return 1
    try:
        for path in _paths_to_hide(ws_base, artifacts_root, cache_dir, temp_base):
            vault.hide(path)
        if vault.not_hidden:
            for item in vault.not_hidden:
                print(f"CANNOT HIDE: {item}", file=sys.stderr)
            print("other runs or answers stay readable; refusing to run cells "
                  "(FA26-17)", file=sys.stderr)
            return 1
        for inst in selected:
            for harness in harness_list:
                cell = _run_cell(inst, harness, ws_base, caches[inst["id"]], args,
                                 vault, oc_home=oc_home,
                                 artifacts_root=artifacts_root)
                results["cells"].append(cell)
                meta["not_hidden_during_run"] = list(vault.not_hidden)
                if out_path is not None:
                    # Schema-4 durability after every cell: scores in the
                    # open, the full record packed away until the end.
                    faceoff._dump_results(out_path, _progress_view(results))
                    vault.put_text(out_path, json.dumps(
                        results, indent=2, ensure_ascii=False))
    finally:
        for item in vault.restore_all():
            print(f"NOT RESTORED: {item}", file=sys.stderr)

    _print_summary(results["cells"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
