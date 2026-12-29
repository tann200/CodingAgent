"""GIT-1: the rule for ``main`` names a check that exists and that waits for all the others."""

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CI = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
RULES = {r["type"]: r.get("parameters", {}) for r in json.loads((ROOT / ".github/rulesets/main.json").read_text(encoding="utf-8"))["rules"]}


def test_the_rule_asks_for_a_check_that_exists():
    assert {"deletion", "non_fast_forward", "pull_request"} <= set(RULES)
    assert [c["context"] for c in RULES["required_status_checks"]["required_status_checks"]] == ["ready"]
    assert "pull_request" in CI[True]  # YAML reads the word "on" as True


def test_ready_waits_for_every_job_that_always_runs():
    jobs = {name: job for name, job in CI["jobs"].items() if name != "ready"}
    assert set(CI["jobs"]["ready"]["needs"]) == {name for name, job in jobs.items() if "if" not in job}
    assert CI["jobs"]["ready"]["if"] == "always()"  # a skipped check would count as green
