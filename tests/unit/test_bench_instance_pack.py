"""SM-2 pack invariants: the 20-task real-issues pack.

The ticket (docs/TASKLIST.md, SM-2) pins: 20 unique tasks, all verified,
a 12 development / 8 held_out split, at least 6 distinct projects with at
most 5 tasks per project in total, complete SHAs, the size mix of the 16
new tasks, a fixed recorded seed for the random assignment, and issue
texts that do not contain the fix.  The assignment below is the one the
recorded seed (20261231) produces — re-running the recorded draw over the
recorded pool must reproduce it exactly.
"""
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PACK = REPO_ROOT / "scripts" / "bench_real_issues_instances.json"

_SPLITS = {"development", "held_out"}
_SIZES = {"small", "medium", "large"}
_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_EXISTING_4 = {
    "pytest-4497-runxfail-crash",
    "pytest-15471-pytester-env",
    "click-3362-hyphen-wrap",
    "pytest-440-fixture-finalizer-capture",
}
# The seed-20261231 draw of the 16 new tasks (REPORT-SM2.md records the
# pool, the seed and the deal order; this is the assignment it produced).
_NEW_16 = {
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
_NEW_DEV = {
    "markdown-it-py-pr469-nonascii-whitespace",
    "pytest-pr14987-param-id-selection",
    "rich-pr3953-zwj-fix",
    "rich-pr3938-background-style",
    "tqdm-pr1767-disp-trim-paths",
    "packaging-pr1674-marker-pickle-extras",
    "werkzeug-pr3357-null-in-request-args",
    "packaging-pr1650-trailing-underscore",
}
_NEW_HELD = {
    "pytest-pr14931-shared-warning-tracebacks",
    "markdown-it-py-pr480-multiline-ref-title",
    "rich-pr3935-table-padding",
    "requests-pr7671-bytes-filename-guess",
    "click-pr3582-package-name-resolution",
    "werkzeug-pr3078-debugger-pin-init",
    "werkzeug-pr3129-bearer-trailing-whitespace",
    "rich-pr4006-grapheme-stuck",
}
_NEW_MIX = {"small": 6, "medium": 7, "large": 3}


def _load() -> list:
    data = json.loads(PACK.read_text(encoding="utf-8"))
    return data["instances"]


def test_twenty_unique_verified_instances():
    instances = _load()
    assert len(instances) == 20
    ids = [inst["id"] for inst in instances]
    assert len(set(ids)) == 20, "instance ids must be unique"
    for inst in instances:
        verified = inst.get("verified") or {}
        assert verified.get("status") == "verified", inst["id"]
        assert verified.get("f2p"), f"{inst['id']}: empty f2p"
        assert "2 passes" in verified.get("source", ""), (
            f"{inst['id']}: verified block does not record two passes"
        )


def test_split_is_12_development_8_held_out():
    instances = _load()
    by_id = {inst["id"]: inst for inst in instances}
    for inst in instances:
        assert inst.get("split") in _SPLITS, inst["id"]
    dev = [i for i, inst in by_id.items() if inst["split"] == "development"]
    held = [i for i, inst in by_id.items() if inst["split"] == "held_out"]
    assert len(dev) == 12 and len(held) == 8
    # the 4 studied tasks are development (the ticket's reason)
    assert _EXISTING_4 <= set(dev)
    # the 16 new tasks are exactly the recorded draw
    assert set(by_id) - _EXISTING_4 == _NEW_16
    assert {i for i in dev if i in _NEW_16} == _NEW_DEV
    assert {i for i in held if i in _NEW_16} == _NEW_HELD


def test_project_limits():
    instances = _load()
    projects = {}
    for inst in instances:
        project = inst["repo"].rsplit("/", 1)[-1].lower()
        projects[project] = projects.get(project, 0) + 1
    assert len(projects) >= 6, f"only {len(projects)} distinct projects"
    for project, count in projects.items():
        assert count <= 5, f"{project} has {count} tasks (cap 5)"


def test_shas_complete_and_ordered():
    for inst in _load():
        assert _SHA_RE.match(inst["base_sha"]), inst["id"]
        assert _SHA_RE.match(inst["merge_sha"]), inst["id"]
        assert inst["base_sha"] != inst["merge_sha"], inst["id"]
        assert isinstance(inst["issue"], int) and inst["issue"] > 0, inst["id"]
        assert isinstance(inst["pr"], int) and inst["pr"] > 0, inst["id"]


def test_size_mix_and_split_balance():
    instances = _load()
    by_id = {inst["id"]: inst for inst in instances}
    new = [by_id[i] for i in _NEW_16]
    for inst in instances:
        assert inst.get("size") in _SIZES, inst["id"]
    mix = {}
    for inst in new:
        mix[inst["size"]] = mix.get(inst["size"], 0) + 1
    assert mix == _NEW_MIX, f"new-task size mix {mix} != {_NEW_MIX}"
    # per-size balance across the splits: within 1 in each size class
    dev_counts = {s: sum(1 for i in new if i["size"] == s and i["split"] == "development")
                  for s in _SIZES}
    held_counts = {s: sum(1 for i in new if i["size"] == s and i["split"] == "held_out")
                   for s in _SIZES}
    for size in _SIZES:
        assert abs(dev_counts[size] - held_counts[size]) <= 1, size


def test_issue_texts_do_not_contain_the_fix():
    for inst in _load():
        body = inst["issue_body"]
        title = inst["issue_title"]
        assert title.strip(), inst["id"]
        assert body.strip(), inst["id"]
        # the vendored issue text is a bug report, never a patch
        for marker in ("@@ ", "diff --git", "--- a/", "+++ b/", "```diff"):
            assert marker not in body, f"{inst['id']}: issue body holds {marker!r}"
        assert len(body) <= 4000, f"{inst['id']}: issue body longer than the 4000 vendoring cap"


def test_dependency_versions_are_pinned():
    pin_re = re.compile(r"^[A-Za-z0-9_.-]+\[\[A-Za-z0-9,.-]+\]==[A-Za-z0-9_.-]+$"
                        r"|^[A-Za-z0-9_.-]+==[A-Za-z0-9_.-]+$")
    for inst in _load():
        for extra in inst.get("venv_extra_pkgs") or []:
            assert pin_re.match(extra), f"{inst['id']}: unpinned extra {extra!r}"
