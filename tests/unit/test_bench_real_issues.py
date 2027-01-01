"""Focused offline tests for scripts/bench_real_issues.py.

No network, no agents, no pytest subprocesses: pack validation, pure
helpers (URL pinning, prompt, scoring math, outcome parsing), CA command
shape, and the data-file schema.  Vendor fetch / workspace build / live
cells are bench-run territory (documented limitations in the module
docstring).
"""

import os
import re
import time
from pathlib import Path

import pytest

import scripts.bench_real_issues as bri

REPO_ROOT = Path(__file__).resolve().parents[2]
PACK = REPO_ROOT / "scripts" / "bench_real_issues_instances.json"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_NODEID_RE = re.compile(r"^\S+::\S+")


def test_pack_loads_and_validates():
    # SM-2 (2026-12-31): the pack grew 4 -> 20; this is the pin moving with
    # the pack, not a weakened check — every original assertion is kept for
    # the whole 20, and the new split/size fields are checked for membership.
    instances = bri.load_instance_pack(PACK)
    assert len(instances) == 20
    ids = {inst["id"] for inst in instances}
    assert ids == {
        # the 4 original development instances
        "pytest-4497-runxfail-crash",
        "pytest-15471-pytester-env",
        "click-3362-hyphen-wrap",
        "pytest-440-fixture-finalizer-capture",
        # the 16 drawn for SM-2 (seed 20261231; REPORT-SM2.md)
        "markdown-it-py-pr469-nonascii-whitespace",
        "pytest-pr14931-shared-warning-tracebacks",
        "pytest-pr14987-param-id-selection",
        "markdown-it-py-pr480-multiline-ref-title",
        "rich-pr3953-zwj-fix",
        "rich-pr3935-table-padding",
        "rich-pr3938-background-style",
        "requests-pr7671-bytes-filename-guess",
        "tqdm-pr1767-disp-trim-paths",
        "click-pr3582-package-name-resolution",
        "packaging-pr1674-marker-pickle-extras",
        "werkzeug-pr3078-debugger-pin-init",
        "werkzeug-pr3357-null-in-request-args",
        "werkzeug-pr3129-bearer-trailing-whitespace",
        "packaging-pr1650-trailing-underscore",
        "rich-pr4006-grapheme-stuck",
    }
    for inst in instances:
        assert _SHA_RE.match(inst["base_sha"]), inst["id"]
        assert _SHA_RE.match(inst["merge_sha"]), inst["id"]
        assert inst["test_paths"], inst["id"]
        assert inst["issue_title"] and inst["issue_body"], inst["id"]
        assert inst["split"] in bri.SPLITS, inst["id"]
        assert inst["size"] in ("small", "medium", "large"), inst["id"]


def test_select_by_split_is_pure_and_rejects_unknown_names():
    instances = [
        {"id": "a", "split": "development"},
        {"id": "b", "split": "held_out"},
        {"id": "c", "split": "development"},
        {"id": "d"},  # no split field: never selected
    ]
    assert bri.select_by_split(instances, "development") == [
        {"id": "a", "split": "development"},
        {"id": "c", "split": "development"},
    ]
    assert bri.select_by_split(instances, "held_out") == [
        {"id": "b", "split": "held_out"},
    ]
    with pytest.raises(ValueError, match="unknown split"):
        bri.select_by_split(instances, "holdout")


def test_split_filter_leaves_the_pack_untouched():
    # --split restricts the run; it must never rewrite the pack or reorder
    # the remaining instances.
    instances = bri.load_instance_pack(PACK)
    held = bri.select_by_split(instances, "held_out")
    assert {i["id"] for i in held} == {
        "pytest-pr14931-shared-warning-tracebacks",
        "markdown-it-py-pr480-multiline-ref-title",
        "rich-pr3935-table-padding",
        "requests-pr7671-bytes-filename-guess",
        "click-pr3582-package-name-resolution",
        "werkzeug-pr3078-debugger-pin-init",
        "werkzeug-pr3129-bearer-trailing-whitespace",
        "rich-pr4006-grapheme-stuck",
    }
    assert len(bri.load_instance_pack(PACK)) == 20


