"""Phase-2 verification of the real-issues pack, permanent (SM-2).

    python scripts/verify_instances.py --instances <id> --passes 2
    python scripts/verify_instances.py --skip-verified --passes 2

Verifies instances of ``scripts/bench_real_issues_instances.json`` (or a
candidate pack given with ``--pack``) the way phase 2 did on 2026-12-25,
and writes the ``verified`` blocks back (in place, or to ``--out``).

Per instance and per pass (``--passes``, the ticket verifies twice from a
fresh workspace and both runs must give the same lists):

  workspace = fresh tarball extraction (flattened to the ws root) + uv venv
              + editable install, as the bench runner builds it
  state A   = the workspace plus the merge-SHA test files: the tests of the
              merged PR run against the unfixed code
  state B   = a true reset — the tree is wiped (the venv stays), the base
              tarball is re-extracted, the editable install re-runs with
              ``--no-deps``, the tests are overlaid again, and the gold
              (non-test) fix is applied — then the same tests run

The four failure classes of the temporary phase-2 tool (recorded in
``docs/analysis/2026-12-25-real-issues-pack.md`` section 2) are fixed here
by construction:

1. verbose only — ``-v --tb=no``, never a netting ``-q``, and the per-test
   outcome lines are parsed with the runner's own parser;
2. ``p.returncode`` and ``p.stdout`` stay apart (no tuple unpacking of a
   ``CompletedProcess``), and state B is a true reset, so state A cannot
   carry gold-fix pollution;
3. the diff is bytes from the cache to ``git apply`` — never ``write_text``,
   which on Windows turns LF into CRLF and makes the patch refuse to apply;
4. after the reset the editable install re-runs (``--no-deps``, freezing
   the dependency set state A installed): the build backend regenerates the
   generated file (setuptools-scm's ``_version.py`` for pytest) that the
   tarball re-extraction wiped.

Grading rules (parity with the runner's scoring): passing means ``PASSED``
exactly — ``FAILED``, ``ERROR``, ``XFAIL``, ``XPASS`` or a missing outcome
count as not passing.  f2p fails state A and passes state B; p2p passes
both; still-failing fails both; newly-failing passes A and fails B.  A test
whose results differ between passes is unstable: it is left out of both
lists and recorded under ``unstable``.  An instance with no fail-to-pass
test is a verification failure, not a silent empty list.

Workspaces and per-state pytest logs live under the workdir base (default
``<home>/opencode-bench/real_issues_workspaces/verify_instances``, outside
%TEMP% for the same reason as the runner's); they are kept for debugging
and re-made fresh on the next run of the same instance.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

try:
    import bench_agent_faceoff as faceoff
    import bench_real_issues as bri
except ImportError:  # imported as scripts.verify_instances (e.g. from tests)
    import scripts.bench_agent_faceoff as faceoff
    import scripts.bench_real_issues as bri


class VerificationError(RuntimeError):
    """One instance could not be verified; the message says why."""


#: Fixed argv only — never model-generated input (SEC-3/SEC-4 do not reach
#: this tool; the repo root holds no git.exe, so the name resolves safely).
_GIT = "git"

#: ``diff --git`` starts one per-file chunk of a git diff.
_DIFF_HEADER = re.compile(rb"^diff --git ", re.MULTILINE)


# ---------------------------------------------------------------------------
# The gold fix: the PR diff minus the graded test paths (bug 3: bytes)
# ---------------------------------------------------------------------------


def non_test_diff(diff: bytes, test_paths: Sequence[str]) -> bytes:
    """The PR diff without the chunks whose file is a graded test path.

    The tests of state B come from the merge-SHA overlay, so the diff's own
    changes to those files are dropped; every other chunk — including test
    files the PR touched outside ``test_paths`` — is part of the gold fix.
    Bytes are kept exactly: the chunks are sliced and joined, never
    re-encoded (the old tool's ``write_text`` corrupted LF into CRLF and
    ``git apply`` refused the patch).  Paths with spaces are matched as
    GitHub writes them; a diff without ``diff --git`` headers is kept whole.
    """
    wanted = {str(p).replace("\\", "/") for p in test_paths}
    marks = [m.start() for m in _DIFF_HEADER.finditer(diff)]
    if not marks:
        return diff
    chunks: List[bytes] = []
    for index, start in enumerate(marks):
        end = marks[index + 1] if index + 1 < len(marks) else len(diff)
        chunk = diff[start:end]
        header = chunk.split(b"\n", 1)[0]
        parts = header.split(b" b/", 1)
        path = parts[1].strip().decode("utf-8", "replace") if len(parts) == 2 else None
        if path is None or path not in wanted:
            chunks.append(chunk)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# Workspace states (bugs 2, 3 and 4 live here)
# ---------------------------------------------------------------------------


def _extract_base(cache: Path, ws: Path, inst: Dict[str, Any]) -> None:
    """Re-extract the base tarball flattened into *ws* (as the runner does).

    The seed travels with it: the runner's build seeds an instance-declared
    archival version after the same extraction (SM-3 rerun 2027-01-01, the
    tqdm wall), and state B re-installs from the re-extracted tree -- an
    unseeded tree would die in ``_reinstall`` exactly like the bench's did.
    """
    with tarfile.open(cache / "base.tar.gz", "r:gz") as tf:
        top = tf.getnames()[0].split("/")[0]
        tf.extractall(ws, filter="data")
    staged = ws / top
    for child in staged.iterdir():
        shutil.move(str(child), str(ws / child.name))
    staged.rmdir()
    bri.seed_archival_version(inst, ws)


def _overlay_tests(inst: Dict[str, Any], cache: Path, ws: Path) -> None:
    """Overlay the pristine merge-SHA test files, byte for byte."""
    for rel in inst["test_paths"]:
        src = cache / "test_files" / rel
        dst = ws / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(src.read_bytes())


def _wipe_tree_keep_venv(ws: Path) -> None:
    for child in ws.iterdir():
        if child.name == ".venv":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()


def _reinstall(ws: Path, timeout: int) -> None:
    """Bug 4: after the reset, re-run the editable install with ``--no-deps``
    — the dependency set stays frozen from state A, and the build backend
    regenerates the generated file the tarball re-extraction wiped."""
    venv_py = ws / ".venv" / "Scripts" / "python.exe"
    p = subprocess.run(
        ["uv", "pip", "install", "--python", str(venv_py), "-e", ".", "--no-deps"],
        cwd=str(ws), capture_output=True, text=True, timeout=timeout,
        # the Windows locale codec (cp1252) cannot decode some build output
        encoding="utf-8", errors="replace",
    )
    if p.returncode != 0:
        raise VerificationError(
            f"state B reinstall failed: {((p.stdout or '') + (p.stderr or ''))[-300:]}"
        )


def _apply_gold_fix(
    inst: Dict[str, Any], cache: Path, ws: Path, ws_base: Path, timeout: int
) -> None:
    """Apply the gold (non-test) fix, byte-safely (bug 3)."""
    diff = non_test_diff((cache / "pr.diff").read_bytes(), inst["test_paths"])
    if not diff.strip():
        raise VerificationError("the PR diff holds no non-test change to apply")
    diff_path = ws_base / f"{ws.name}-gold.diff"
    diff_path.write_bytes(diff)  # never write_text: LF must survive (bug 3)
    p = subprocess.run(
        [_GIT, "apply", str(diff_path)],
        cwd=str(ws), capture_output=True, text=True, timeout=timeout,
        encoding="utf-8", errors="replace",
    )
    if p.returncode != 0:
        raise VerificationError(f"git apply refused the gold fix: {p.stderr[-300:]}")


def _venv_python(ws: Path) -> str:
    """The instance venv's interpreter description, e.g. ``Python 3.13.11``."""
    venv_py = ws / ".venv" / "Scripts" / "python.exe"
    try:
        p = subprocess.run([str(venv_py), "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (p.stdout or p.stderr or "unknown").strip() or "unknown"


def _run_state(
    ws: Path, inst: Dict[str, Any], artifacts: Path, *,
    pass_no: int, state: str, timeout: int,
) -> Dict[str, str]:
    """Run the graded test files verbosely with the workspace venv and parse
    the per-test outcomes (bug 1: verbose only; bug 2: rc and output apart).

    ``BENCH_VERIFY_PASS`` / ``BENCH_VERIFY_STATE`` mark the run so a test can
    be made to flip deterministically (the invented-project test does).
    """
    venv_py = ws / ".venv" / "Scripts" / "python.exe"
    env = {
        **os.environ,
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "BENCH_VERIFY_PASS": str(pass_no),
        "BENCH_VERIFY_STATE": state,
    }
    artifacts.mkdir(parents=True, exist_ok=True)
    out_path = artifacts / f"state_{state}_stdout.log"
    err_path = artifacts / f"state_{state}_stderr.log"
    args = [str(venv_py), "-m", "pytest", *inst["test_paths"],
            "-v", "--tb=no", "-p", "no:cacheprovider"]
    per_test_timeout = inst.get("pytest_timeout_seconds")
    if per_test_timeout:
        # hang-class instances: a per-test timeout (pytest-timeout) turns a
        # hung test into a failure instead of consuming the state timeout;
        # parity with the runner's grading path.
        args += ["--timeout", str(per_test_timeout)]
    rc, timed_out = faceoff._run_process_tree(
        args, cwd=ws, env=env, timeout=timeout,
        stdout_path=out_path, stderr_path=err_path,
    )
    if timed_out:
        raise VerificationError(f"state {state}: pytest timed out (>{timeout}s)")
    text = out_path.read_text(encoding="utf-8", errors="replace")
    outcomes = bri.parse_pytest_outcomes(text)
    if not outcomes:
        err = err_path.read_text(encoding="utf-8", errors="replace")
        raise VerificationError(
            f"state {state}: no outcomes parsed (rc={rc}); "
            f"stdout tail: {text[-200:]!r}; stderr tail: {err[-200:]!r}"
        )
    return outcomes


# ---------------------------------------------------------------------------
# Consensus across passes
# ---------------------------------------------------------------------------


def _consensus(
    passes: List[Tuple[Dict[str, str], Dict[str, str]]],
) -> Tuple[List[str], List[str], List[str], List[str], List[str]]:
    """(f2p, p2p, still_failing, newly_failing, unstable) across the passes.

    A test is graded only when its (state A, state B) outcome pair is the
    same in every pass; a test whose results differ is unstable and left
    out.  Order follows the first verbose output (file and definition
    order), like the phase-2 lists.
    """
    universe: List[str] = []
    seen = set()
    for outcomes_a, outcomes_b in passes:
        for name in list(outcomes_a) + list(outcomes_b):
            if name not in seen:
                seen.add(name)
                universe.append(name)
    f2p: List[str] = []
    p2p: List[str] = []
    still: List[str] = []
    newly: List[str] = []
    unstable: List[str] = []
    for name in universe:
        pairs = {(a.get(name), b.get(name)) for a, b in passes}
        if len(pairs) != 1:
            unstable.append(name)
            continue
        (outcome_a, outcome_b), = pairs
        a_pass = outcome_a == "PASSED"
        b_pass = outcome_b == "PASSED"
        if not a_pass and b_pass:
            f2p.append(name)
        elif a_pass and b_pass:
            p2p.append(name)
        elif not a_pass and not b_pass:
            still.append(name)
        else:
            newly.append(name)
    return f2p, p2p, still, newly, unstable


def verify_instance(
    inst: Dict[str, Any], cache_dir: Path, ws_base: Path, *,
    passes: int = 1, timeout: int = 600,
) -> Dict[str, Any]:
    """Verify one instance and return its ``verified`` block.

    ``cache_dir`` is the vendor cache base (artifacts live under
    ``<cache_dir>/<id>/`` — the runner's convention); a cache hit needs no
    network.  Every pass is a fresh workspace; the lists must agree across
    passes or the differing tests are left out as unstable.
    """
    if passes < 1:
        raise ValueError("passes must be at least 1")
    cache = bri.vendor_instance(inst, Path(cache_dir))
    ws_base = Path(ws_base)
    ws_base.mkdir(parents=True, exist_ok=True)
    results: List[Tuple[Dict[str, str], Dict[str, str]]] = []
    interpreter = "unknown"
    for pass_no in range(1, passes + 1):
        ws = ws_base / f"{inst['id']}-pass{pass_no}"
        if ws.exists():
            shutil.rmtree(ws)
        ws.mkdir(parents=True)
        artifacts = ws_base / f"{inst['id']}-pass{pass_no}-artifacts"
        # State A: the runner's fresh workspace plus the merge-SHA tests.
        bri.build_workspace(inst, cache, ws, timeout=timeout)
        if interpreter == "unknown":
            # The tests run in the instance venv, so the source string names
            # that interpreter, not the harness one (phase 2 did the same).
            interpreter = _venv_python(ws)
        _overlay_tests(inst, cache, ws)
        outcomes_a = _run_state(
            ws, inst, artifacts, pass_no=pass_no, state="a", timeout=timeout
        )
        # State B: a true reset (bug 2 — no gold-fix pollution): wipe the
        # tree, re-extract the base, re-install (bug 4), re-overlay the
        # tests, apply the gold fix byte-safely (bug 3).
        _wipe_tree_keep_venv(ws)
        _extract_base(cache, ws, inst)
        _reinstall(ws, timeout)
        _overlay_tests(inst, cache, ws)
        _apply_gold_fix(inst, cache, ws, ws_base, timeout)
        outcomes_b = _run_state(
            ws, inst, artifacts, pass_no=pass_no, state="b", timeout=timeout
        )
        results.append((outcomes_a, outcomes_b))
    f2p, p2p, still, newly, unstable = _consensus(results)
    if not f2p:
        raise VerificationError(
            f"{inst['id']}: no fail-to-pass test found — the merged fix turns "
            f"nothing from red to green (p2p {len(p2p)}, unstable {len(unstable)})"
        )
    source = (
        f"verify_instances.py {datetime.date.today().isoformat()}: "
        f"{passes} pass{'es' if passes != 1 else ''} from fresh workspaces on "
        f"{sys.platform} / {interpreter}; "
        f"state A = base + merge-sha tests, state B = A + gold (non-test) fix applied"
    )
    if unstable:
        source += "; unstable left out: " + ", ".join(unstable)
    block: Dict[str, Any] = {
        "status": "verified",
        "f2p": f2p,
        "p2p": p2p,
        "source": source,
        "still_failing_after_fix_count": len(still),
        "newly_failing_after_fix_count": len(newly),
    }
    if unstable:
        block["unstable"] = unstable
    return block


# ---------------------------------------------------------------------------
# Pack level
# ---------------------------------------------------------------------------


def _select(
    all_instances: List[Dict[str, Any]], instances: str, skip_verified: bool
) -> List[Dict[str, Any]]:
    by_id = {inst["id"]: inst for inst in all_instances}
    ids = (
        list(by_id)
        if instances == "all"
        else [i.strip() for i in instances.split(",") if i.strip()]
    )
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise ValueError(f"unknown instance(s): {', '.join(unknown)}")
    selected = [by_id[i] for i in ids]
    if skip_verified:
        selected = [
            inst for inst in selected
            if (inst.get("verified") or {}).get("status") != "verified"
        ]
    return selected


def verify_pack(
    pack_path: Path, *, instances: str = "all", cache_dir: Path = None,
    workdir_base: Path = None, passes: int = 1, timeout: int = 600,
    out: Path = None, skip_verified: bool = False, dry_run: bool = False,
) -> int:
    """Verify the selected instances of a pack; return a process exit code.

    The ``verified`` blocks are written to ``out`` when given, else to the
    pack itself.  One instance failing to verify is printed and counted, not
    fatal: the rest still verify.
    """
    pack_path = Path(pack_path)
    data = json.loads(pack_path.read_text(encoding="utf-8"))
    all_instances: List[Dict[str, Any]] = data.get("instances", [])
    selected = _select(all_instances, instances, skip_verified)
    if not selected:
        print("nothing to verify — every selected instance is already verified")
        return 0
    if dry_run:
        for inst in selected:
            print(inst["id"])
        return 0
    temp_base = Path(os.environ.get("TEMP", tempfile.gettempdir())) / "opencode"
    cache_base = Path(cache_dir) if cache_dir else temp_base / "bench_real_issues_cache"
    cache_base.mkdir(parents=True, exist_ok=True)
    ws_base = (
        Path(workdir_base) if workdir_base
        else bri.default_ws_base() / "verify_instances"
    )
    failures = 0
    for inst in selected:
        try:
            block = verify_instance(
                inst, cache_base, ws_base, passes=passes, timeout=timeout
            )
        except VerificationError as exc:
            failures += 1
            print(f"{inst['id']}: FAILED — {exc}", flush=True)
            continue
        except Exception as exc:  # a vendor or install failure is a failure
            failures += 1
            print(f"{inst['id']}: FAILED — {type(exc).__name__}: {exc}", flush=True)
            continue
        inst["verified"] = block
        print(
            f"{inst['id']}: verified (f2p {len(block['f2p'])}, p2p {len(block['p2p'])}, "
            f"still-failing {block['still_failing_after_fix_count']}, "
            f"newly-failing {block['newly_failing_after_fix_count']})",
            flush=True,
        )
    target = Path(out) if out else pack_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {target} ({len(all_instances)} instances, {len(selected)} selected)")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instances", default="all",
                        help="comma list of instance ids, or 'all'")
    parser.add_argument("--pack", default=str(bri.PACK_PATH),
                        help="instance pack JSON (default: the committed pack)")
    parser.add_argument("--cache-dir", default=None,
                        help="vendor artifact cache base (default: same as the bench runner)")
    parser.add_argument("--workdir-base", default=None,
                        help="verification workspaces base (default: under the bench workspace base)")
    parser.add_argument("--passes", type=int, default=1,
                        help="verify N times from fresh workspaces; the lists "
                             "must agree (the ticket verifies twice)")
    parser.add_argument("--timeout", type=int, default=600,
                        help="timeout seconds per install and pytest run")
    parser.add_argument("--out", default=None,
                        help="write the updated pack here instead of in place")
    parser.add_argument("--skip-verified", action="store_true",
                        help="leave instances whose verified status is already 'verified'")
    parser.add_argument("--dry-run", action="store_true",
                        help="print what would be verified, without doing it")
    args = parser.parse_args()
    try:
        return verify_pack(
            Path(args.pack),
            instances=args.instances,
            cache_dir=Path(args.cache_dir) if args.cache_dir else None,
            workdir_base=Path(args.workdir_base) if args.workdir_base else None,
            passes=args.passes,
            timeout=args.timeout,
            out=Path(args.out) if args.out else None,
            skip_verified=args.skip_verified,
            dry_run=args.dry_run,
        )
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
