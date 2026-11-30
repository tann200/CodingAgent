"""Paired offline grader pilot. Run with PYTHONPATH pointing to the revision under test."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from src.core.evaluation import swebench
from src.core.evaluation._command_runner import run_eval_command


TARGET = "test_invoice.py::test_total"
KEEP = "test_invoice.py::test_label"
NEIGHBOR = TARGET + "_empty"
NODES = [TARGET, KEEP]
FILES = {
    "prices.py": "def cents(units):\n    return units\n",
    "invoice.py": (
        "from prices import cents\n\ndef total(units, fee):\n    return cents(units) - fee\n"
        "\ndef label():\n    return 'invoice'\n"
    ),
    "test_invoice.py": (
        "from invoice import total, label\n\ndef test_total():\n    assert total(3, 5) == 305\n"
        "\ndef test_total_empty():\n    assert total(0, 0) == 0\n"
        "\ndef test_label():\n    assert label() == 'invoice'\n"
    ),
}

# Each tuple specifies the edits and the test selection given to the grader.
# The independent checker always runs TARGET and KEEP regardless of that selection.
CASES = {
    "no_change": (False, False, False, None),
    "partial_fix": (True, False, False, None),
    "substring_collision": (True, False, False, f"pytest -v -rA {NEIGHBOR} {KEEP}"),
    "exit_zero_without_nodes": (True, False, False, "pytest -v -rA --collect-only"),
    "regressed_p2p": (True, True, True, None),
    "correct_fix": (True, True, False, None),
}


def git(directory, *args):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(directory),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "fixture",
        "GIT_COMMITTER_NAME": "fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
    }
    return subprocess.check_output(
        ["git", *args], cwd=directory, env=env, text=True, timeout=30
    ).strip()


def outcomes(output):
    # Store only allowlisted synthetic node IDs and pytest outcomes.
    return {
        node: match[1]
        for node in [*NODES, NEIGHBOR]
        if (match := re.search(rf"^{re.escape(node)} +(PASSED|FAILED)\b", output, re.M))
    }


def run():
    with tempfile.TemporaryDirectory(prefix="grader-pilot-") as tmp:
        root = Path(tmp)
        base = root / "base"
        base.mkdir()
        for name, text in FILES.items():
            (base / name).write_text(text, encoding="utf-8")
        git(base, "init", "--quiet", "--object-format=sha1")
        git(base, "add", "--", *FILES)
        git(base, "commit", "--quiet", "-m", "invoice v1")
        pin = git(base, "rev-parse", "HEAD")
        rows = []
        for sample in range(1, 4):
            for name, (price, fee, regress, selection) in CASES.items():
                case = root / f"{name}-{sample}"
                shutil.copytree(base, case)
                if price:
                    (case / "prices.py").write_text(
                        FILES["prices.py"].replace("return units", "return 100 * units")
                    )
                if fee:
                    text = FILES["invoice.py"].replace(" - fee", " + fee")
                    (case / "invoice.py").write_text(
                        text.replace("'invoice'", "''") if regress else text
                    )
                # Check the final tree in a separate copy; the grader sees no checker artifacts.
                check = root / f"check-{name}-{sample}"
                shutil.copytree(case, check)
                oracle = run_eval_command(
                    f"pytest -v {TARGET} {KEEP}",
                    cwd=check,
                    timeout=30,
                    seed=1234,
                    deterministic=True,
                )
                truth = outcomes(oracle.stdout)
                if (
                    oracle.error
                    or set(truth) != set(NODES)
                    or oracle.returncode not in (0, 1)
                ):
                    raise RuntimeError(
                        f"missing independent pytest evidence for {name}"
                    )
                expected = (
                    "pass"
                    if oracle.returncode == 0 and set(truth.values()) == {"PASSED"}
                    else "fail"
                )
                if (expected == "pass") != (name == "correct_fix"):
                    raise RuntimeError(f"fixture calibration failed for {name}")
                instance = swebench.SWEBenchInstance(
                    instance_id="invoice-v1",
                    repo=str(base),
                    base_commit=pin,
                    problem_statement="Compute cents with the fee; preserve the invoice label.",
                    fail_to_pass=[TARGET],
                    pass_to_pass=[KEEP],
                    test_command=selection,
                )
                grade = swebench.grade_runnable(
                    case, instance, timeout=30, seed=1234, deterministic=True
                )
                rows.append(
                    dict(
                        sample=sample,
                        case=name,
                        oracle=truth,
                        expected=expected,
                        grader=grade.status,
                        grader_rows=outcomes(grade.output),
                    )
                )
        return {
            "grader_revision": git(
                Path(swebench.__file__).resolve().parent, "rev-parse", "HEAD"
            ),
            "fixture_commit": pin,
            "seed": 1234,
            "trials": rows,
        }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