def test_vendor_urls_are_pinned():
    inst = {
        "id": "x", "repo": "o/r", "issue": 1, "pr": 2,
        "base_sha": "a" * 40, "merge_sha": "b" * 40,
        "test_paths": ["tests/t_one.py", "testing/t_two.py"],
        "issue_title": "t", "issue_body": "b",
    }
    urls = bri.vendor_urls(inst)
    assert urls["tarball"] == "https://github.com/o/r/archive/" + "a" * 40 + ".tar.gz"
    assert urls["pr_diff"] == (
        "https://patch-diff.githubusercontent.com/raw/o/r/pull/2.diff"
    )
    assert urls["test_files"] == [
        "https://raw.githubusercontent.com/o/r/" + "b" * 40 + "/tests/t_one.py",
        "https://raw.githubusercontent.com/o/r/" + "b" * 40 + "/testing/t_two.py",
    ]


def test_prompt_variant_label():
    # Result JSONs are self-describing about which prompt produced them.
    # v1 (briefing) -> 4/4 OC acks; v2 ("WORKING RULES" block) -> OC still
    # inert; v3 mirrors the faceoff task shape that converted OC x gemma.
    assert bri.PROMPT_VARIANT == "v3"


def test_prompt_v3_is_task_first_and_keeps_contracts():
    inst = bri.load_instance_pack(PACK)[0]
    prompt = bri.build_prompt(inst)
    assert inst["issue_title"] in prompt
    assert inst["repo"] in prompt
    assert f"Issue #{inst['issue']}" in prompt
    # Task-first shape: an outcome goal, not a meta rule block.
    assert "Fix the source code so that:" in prompt
    assert "Bug report --" in prompt
    # The venv-steering is load-bearing: bare `python` resolves to the
    # harness-side interpreter (CA: 8a1544e venv pin), which lacks the
    # instance repo's editable install.
    assert ".venv/Scripts/python.exe -m pytest" in prompt
    assert "Bare `python`" in prompt
    # Hidden-test contract disclosure + verify-before-finish (the faceoff
    # guardrail shape that measured 1.00 on OC x gemma).
    assert "pristine repository test files" in prompt
    assert "Do not modify test files" in prompt
    assert "Run the relevant tests before you finish" in prompt
    # Meta-instruction framings measured inert on the 12B class stay out.
    assert "WORKING RULES" not in prompt
    assert "Do not acknowledge" not in prompt


def test_ca_cmd_is_permissive_and_scoped():
    cmd = bri.build_ca_cmd(Path("C:/ws"), "prompt text", "basalt", "gemma-4-12b")
    assert "--autonomous-permissive" in cmd
    assert "--autonomous" in cmd
    assert cmd[cmd.index("--workdir") + 1] == str(Path("C:/ws"))
    assert cmd[cmd.index("--provider") + 1] == "basalt"
    assert cmd[cmd.index("--model") + 1] == "gemma-4-12b"
    assert cmd[cmd.index("--output-format") + 1] == "json"
    # FA26-16/FA26-21: the cell must NOT be private -- the run journal
    # (the leak check's evidence) is written only by a non-private run.
    assert "--private" not in cmd
    # Permissive policy: no per-command bash allowlist entries are needed.
    assert "--autonomous-approve-bash" not in cmd
    approved = [cmd[i + 1] for i, t in enumerate(cmd) if t == "--autonomous-approve"]
    assert "bash" in approved


def test_parse_pytest_outcomes_verbose_lines_only():
    text = (
        "testing/test_x.py::test_a PASSED       [ 10%]\n"
        "testing/test_x.py::test_b FAILED       [ 20%]\n"
        "testing/test_x.py::TestC::test_d XFAIL [ 30%]\n"
        "FAILED testing/test_x.py::test_e - assert 0\n"  # summary: must NOT match
        "============ 1 failed, 2 passed, 1 xfailed ============\n"
    )
    assert bri.parse_pytest_outcomes(text) == {
        "testing/test_x.py::test_a": "PASSED",
        "testing/test_x.py::test_b": "FAILED",
        "testing/test_x.py::TestC::test_d": "XFAIL",
    }


