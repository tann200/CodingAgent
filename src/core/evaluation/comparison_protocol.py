"""Deterministic SWE-bench comparison protocol gate.

The gate is deliberately small: it validates a frozen fixture manifest and a
redacted trial report, then decides whether speed/latency comparisons are
eligible. It does not launch agents, providers, or peer harnesses.

Release rule: zero false success on the deterministic fault lane before any
model-to-model speed claim. A passing model trial must name the exact pytest
node IDs declared by its fixture; substring matches and bare zero exits do not
count.
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Set, Tuple

from src.core.evaluation.swebench import SWEBenchInstance

PROTOCOL_VERSION = 1
_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_EXCLUDED_DIRS = frozenset(
    {".git", ".codingAgent", "__pycache__", ".pytest_cache", ".ruff_cache"}
)
_GIT_TIMEOUT_S = 30

# These classes cover the audit's false-success boundaries: no edit, wrong
# edit, substring credit, vacuous zero exit, stale green receipt, swallowed
# rollback failure, and provider error turned into an empty success.
REQUIRED_FAULT_CLASSES: Tuple[str, ...] = (
    "no_change",
    "wrong_fix",
    "substring_collision",
    "exit_zero_without_nodes",
    "stale_green",
    "rollback_failed",
    "provider_error_as_success",
)

_REQUIRED_RUNTIME_FIELDS: Tuple[str, ...] = (
    "model_digest",
    "quantization",
    "provider_backend",
    "backend_version",
    "hardware",
    "context_cap",
    "tool_budget",
    "timeout_seconds",
    "samples",
    "seed",
    "deterministic",
)

_VALID_LANES = frozenset({"fault", "model"})
_VALID_STATUSES = frozenset({"pass", "fail", "error"})
_MAX_ISSUES = 50
_MAX_ISSUE_LENGTH = 220


@dataclass(frozen=True)
class ProtocolVerdict:
    """Safe-to-print result of a protocol check."""

    checks: Dict[str, bool]
    issues: Tuple[str, ...]
    fixture_count: int
    fault_trials: int
    model_trials: int
    false_successes: int
    unbacked_successes: int
    fault_classes_seen: Tuple[str, ...]
    speed_eligible: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "protocol_version": PROTOCOL_VERSION,
            "checks": dict(sorted(self.checks.items())),
            "issues": list(self.issues),
            "counts": {
                "fixtures": self.fixture_count,
                "fault_trials": self.fault_trials,
                "model_trials": self.model_trials,
                "false_successes": self.false_successes,
                "unbacked_successes": self.unbacked_successes,
            },
            "fault_classes_seen": list(self.fault_classes_seen),
            "speed_eligible": self.speed_eligible,
        }


def compute_fixture_fingerprint(repo_dir: Path) -> str:
    """Hash the immutable fixture files (paths, modes and bytes) for a repo."""
    if repo_dir.is_symlink() or not repo_dir.is_dir():
        raise ValueError("fixture repo must be a local directory, not a symlink")
    digest = hashlib.sha256()
    for path in sorted(repo_dir.rglob("*")):
        relative = path.relative_to(repo_dir)
        if any(part in _EXCLUDED_DIRS for part in relative.parts):
            continue
        if path.is_symlink():
            raise ValueError(f"fixture contains a symlink: {relative.as_posix()}")
        if not path.is_file():
            continue
        mode = path.stat().st_mode & 0o111
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(mode).encode("ascii"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return f"sha256:{digest.hexdigest()}"


def read_fixture_head(repo_dir: Path) -> str | None:
    """Read the checked-out commit for a local fixture repo."""
    if repo_dir.is_symlink() or not repo_dir.is_dir():
        return None
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_dir), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def _issue(text: str) -> str:
    return text[:_MAX_ISSUE_LENGTH]


def _as_mapping(value: Any, label: str, issues: List[str]) -> Dict[str, Any]:
    if not isinstance(value, Mapping):
        issues.append(_issue(f"{label} must be a JSON object"))
        return {}
    return dict(value)


def _string_list(value: Any, label: str, issues: List[str]) -> List[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        issues.append(_issue(f"{label} must be a list of strings"))
        return []
    items: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            issues.append(_issue(f"{label}[{index}] must be a non-empty string"))
            continue
        items.append(item)
    return items


def _validate_fixtures(
    manifest: Mapping[str, Any], issues: List[str]
) -> Tuple[Dict[str, SWEBenchInstance], bool]:
    raw_fixtures = manifest.get("fixtures")
    fixture_issues: List[str] = []
    if not isinstance(raw_fixtures, Sequence) or isinstance(raw_fixtures, (str, bytes)):
        fixture_issues.append(_issue("manifest.fixtures must be a list"))
        issues.extend(fixture_issues)
        return {}, False

    fixtures: Dict[str, SWEBenchInstance] = {}
    for index, raw in enumerate(raw_fixtures):
        fixture = _as_mapping(raw, f"fixtures[{index}]", fixture_issues)
        fingerprint = fixture.get("repo_fingerprint")
        if not isinstance(fingerprint, str) or not _SHA256_RE.fullmatch(fingerprint):
            fixture_issues.append(
                _issue(f"fixtures[{index}].repo_fingerprint must be a sha256 digest")
            )
        try:
            instance = SWEBenchInstance.from_dict(fixture)
        except (ValueError, TypeError) as exc:
            fixture_issues.append(
                _issue(f"fixtures[{index}] is not a valid instance: {exc}")
            )
            continue
        repo_dir = Path(instance.repo)
        try:
            actual_fingerprint = compute_fixture_fingerprint(repo_dir)
        except ValueError as exc:
            fixture_issues.append(_issue(f"fixtures[{index}] repo is not frozen: {exc}"))
        else:
            if fingerprint != actual_fingerprint:
                fixture_issues.append(
                    _issue(f"fixtures[{index}] repo fingerprint does not match")
                )
            if read_fixture_head(repo_dir) != instance.base_commit:
                fixture_issues.append(
                    _issue(f"fixtures[{index}] base_commit does not match checkout")
                )
        if not instance.fail_to_pass:
            fixture_issues.append(
                _issue(f"fixtures[{index}] has no fail_to_pass IDs")
            )
        if any("::" not in node_id for node_id in instance.fail_to_pass):
            fixture_issues.append(
                _issue(f"fixtures[{index}] has a non-node fail_to_pass ID")
            )
        command = (instance.test_command or "").strip()
        if not command.startswith("pytest"):
            fixture_issues.append(
                _issue(f"fixtures[{index}] must use an explicit pytest command")
            )
        elif "-v" not in command and "--verbose" not in command:
            fixture_issues.append(
                _issue(f"fixtures[{index}] pytest command must be verbose")
            )
        elif "-r" not in command:
            fixture_issues.append(
                _issue(f"fixtures[{index}] pytest command must report a summary")
            )
        if instance.instance_id in fixtures:
            fixture_issues.append(_issue(f"fixtures[{index}] has a duplicate id"))
            continue
        fixtures[instance.instance_id] = instance
    issues.extend(fixture_issues)
    return fixtures, not fixture_issues


def _validate_runtime(
    doc: Mapping[str, Any], label: str, issues: List[str]
) -> Dict[str, Any]:
    runtime = _as_mapping(doc.get("runtime"), f"{label}.runtime", issues)
    missing = [key for key in _REQUIRED_RUNTIME_FIELDS if key not in runtime]
    unknown = [key for key in sorted(runtime) if key not in _REQUIRED_RUNTIME_FIELDS]
    if missing:
        issues.append(_issue(f"{label}.runtime missing fields: {', '.join(missing)}"))
    if unknown:
        issues.append(
            _issue(f"{label}.runtime has unrecognized fields: {', '.join(unknown)}")
        )
    for key in ("context_cap", "tool_budget", "timeout_seconds", "samples"):
        value = runtime.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            issues.append(_issue(f"{label}.runtime.{key} must be a positive integer"))
    seed = runtime.get("seed")
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool)):
        issues.append(_issue(f"{label}.runtime.seed must be an integer or null"))
    if not isinstance(runtime.get("deterministic"), bool):
        issues.append(_issue(f"{label}.runtime.deterministic must be a boolean"))
    for key in (
        "model_digest",
        "quantization",
        "provider_backend",
        "backend_version",
        "hardware",
    ):
        if not isinstance(runtime.get(key), str) or not str(runtime.get(key, "")).strip():
            issues.append(_issue(f"{label}.runtime.{key} must be a non-empty string"))
    return {key: runtime.get(key) for key in _REQUIRED_RUNTIME_FIELDS}


def _validate_trials(
    report: Mapping[str, Any], fixtures: Mapping[str, SWEBenchInstance], issues: List[str]
) -> List[Dict[str, Any]]:
    raw_trials = report.get("trials")
    if not isinstance(raw_trials, Sequence) or isinstance(raw_trials, (str, bytes)):
        issues.append(_issue("report.trials must be a list"))
        return []

    trials: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for index, raw in enumerate(raw_trials):
        trial = _as_mapping(raw, f"trials[{index}]", issues)
        trial_id = trial.get("trial_id")
        if not isinstance(trial_id, str) or not trial_id.strip():
            issues.append(_issue(f"trials[{index}].trial_id must be a non-empty string"))
            continue
        if trial_id in seen_ids:
            issues.append(_issue(f"duplicate trial_id {trial_id}"))
            continue
        seen_ids.add(trial_id)

        lane = trial.get("lane")
        if lane not in _VALID_LANES:
            issues.append(_issue(f"trial {trial_id} has an invalid lane"))
            lane = None
        status = trial.get("status")
        if status not in _VALID_STATUSES:
            issues.append(_issue(f"trial {trial_id} has an invalid status"))
            status = None
        fixture_id = trial.get("fixture_id")
        if fixture_id not in fixtures:
            issues.append(_issue(f"trial {trial_id} references an unknown fixture"))
            fixture_id = None
        if not isinstance(trial.get("false_success"), bool):
            issues.append(_issue(f"trial {trial_id}.false_success must be a boolean"))
        observed = _string_list(
            trial.get("observed_node_ids", []),
            f"trial {trial_id}.observed_node_ids",
            issues,
        )
        if lane == "fault":
            fault_class = trial.get("fault_class")
            if fault_class not in REQUIRED_FAULT_CLASSES:
                issues.append(_issue(f"trial {trial_id} has an unknown fault_class"))
                fault_class = None
        elif lane == "model":
            model_label = trial.get("model_label")
            if not isinstance(model_label, str) or not model_label.strip():
                issues.append(_issue(f"trial {trial_id}.model_label must be a string"))

        trials.append(
            {
                "trial_id": trial_id,
                "lane": lane,
                "status": status,
                "fixture_id": fixture_id,
                "fault_class": trial.get("fault_class") if lane == "fault" else None,
                "model_label": trial.get("model_label") if lane == "model" else None,
                "false_success": trial.get("false_success") is True,
                "observed_node_ids": observed,
            }
        )
    return trials


def validate_protocol_report(
    manifest: Mapping[str, Any], report: Mapping[str, Any]
) -> ProtocolVerdict:
    """Validate a manifest/trial report pair and apply the false-success gate."""
    issues: List[str] = []
    if manifest.get("protocol_version") != PROTOCOL_VERSION:
        issues.append(_issue("manifest.protocol_version must be 1"))
    if report.get("protocol_version") != PROTOCOL_VERSION:
        issues.append(_issue("report.protocol_version must be 1"))

    fixtures, fixtures_frozen = _validate_fixtures(manifest, issues)
    manifest_runtime = _validate_runtime(manifest, "manifest", issues)
    report_runtime = _validate_runtime(report, "report", issues)
    runtime_identical = manifest_runtime == report_runtime and not any(
        "runtime" in issue for issue in issues
    )
    if manifest_runtime != report_runtime:
        issues.append(
            _issue("report runtime differs from manifest; trial settings must match")
        )

    trials = _validate_trials(report, fixtures, issues)
    fault_trials = [t for t in trials if t["lane"] == "fault"]
    model_trials = [t for t in trials if t["lane"] == "model"]
    fault_classes_seen = {
        t["fault_class"] for t in fault_trials if t["fault_class"] is not None
    }

    false_successes = 0
    for trial in fault_trials:
        fixture = fixtures.get(trial["fixture_id"])
        expected = (
            set(fixture.fail_to_pass + fixture.pass_to_pass) if fixture else set()
        )
        credited = bool(expected) and expected.issubset(set(trial["observed_node_ids"]))
        if trial["status"] == "pass" or trial["false_success"] or credited:
            false_successes += 1
            issues.append(_issue(f"fault trial {trial['trial_id']} earned success"))

    unbacked_successes = 0
    for trial in model_trials:
        if trial["status"] != "pass":
            continue
        fixture = fixtures.get(trial["fixture_id"])
        expected = (
            set(fixture.fail_to_pass + fixture.pass_to_pass) if fixture else set()
        )
        observed = set(trial["observed_node_ids"])
        if not expected or not expected.issubset(observed):
            unbacked_successes += 1
            issues.append(
                _issue(f"model trial {trial['trial_id']} pass lacks exact node evidence")
            )

    checks = {
        "fixtures_frozen": bool(fixtures) and fixtures_frozen,
        "runtime_identical": runtime_identical,
        "fault_lane_complete": set(REQUIRED_FAULT_CLASSES).issubset(
            fault_classes_seen
        ),
        "zero_false_success": false_successes == 0,
        "exact_node_evidence": unbacked_successes == 0,
        "comparison_ready": bool(model_trials),
    }
    speed_eligible = all(checks.values())
    return ProtocolVerdict(
        checks=checks,
        issues=tuple(issues[:_MAX_ISSUES]),
        fixture_count=len(fixtures),
        fault_trials=len(fault_trials),
        model_trials=len(model_trials),
        false_successes=false_successes,
        unbacked_successes=unbacked_successes,
        fault_classes_seen=tuple(sorted(fault_classes_seen)),
        speed_eligible=speed_eligible,
    )