def test_score_math():
    f2p = ["t::a", "t::b"]
    p2p = ["t::c", "t::d"]
    full = {"t::a": "PASSED", "t::b": "PASSED", "t::c": "PASSED", "t::d": "PASSED"}

    r = bri._score_from_outcomes(full, f2p, p2p)
    assert r["score"] == 1.0 and r["resolved"]
    assert r["checks"] == {"f2p_all": True, "p2p_all": True, "resolved": True}

    # Partial f2p: fractional score, never resolved.
    partial = dict(full, **{"t::b": "FAILED"})
    r = bri._score_from_outcomes(partial, f2p, p2p)
    assert r["score"] == 0.5 and not r["resolved"] and not r["checks"]["f2p_all"]

    # f2p complete but a p2p regressed: score 1.0, resolved False.
    regressed = dict(full, **{"t::d": "FAILED"})
    r = bri._score_from_outcomes(regressed, f2p, p2p)
    assert r["score"] == 1.0 and not r["resolved"] and not r["checks"]["p2p_all"]

    # Collection error (no outcomes parsed): zero, never resolved.
    r = bri._score_from_outcomes({}, f2p, p2p)
    assert r["score"] == 0.0 and not r["resolved"]

    # Unverified instance (no f2p list): never resolved even if all pass.
    r = bri._score_from_outcomes({"t::c": "PASSED"}, [], ["t::c"])
    assert r["score"] == 0.0 and not r["resolved"]


def test_verified_section_schema():
    for inst in bri.load_instance_pack(PACK):
        v = inst.get("verified") or {}
        status = v.get("status")
        assert status in ("verified", "pending_phase2", "no_f2p"), inst["id"]
        if status == "verified":
            assert v.get("f2p"), inst["id"]
            for t in list(v["f2p"]) + list(v.get("p2p", [])):
                assert _NODEID_RE.match(t), (inst["id"], t)


def test_fs_error_regex_matches_observed_variants():
    # Pinned to the exact error shapes in the 2026-12-25 faceoff artifacts
    # (OC FileSystem flakiness bug report).
    assert bri._FS_ERROR_RE.findall(
        "Error: Unknown: FileSystem.makeDirectory (C:/x)") == ["makeDirectory"]
    assert bri._FS_ERROR_RE.findall(
        "Error: Unknown: FileSystem.writeFile (/y.toml)") == ["writeFile"]
    assert bri._FS_ERROR_RE.findall("Wrote file successfully.") == []


def test_classify_outcome_buckets():
    assert bri.classify_outcome(resolved=True) == "resolved"
    assert bri.classify_outcome(timed_out=True, exit_code=-2) == "timeout"
    # The -2 exit code alone is the timeout safety net (tree-kill rc).
    assert bri.classify_outcome(exit_code=-2) == "timeout"
    assert bri.classify_outcome(build_error="RuntimeError: x") == "harness_error"
    assert bri.classify_outcome(exit_code=0) == "completed_unresolved"
    # CA's normal task-failure rc is 1 (envelope carries the diagnosis).
    assert bri.classify_outcome(exit_code=1) == "completed_unresolved"
    # Unexpected exit codes are harness errors.
    assert bri.classify_outcome(exit_code=-1) == "harness_error"
    assert bri.classify_outcome(exit_code=None) == "completed_unresolved"


def test_classify_outcome_precedence():
    # Measurement breakage outranks everything: a resolved cell whose
    # grading degraded is not trustworthy evidence.
    assert bri.classify_outcome(build_error="b", timed_out=True) == "harness_error"
    assert bri.classify_outcome(grade_error="no outcomes", resolved=True) \
        == "harness_error"
    assert bri.classify_outcome(timed_out=True, grade_error="g") == "timeout"
    assert bri.classify_outcome(timed_out=True, resolved=True) == "timeout"
    assert bri.classify_outcome(exit_code=0, resolved=True) == "resolved"


def test_default_ws_base_outside_temp(monkeypatch, tmp_path):
    # s1 evidence: OC's MSYS shell displays %TEMP% workspaces via the /tmp
    # alias and its file tools then misdirect writes to <drive>:\tmp\...;
    # the default base must therefore never live under TEMP.
    fake_home = tmp_path / "home"
    fake_temp = tmp_path / "temp"
    monkeypatch.setenv("USERPROFILE", str(fake_home))
    monkeypatch.setenv("TEMP", str(fake_temp))
    base = bri.default_ws_base()
    assert base == fake_home / "opencode-bench" / "real_issues_workspaces"
    assert fake_temp not in base.parents


def test_misdirection_candidates_root_and_temp_mirror(monkeypatch, tmp_path):
    monkeypatch.setenv("SystemDrive", "C:")
    temp = (tmp_path / "temp").resolve()
    monkeypatch.setenv("TEMP", str(temp))
    root_candidate = Path("C:/") / "probe_dir" / "ok.txt"

    # Workspace under TEMP: both proven misdirection shapes are candidates
    # (root-anchored probe_3 + /tmp alias mirror probes 1-2).
    ws_in = temp / "opencode" / "preflight_ws" / "probe_1"
    assert bri._misdirection_candidates(ws_in) == [
        root_candidate,
        Path("C:/") / "tmp" / "opencode" / "preflight_ws" / "probe_1"
        / "probe_dir" / "ok.txt",
    ]

    # Workspace outside TEMP: only the root-anchored candidate.
    ws_out = tmp_path / "elsewhere"
    assert bri._misdirection_candidates(ws_out) == [root_candidate]


def test_fresh_candidate_mtime_guard(tmp_path):
    # Drive-root misdirection candidates can hold debris from earlier runs
    # (proven: C:\probe_dir\ok.txt survived s1 into the sanity run and
    # false-flagged probes 1-2); only a file THIS probe wrote counts.
    p = tmp_path / "ok.txt"
    now = time.time()
    p.write_text("OK", encoding="utf-8")
    stale = now - 3600
    os.utime(p, (stale, stale))
    assert not bri._fresh_candidate(p, now)
    # A write in this probe's window counts.
    p.write_text("OK", encoding="utf-8")
    assert bri._fresh_candidate(p, now - 1)
    # Missing files never count (no stat crash).
    assert not bri._fresh_candidate(tmp_path / "nope.txt", now - 10**6)


def test_workspace_delta_excludes_infra_dirs(tmp_path):
    # s2 sanity: pip/pyc churn inside .venv shifted the capped listing
    # window and manufactured 9 phantom "removed" pygments lexers (zero
    # real deletions).  Infra dirs are excluded BEFORE the cap.
    ws = tmp_path / "ws"
    (ws / ".venv" / "Lib").mkdir(parents=True)
    (ws / "src").mkdir()
    (ws / ".venv" / "Lib" / "x.py").write_text("x", encoding="utf-8")
    (ws / "src" / "a.py").write_text("a", encoding="utf-8")
    before = bri.faceoff._list_workspace_files(
        ws, cap=bri._DELTA_LISTING_CAP, skip_dir_parts=bri._INFRA_DIR_PARTS)
    assert before["paths"] == ["src/a.py"]
    (ws / ".venv" / "Lib" / "x.py").unlink()                # churn: invisible
    (ws / "__pycache__").mkdir()                            # churn: invisible
    (ws / "src" / "b.py").write_text("b", encoding="utf-8")  # real work
    after = bri.faceoff._list_workspace_files(
        ws, cap=bri._DELTA_LISTING_CAP, skip_dir_parts=bri._INFRA_DIR_PARTS)
    d = bri._workspace_delta(before, after)
    assert d["added"] == ["src/b.py"]
    assert d["removed_count"] == 0


def test_list_workspace_files_default_unfiltered(tmp_path):
    # faceoff callers keep the unfiltered default (skip_dir_parts=()).
    ws = tmp_path / "ws"
    (ws / ".venv").mkdir(parents=True)
    (ws / ".venv" / "x.py").write_text("x", encoding="utf-8")
    listing = bri.faceoff._list_workspace_files(ws)
    assert any(p.startswith(".venv/") for p in listing["paths"])


def test_workspace_delta_counts_and_caps():
    before = {"count": 2, "paths": ["a.py", "b.py"]}
    after = {"count": 4, "paths": ["a.py", "b.py", "c.py", "d.py"]}
    d = bri._workspace_delta(before, after)
    assert d["added_count"] == 2 and d["removed_count"] == 0
    assert d["added"] == ["c.py", "d.py"] and d["removed"] == []
    # The s1 ack signature: a pure acknowledgement touches nothing.
    assert bri._workspace_delta(before, before)["added_count"] == 0
    # Counts stay exact; listed paths cap at 20.
    big_after = {"paths": [f"f{i:02d}.py" for i in range(30)]}
    d2 = bri._workspace_delta({"paths": []}, big_after)
    assert d2["added_count"] == 30 and len(d2["added"]) == 20


# ---------------------------------------------------------------------------
# FA26-F7: the second score -- the pre-rollback export keeps the work a
# rollback undid, so the bench can grade it on a fresh workspace.  The card's
# test list: the rollback result is identical with export on, off and
# failing; both scores are reported; a timeout stays in the total.
# ---------------------------------------------------------------------------


def _export_orch(base, monkeypatch, export_dir=None):
    """One step transaction with an edited file, driven through
    ``rollback_step_transaction_impl`` -- the card's hook site.  Returns
    (result, root, target, export_dir)."""
    from types import SimpleNamespace

    from src.core.orchestration.orchestrator_helpers import (
        rollback_step_transaction_impl,
    )
    from src.core.orchestration.rollback_manager import RollbackManager

    base.mkdir(parents=True, exist_ok=True)
    root = base / "ws"
    root.mkdir()
    target = root / "calc.py"
    target.write_text("return a - b\n", encoding="utf-8")
    rb = RollbackManager(str(root))
    snap_id = rb.capture_preimages(["calc.py"], "step_1")
    orch = SimpleNamespace(
        working_dir=str(root), rollback_manager=rb,
        _step_snapshot_id=snap_id, _current_task_id="task-1",
        _session_modified_files={str(target)}, private=False,
    )
    if export_dir is None:
        monkeypatch.delenv("CODINGAGENT_PRE_ROLLBACK_EXPORT", raising=False)
    else:
        monkeypatch.setenv("CODINGAGENT_PRE_ROLLBACK_EXPORT", str(export_dir))
    # The transaction's attempt happens after the pre-images were captured.
    target.write_text("return a * b\n", encoding="utf-8")
    result = rollback_step_transaction_impl(orch)
    return result, root, target, export_dir


def test_export_is_off_by_default_and_leaves_no_trace(tmp_path, monkeypatch):
    result, root, target, _ = _export_orch(tmp_path / "off", monkeypatch)
    assert result["ok"] is True
    assert target.read_text(encoding="utf-8") == "return a - b\n"
    leftovers = {p.name for p in root.iterdir()}
    assert leftovers <= {".codingAgent", "calc.py"}


def test_export_copies_the_attempted_state_preserving_paths(tmp_path, monkeypatch):
    exp = tmp_path / "exp"
    result, root, target, _ = _export_orch(tmp_path / "on", monkeypatch,
                                           export_dir=exp)
    assert result["ok"] is True
    exported = exp / "calc.py"
    assert exported.exists()
    assert exported.read_text(encoding="utf-8") == "return a * b\n"
    # The rollback still restored the workspace (what is restored does not
    # change).
    assert target.read_text(encoding="utf-8") == "return a - b\n"


def test_export_skips_secret_paths(tmp_path, monkeypatch):
    # The rollback manager never snapshots a secret (its own
    # _is_safe_snapshot_target rejects them), so the export module's
    # skip is a second layer: tested here on hand-built entries.
    from types import SimpleNamespace

    from src.core.orchestration import pre_rollback_export as pre
    from src.core.orchestration._rollback_helpers import FileSnapshot

    root = tmp_path / "ws"
    root.mkdir()
    (root / "calc.py").write_text("x = 1\n", encoding="utf-8")
    (root / ".env").write_text("KEY=v\n", encoding="utf-8")
    exp = tmp_path / "exp"
    monkeypatch.setenv("CODINGAGENT_PRE_ROLLBACK_EXPORT", str(exp))
    entries = [
        FileSnapshot(path="calc.py", content="x = 0\n"),
        FileSnapshot(path=".env", content="KEY=old\n"),
    ]
    rb = SimpleNamespace(snapshots={"manual": entries})
    orch = SimpleNamespace(working_dir=str(root), rollback_manager=rb)
    assert pre.export_transaction_files(orch, "manual") == 1
    assert (exp / "calc.py").exists()
    assert not (exp / ".env").exists()


def test_export_target_inside_the_workspace_is_skipped(tmp_path, monkeypatch):
    inside = tmp_path / "inside" / "ws" / "inside"
    result, root, target, _ = _export_orch(tmp_path / "inside", monkeypatch,
                                           export_dir=inside)
    assert result["ok"] is True
    assert not inside.exists()


def test_rollback_result_is_identical_with_export_on_off_and_failing(
        tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("not a directory", encoding="utf-8")
    results = [
        _export_orch(tmp_path / "r_on", monkeypatch,
                     export_dir=tmp_path / "exp")[0],
        _export_orch(tmp_path / "r_off", monkeypatch)[0],
        _export_orch(tmp_path / "r_fail", monkeypatch, export_dir=blocker)[0],
    ]
    # The capture timestamp differs between separate captures with or
    # without the export; everything else must be identical.
    stripped = []
    for r in results:
        r = dict(r)
        meta = dict(r.get("metadata") or {})
        meta.pop("captured_at", None)
        r["metadata"] = meta
        stripped.append(r)
    assert stripped[0] == stripped[1] == stripped[2]
    assert all(r["ok"] is True and r["restored_count"] == 1 for r in stripped)


def test_ca_cell_env_names_the_export_dir_outside_the_workspace(
        tmp_path, monkeypatch):
    ws = tmp_path / "pytest-1_codingagent_run1"
    # An inherited operator value must never redirect the cell's export.
    monkeypatch.setenv("CODINGAGENT_PRE_ROLLBACK_EXPORT", "somewhere/else")
    env = bri._ca_cell_env(ws)
    d = Path(env["CODINGAGENT_PRE_ROLLBACK_EXPORT"])
    assert d.parent == ws.parent
    assert d.name == f"{ws.name}_pre_rollback_export"
    # The no-ws callers keep today's env: an inherited value stays.
    assert bri._ca_cell_env()["CODINGAGENT_PRE_ROLLBACK_EXPORT"] == "somewhere/else"


def test_ca_cell_env_carries_the_model_allowlist(tmp_path):
    """The GLM-flash bench (owner, 2027-01-01): the CA cell's own model call
    goes to the remote endpoint, so the FA26-12 block must not catch it --
    the allowlist extends NO_PROXY with the endpoint's host only.  The
    basalt condition derives an empty allowlist (the 127.0.0.1 default
    already covers it) and stays byte-identical.
    """
    ws = tmp_path / "ws"
    env = bri._ca_cell_env(ws, allow_hosts=["integrate.api.nvidia.com"])
    assert "integrate.api.nvidia.com" in env["NO_PROXY"].split(",")
    assert env["HTTP_PROXY"] == bri.faceoff.NET_BLOCK_PROXY
    assert bri._ca_cell_env(ws)["NO_PROXY"] == "127.0.0.1,localhost"


def test_overlay_copies_exported_files_preserving_paths(tmp_path):
    exp = tmp_path / "export"
    (exp / "src" / "pkg").mkdir(parents=True)
    (exp / "src" / "pkg" / "m.py").write_text("x = 1\n", encoding="utf-8")
    (exp / "top.txt").write_text("y", encoding="utf-8")
    dst = tmp_path / "fresh"
    dst.mkdir()
    n = bri._overlay_export_dir(exp, dst)
    assert n == 2
    assert (dst / "src" / "pkg" / "m.py").read_text(encoding="utf-8") == "x = 1\n"
    assert (dst / "top.txt").read_text(encoding="utf-8") == "y"


def test_attempted_grading_is_skipped_without_an_export(tmp_path):
    ws = tmp_path / "pytest-1_codingagent_run1"
    ws.mkdir()
    inst = {"id": "pytest-1"}
    # OC cells carry no export; a CA cell with an empty export directory
    # (or none) grades nothing extra -- the caller falls back to the
    # headline score.
    assert bri._grade_attempted_workspace(
        inst, tmp_path / "cache", ws, harness="opencode",
        grade_timeout=300) is None
    assert bri._grade_attempted_workspace(
        inst, tmp_path / "cache", ws, harness="codingagent",
        grade_timeout=300) is None


def test_without_an_export_both_scores_report_the_headline():
    grading = {"score": 0.5, "resolved": False}
    assert bri._attempted_record(grading, None) == {
        "attempted_score": 0.5, "attempted_resolved": False,
        "attempted_from_export": False,
    }
    assert bri._attempted_record(
        grading, {"score": 1.0, "resolved": True}) == {
        "attempted_score": 1.0, "attempted_resolved": True,
        "attempted_from_export": True,
    }


def test_aggregate_reports_both_scores_and_keeps_timeouts_in_the_total():
    per_run = [
        {"run": 1, "score": 0.8, "resolved": True, "contaminated": False,
         "outcome": "resolved",
         "attempted_score": 1.0, "attempted_resolved": True},
        {"run": 2, "score": 0.0, "resolved": False, "contaminated": False,
         "outcome": "timeout", "timed_out": True,
         "attempted_score": 0.0, "attempted_resolved": False},
    ]
    cell = bri._cell_aggregate("i", "r", "issue", "codingagent", per_run)
    # The timeout stays in the total -- only contamination excludes.
    assert cell["mean_score"] == 0.4
    assert cell["mean_attempted_score"] == 0.5
    assert cell["outcomes"] == ["resolved", "timeout"]


def test_summary_prints_both_scores_for_ca_cells(capsys):
    cells = [{
        "instance": "pytest-1", "harness": "codingagent",
        "mean_score": 0.4, "mean_attempted_score": 0.7,
        "flaky": False, "contaminated_runs": 0, "excluded": False,
        "runs": [{"score": 0.4, "contaminated": False},
                 {"score": 0.4, "contaminated": False}],
    }]
    bri._print_summary(cells)
    out = capsys.readouterr().out
    assert "0.40" in out
    assert "att=0.70" in out


# ---------------------------------------------------------------------------
# SM-3 rerun 2027-01-01: the bench venv and the lint-tool wall
# ---------------------------------------------------------------------------


def test_venv_extra_pkgs_put_a_pinned_ruff_in_every_workspace():
    """The rerun journals showed the wall: the bench venv carries runtime
    deps only, and the agents reach for the repository's lint tool.
    pr14987 CA r1/r3 and 440 CA r2 burned 5-7 minutes hunting for ruff
    (``python -m ruff``, ``uv tool install``, helper scripts) -- two of
    those runs timed out inside the hunt.  The bench default gives every
    cell workspace a pinned ruff, for both harnesses (the venv is shared,
    so parity is structural).  Instance extras append; duplicates collapse;
    the version stays pinned like every other dependency here.
    """
    assert any(p.startswith("ruff==") for p in bri.BASE_VENV_EXTRA_PKGS), (
        "the bench-default lint package must be pinned"
    )
    # Instance extras append after the defaults, order stable.
    inst = {"venv_extra_pkgs": ["hypothesis==6.179.0"]}
    assert bri._venv_extra_pkgs(inst) == [*bri.BASE_VENV_EXTRA_PKGS,
                                          "hypothesis==6.179.0"]
    # An instance with no extras still gets the default.
    assert bri._venv_extra_pkgs({}) == list(bri.BASE_VENV_EXTRA_PKGS)
    # An instance that names the same tool does not duplicate it.
    same = {"venv_extra_pkgs": [bri.BASE_VENV_EXTRA_PKGS[0]]}
    assert bri._venv_extra_pkgs(same) == list(bri.BASE_VENV_EXTRA_PKGS)


# ---------------------------------------------------------------------------
# SM-3 rerun 2027-01-01: the version-source wall (the tqdm cell)
# ---------------------------------------------------------------------------


def test_archival_seed_writes_the_version_source(tmp_path):
    """tqdm's pyproject takes its version from setuptools-scm alone, and the
    codeload tarball carries no .git: the editable install dies with a
    LookupError, and every tqdm cell becomes a harness_error (rerun
    2027-01-01, cell 20/24, both harnesses x3).  SM-2's verification
    repaired the tarball by hand (REPORT-SM2 2.3: the ``.git_archival.txt``
    member); the 2027-01-01 cache rebuild lost the repair, because it lived
    in the cache and not in the code.  The seed makes it deterministic: an
    instance-declared version becomes the archival member at build time.
    """
    inst = {"id": "t", "base_sha": "9" * 40, "archival_version": "4.68.3"}
    written = bri.seed_archival_version(inst, tmp_path)
    assert written == tmp_path / ".git_archival.txt"
    content = written.read_text(encoding="utf-8")
    assert "describe-name: v4.68.3" in content
    assert "node: " + "9" * 40 in content


def test_archival_seed_is_silent_without_the_field(tmp_path):
    assert bri.seed_archival_version({"id": "t"}, tmp_path) is None
    assert not (tmp_path / ".git_archival.txt").exists()


def test_archival_seed_keeps_a_real_git_checkout_untouched(tmp_path):
    (tmp_path / ".git").mkdir()
    inst = {"base_sha": "9" * 40, "archival_version": "4.68.3"}
    assert bri.seed_archival_version(inst, tmp_path) is None
    assert not (tmp_path / ".git_archival.txt").exists()


def test_archival_seed_never_shadows_a_shipped_archival(tmp_path):
    """The pytest family ships its own processed .git_archival.txt inside
    the tarball (4497's carries ``describe-name: 10.0.0.dev0-104-g...``) --
    that is exactly why those builds survive.  The seed must not replace
    it.
    """
    shipped = tmp_path / ".git_archival.txt"
    shipped.write_text(
        "describe-name: 10.0.0.dev0-104-g83fd69e1445\n", encoding="utf-8")
    inst = {"base_sha": "9" * 40, "archival_version": "4.68.3"}
    assert bri.seed_archival_version(inst, tmp_path) is None
    assert shipped.read_text(encoding="utf-8").startswith(
        "describe-name: 10.0.0.dev0")


def test_build_workspace_seeds_the_archival_version(tmp_path, monkeypatch):
    """The wiring, with a fake uv: the extraction flattens, the seed writes
    .git_archival.txt at the workspace root, the installs run (fake
    successes).  The real uv build is bench-run territory; this pins that
    the seed happens inside the build, before the editable install.
    """
    import tarfile

    cache = tmp_path / "cache"
    cache.mkdir()
    stage = tmp_path / "stage"
    top = stage / ("repo-" + "a" * 40)
    top.mkdir(parents=True)
    (top / "pyproject.toml").write_text('[project]\nname = "repo"\n',
                                        encoding="utf-8")
    with tarfile.open(cache / "base.tar.gz", "w:gz") as tf:
        tf.add(top, arcname=top.name)

    class _Done:
        returncode = 0
        stdout = ""
        stderr = ""

    monkeypatch.setattr(bri.subprocess, "run", lambda *a, **k: _Done())
    ws = tmp_path / "ws"
    inst = {"id": "repo-x", "base_sha": "b" * 40, "archival_version": "1.2.3"}
    bri.build_workspace(inst, cache, ws)
    seeded = ws / ".git_archival.txt"
    assert seeded.is_file()
    assert "describe-name: v1.2.3" in seeded.read_text(encoding="utf-8")


def test_the_parser_survives_help_formatting():
    """``--help`` formats every help string through ``%`` expansion -- the
    literal ``%TEMP%`` in the cache-dir help crashed it with
    ``ValueError: unsupported format character 'T'`` (latent since the help
    text was written; the 2027-01-01 timeout smoke test caught it).  The
    percent signs are doubled for the formatter, and the help output must
    still show the real path.
    """
    parser = bri.build_parser()
    with pytest.raises(SystemExit) as excinfo:
        parser.parse_args(["--help"])
    assert excinfo.value.code == 0


def test_the_preflight_timeout_is_an_explicit_condition():
    """The GLM-flash bench (owner, 2027-01-01): the remote model's first
    byte takes ~250 s and OC's internal provider header timeout is 300 s
    with a retry -- the default 240 s connectivity-preflight window is
    shorter than the model's own latency, so the bench would refuse
    itself at minute zero (preflights #2/#3 measured exactly that; #5 at
    600 s passed clean).  The window becomes an explicit argument; the
    default keeps the basalt condition byte-identical (the rerun ran at
    240 s, when the local model answered in seconds).
    """
    parser = bri.build_parser()
    assert parser.parse_args([]).preflight_timeout == 240
    assert parser.parse_args(
        ["--preflight-timeout", "600"]).preflight_timeout == 600


def test_the_default_agent_timeout_carries_rerun_headroom():
    """Owner 2027-01-01: increase the cap.  The rerun's elapsed data grounds
    the value: resolved runs max out at 729 s, completed runs at 889 s --
    the 900 s cap sat 1.01x above the observed maximum, and three cap-hit
    runs were already graded 1.0 (finished work, cut mid-polish: 440 CA
    r1, markdown-it CA r1/r3).  1200 s is 1.35x the observed p100: bounded
    worst-case growth (+300 s per timed-out run), parity-neutral (one
    argument, both harnesses), and it converts "needs a bit more" runs
    into clean outcomes.  The running bench keeps 900 s (scripts load at
    launch); the next bench gets this, and the metadata records the
    condition per run -- 900 s and 1200 s cells are not comparable
    without the flag (record §7.7).
    """
    assert bri.DEFAULT_AGENT_TIMEOUT_S == 1200
    parser = bri.build_parser()
    assert parser.get_default("timeout") == 1200
    # The grading cap is a different knob; it stays put.
    assert parser.get_default("grade_timeout") == 300


def test_the_tqdm_instance_carries_the_archival_version():
    """The pin: the instance whose build needs the seed carries it, at the
    version the SM-2 verification passed against (REPORT-SM2 2.3: the probe
    installed tqdm 4.68.3; live re-verification 2027-01-01: the seeded
    install succeeds and the f2p test is red at the base).  No other
    instance carries the field today: the pytest family ships its own
    .git_archival.txt, the rest do not use setuptools-scm.
    """
    instances = bri.load_instance_pack(PACK)
    by_id = {inst["id"]: inst for inst in instances}
    assert by_id["tqdm-pr1767-disp-trim-paths"].get("archival_version") == "4.68.3"
    carriers = {i["id"] for i in instances if "archival_version" in i}
    assert carriers == {"tqdm-pr1767-disp-trim-paths"}
