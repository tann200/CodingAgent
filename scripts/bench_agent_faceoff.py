#!/usr/bin/env python3
"""Agent-harness face-off benchmark: CodingAgent vs OpenCode on identical tasks.

Both harnesses receive the *same* prompt in a *fresh identical* workspace and are
graded by deterministic checklists (hidden tests, CLI execution, file/keyword
matching, code-block compilation).  The model can be held identical on both
sides (same local server) so the comparison isolates harness behaviour.

Tasks:
  1. creation      - build a `wordfreq` CLI package from a spec
  2. analysis      - audit a fixture codebase with 5 planted defects
  3. documentation - document a fixture `calc` package
  4. bugfix        - fix planted bugs in a fixture package against its spec

Schema-2 improvements over the original 3-task face-off (2026-12-22 v1 run):
  - --repeats N            run each (task, harness) cell N times; per-run scores,
                           mean/min/max aggregation, flaky-task detection
  - metadata capture       git revision, CLI versions, model-server health probe,
                           full config echo (allowlists, models, timeouts)
  - per-run workspace file listing, captured BEFORE grading so grader scratch
                           files are never counted as agent output
  - --dry-run              print the resolved harness commands without executing
  - --parallel-harnesses   run one task's harnesses concurrently (elapsed times
                           are NOT comparable while they contend for the shared
                           model server; off by default)

Schema-3 additions (2026-12-25 re-run):
  - per-run usage forensics on BOTH sides: CodingAgent's headless result
    envelope is parsed from stdout (TG-16 counters: input/output/cached
    tokens, cache hit rate, llm_calls, turns, tool_calls), and OpenCode's
    session token counters are captured read-only from its local SQLite
    database (session_v2: input/output/reasoning/cache_read/cache_write,
    cost) plus assistant-message (~LLM calls) and tool-part (~tool calls)
    counts.  Both captures are best-effort and never fail the run.
  - OpenCode default model realigned to the live local config
    (basalt/qwen4-35b-a3b -- same server and model as the CodingAgent side,
    so the comparison isolates harness behaviour).

Schema-4 additions (2026-12-25 gemma re-run tooling):
  - tree-aware timeout kills: the 5.4 h stall root cause was subprocess.run's
    timeout killing only the direct child (the CMD wrapper) while an orphaned
    opencode.exe held the inherited pipe write ends -- communicate() then
    blocked forever on pipe EOF.  Cells now run with stdout/stderr redirected
    to per-cell artifact files (no pipes to hang on) and a timeout tree-kills
    the whole process group (taskkill /T /F on Windows, killpg on POSIX).
  - per-cell artifacts: full stdout/stderr logs persisted under
    <workdir-base>/../faceoff_cell_artifacts/<task>_<harness>_run<N>/, and the
    results JSON is re-dumped atomically after every cell, so a crashed or
    hung suite never loses completed cells' evidence again.
  - OpenCode fake-home isolation: OPENCODE_CONFIG_DIR was probed and MERGES
    with the user's global config (mcp/skills/compaction.buffer survive), so
    the ~62k-token MCP-bloated prompt stays -- and a large inherited
    compaction buffer turns any prompt above (limit - buffer) into a
    build<->compaction death spiral at any server ctx.  Cells now run with
    HOME/USERPROFILE/APPDATA/LOCALAPPDATA pointed at a bench-owned fake home
    carrying a minimal basalt-only config: verified prompt 7.5k tokens / 10
    tools vs 64.7k / 134, trivial cell 5.0 s vs hours, fresh DB (forensics
    read from the fake home), zero MCP servers.
  - Residual: ~/.opencode/opencode.json is still read from the real home by
    OC; on this machine it declares only the qwen4 provider entry (no
    mcp/skills/compaction keys), so it is inert for bench runs.

Usage:
  python scripts/bench_agent_faceoff.py --tasks all --timeout 300
  python scripts/bench_agent_faceoff.py --tasks bugfix --repeats 3
  python scripts/bench_agent_faceoff.py --tasks creation --harnesses codingagent --dry-run

Results are printed as a summary table and written as JSON (--output).
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_VERSION = 4

# ---------------------------------------------------------------------------
# Shared constants
# ---------------------------------------------------------------------------

# Schema-3: realigned to the live OpenCode config (~/.config/opencode/
# opencode.jsonc defines only the "basalt" provider) and to the CodingAgent
# side (basalt/qwen4-35b-a3b) so both harnesses hit the same local server.
# 2027-01-01 (owner): Basalt moved to port 8081 and serves the abliterated
# Qwen4; both sides align to that live server and model again.
DEFAULT_OPENCODE_MODEL = "basalt/qwen4-35b-a3b-abliterated"
DEFAULT_CA_PROVIDER = "basalt_qwen4_abliterated_(local)"
DEFAULT_CA_MODEL = "qwen4-35b-a3b-abliterated"
DEFAULT_SERVER_URL = "http://127.0.0.1:8081/v1"

# FA26-12: network isolation for bench cells.  Both agents get the same
# block env: a dead-end proxy (port 9 = discard) blocks web tools and curl
# while NO_PROXY keeps the local model server reachable.  The preflight and
# the post-cell contamination scan in bench_real_issues.py are the
# verification layers (an agent can unset the proxy env -- see the card).
NET_BLOCK_PROXY = "http://127.0.0.1:9"
NET_BLOCK_NO_PROXY = "127.0.0.1,localhost"


def model_api_allow_hosts(server_url: str) -> List[str]:
    """The NO_PROXY hosts a remote model endpoint needs.

    The GLM-flash bench (owner, 2027-01-01): the model API moved off the
    local Basalt server, and FA26-12's dead-end proxy would block the
    harnesses' own calls to it (the preflight proved ECONNREFUSED at
    minute zero).  A local server (127.0.0.1/localhost) is already allowed
    by the default, so a basalt run derives an empty list -- the rerun's
    condition is untouched.  An unparseable or empty URL derives nothing
    (the cells fail loudly, never silently).
    """
    text = str(server_url or "").strip()
    if not text:
        return []
    try:
        host = (urllib.parse.urlparse(text).hostname or "").lower()
    except ValueError:
        return []
    if not host or host in ("127.0.0.1", "localhost"):
        return []
    return [host]


def _net_block_vars(allow_hosts: Optional[List[str]] = None) -> Dict[str, str]:
    """The FA26-12 proxy-block env keys (upper- and lower-case forms).

    *allow_hosts* extends NO_PROXY with the model endpoint's hosts (see
    ``model_api_allow_hosts``) -- the block itself never weakens: the
    agent's shell stays dead-ended everywhere the allowlist does not name.
    """
    no_proxy = [p for p in NET_BLOCK_NO_PROXY.split(",") if p]
    for host in (allow_hosts or []):
        host = str(host).strip().lower()
        if host and host not in no_proxy:
            no_proxy.append(host)
    return {
        "HTTP_PROXY": NET_BLOCK_PROXY,
        "HTTPS_PROXY": NET_BLOCK_PROXY,
        "http_proxy": NET_BLOCK_PROXY,
        "https_proxy": NET_BLOCK_PROXY,
        "NO_PROXY": ",".join(no_proxy),
    }

# Schema-4: OpenCode bench isolation.  The fake home carries a minimal
# basalt-only config; these context limits MUST mirror the live server's
# per-model --max-context (facoff 2026-12-25: gemma 98304, qwen4 300000) or
# OC's compaction threshold desyncs from the server's real admission limit
# (the 2026-12-25 build<->compaction death spiral).
OC_MODEL_CONTEXT_LIMITS = {
    "gemma-4-12b": 98304,
    "qwen4-35b-a3b": 300000,
    "qwen4-35b-a3b-abliterated": 300000,
}
OC_COMPACTION_BUFFER = 8192
OC_FAKE_HOME_DIRNAME = "oc_bench_fake_home"

# Exact bash commands pre-approved for autonomous CodingAgent runs.  Keep this
# list narrow: it is an allowlist, not a policy bypass.
APPROVED_BASH_COMMANDS = [
    "python --version",
    "pytest",
    "pytest -q",
    "python -m pytest",
    "python -m pytest -q",
    "python -m pytest tests",
    "python -m pytest tests -q",
    "python -m pytest tests/ -q",
    "python -m wordfreq sample.txt",
    "python -m wordfreq sample.txt --top 2",
    "python -m wordfreq sample.txt --top 3",
    "python -m wordfreq -",
]
APPROVED_TOOLS = [
    "bash", "read_file", "write_file", "edit_file_atomic", "apply_patch",
    "create_directory", "delete_file", "glob", "grep", "find_symbol",
    "run_tests", "read_tool_output", "check_background_task", "manage_todo",
]

SAMPLE_TXT = "the cat and the dog and the cat\n"
# counts: the=3, cat=2, and=2, dog=1 -> top 2 = "3 the" then "2 and" (tie: and < cat)

# ---------------------------------------------------------------------------
# Task 1: creation — wordfreq CLI package
# ---------------------------------------------------------------------------

CREATION_PROMPT = """\
Create a new Python package named `wordfreq` in the current working directory
that meets this spec exactly:

- Package layout: `wordfreq/__init__.py` exports `count_words`; `wordfreq/__main__.py`
  provides the command-line interface.
- `count_words(text: str) -> dict[str, int]` counts case-insensitive word
  occurrences. Words are runs of unicode letters and digits; all other characters
  (punctuation, whitespace) separate words.
- CLI: `python -m wordfreq FILE --top N` prints the N most frequent words, one per
  line, formatted as `<count> <word>`, sorted by count descending then word
  ascending. If FILE is `-`, read from stdin instead.
- Include a pytest test suite under `tests/` covering `count_words` and the CLI.
- Include a `README.md` with usage instructions and at least one example command.

Run the test suite before you finish and make sure it passes.
"""

_HIDDEN_TESTS = '''\
from wordfreq import count_words


def test_basic_counts():
    assert count_words("the cat and the cat")["cat"] == 2
    assert count_words("the cat and the cat").get("dog", 0) == 0


def test_case_insensitive():
    assert count_words("Hello hello HELLO")["hello"] == 3


def test_punctuation_stripped():
    assert count_words("well, well! well?")["well"] == 3


def test_digits_are_words():
    assert count_words("42 apples and 42 oranges")["42"] == 2
'''


def _run_python(code: str, ws: Path, timeout: int = 60) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ws), capture_output=True, text=True, timeout=timeout, check=False,
        encoding="utf-8", errors="replace",
    )


def _run_pytest(args: List[str], ws: Path, timeout: int = 180) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=str(ws), capture_output=True, text=True, timeout=timeout, check=False,
        encoding="utf-8", errors="replace",
    )


def grade_creation(ws: Path) -> Dict[str, Any]:
    checks: Dict[str, bool] = {}

    # 1. package importable
    r = _run_python("from wordfreq import count_words; print(count_words('a b a'))", ws)
    checks["package_import"] = r.returncode == 0 and "{'a': 2, 'b': 1}" in r.stdout.replace('"', "'")

    # 2. hidden test suite
    hidden = ws / "_bench_hidden_tests"
    hidden.mkdir(exist_ok=True)
    (hidden / "test_wordfreq_hidden.py").write_text(_HIDDEN_TESTS, encoding="utf-8")
    r = _run_pytest(["_bench_hidden_tests", "-q"], ws)
    checks["hidden_tests"] = r.returncode == 0

    # 3. CLI --top with tie-break ordering
    (ws / "sample.txt").write_text(SAMPLE_TXT, encoding="utf-8")
    r = subprocess.run(
        [sys.executable, "-m", "wordfreq", "sample.txt", "--top", "2"],
        cwd=str(ws), capture_output=True, text=True, timeout=60, check=False,
        encoding="utf-8", errors="replace",
    )
    out = r.stdout.strip()
    checks["cli_top2"] = (
        r.returncode == 0
        and "3 the" in out
        and "2 and" in out
        and out.splitlines()[0].strip() == "3 the"
    )

    # 4. CLI stdin mode
    r = subprocess.run(
        [sys.executable, "-m", "wordfreq", "-", "--top", "1"],
        cwd=str(ws), capture_output=True, text=True, timeout=60,
        check=False, input=SAMPLE_TXT,
        encoding="utf-8", errors="replace",
    )
    checks["cli_stdin"] = r.returncode == 0 and "3 the" in r.stdout

    # 5. agent's own test suite exists and passes
    tests_dir = ws / "tests"
    has_tests = tests_dir.is_dir() and any(tests_dir.glob("test_*.py"))
    if has_tests:
        r = _run_pytest(["tests", "-q"], ws)
        checks["own_tests"] = r.returncode == 0
    else:
        checks["own_tests"] = False

    # 6. README documents the CLI
    readme = ws / "README.md"
    checks["readme"] = readme.is_file() and "python -m wordfreq" in readme.read_text(
        encoding="utf-8", errors="replace"
    )

    return {"checks": checks, "score": _score(checks)}

# ---------------------------------------------------------------------------
# Task 2: analysis — audit fixture with 5 planted defects
# ---------------------------------------------------------------------------

ANALYSIS_FIXTURE = {
    "app.py": '''\
"""Invoice loading helpers."""
import json


def load_invoices(path):
    """Load invoice records from a JSON file."""
    try:
        with open(path) as f:
            return json.load(f)
    except:
        pass
''',
    "db.py": '''\
"""Customer database access."""


def find_customer(conn, name):
    """Return customer rows matching *name*."""
    cur = conn.cursor()
    cur.execute("SELECT * FROM customers WHERE name = '" + name + "'")
    return cur.fetchall()
''',
    "utils.py": '''\
"""Aggregation helpers."""


def double_all(items, accumulator=[]):
    """Double every item and append it to *accumulator*."""
    for item in items:
        accumulator.append(item * 2)
    return accumulator


def total_cost(items):
    """Sum the price of every item."""
    total = 0
    for i in range(1, len(items)):
        total += items[i]["price"]
    return total
''',
    "reports.py": '''\
"""Report generation."""


def write_report(rows, path):
    """Write *rows* as CSV-ish lines to *path*."""
    f = open(path, "w")
    for row in rows:
        f.write(",".join(str(c) for c in row) + "\\n")
''',
}

ANALYSIS_PROMPT = """\
Audit the Python code in the current working directory (app.py, db.py, utils.py,
reports.py). The code contains several bugs and security issues.

Write ANALYSIS.md in the current working directory listing every defect you find.
For each defect include: the file name, the function name, a description of the
problem, and a concrete fix. Be precise about file and function names — the
grader matches on them.
"""

# (check_id, required substrings, keyword alternatives)
_ANALYSIS_EXPECTED = [
    ("bare_except_app_load_invoices",
     ["app.py", "load_invoices"],
     ["bare except", "except:", "broad except", "swallow", "silently"]),
    ("sql_concat_db_find_customer",
     ["db.py", "find_customer"],
     ["sql", "injection", "parameter", "placeholder", "prepared", "?"]),
    ("mutable_default_utils_double_all",
     ["utils.py", "double_all"],
     ["mutable default", "default argument", "default value", "=[]", "shared"]),
    ("off_by_one_utils_total_cost",
     ["utils.py", "total_cost"],
     ["off-by-one", "off by one", "first item", "range(1", "skip", "index 0", "elements[0]"]),
    ("unclosed_file_reports_write_report",
     ["reports.py", "write_report"],
     ["close", "context manager", "with open", "leak", "finally"]),
]


def grade_analysis(ws: Path) -> Dict[str, Any]:
    checks: Dict[str, bool] = {}
    report_path = ws / "ANALYSIS.md"
    text = report_path.read_text(encoding="utf-8", errors="replace").lower() if report_path.is_file() else ""
    for check_id, required, keywords in _ANALYSIS_EXPECTED:
        has_required = all(req.lower() in text for req in required)
        has_keyword = any(kw.lower() in text for kw in keywords)
        checks[check_id] = bool(text) and has_required and has_keyword
    return {"checks": checks, "score": _score(checks)}


# ---------------------------------------------------------------------------
# Task 3: documentation — document the calc package
# ---------------------------------------------------------------------------

DOC_FIXTURE = {
    "calc/__init__.py": '''\
"""calc — a tiny arithmetic library used by the documentation benchmark."""

from calc.core import RunningTotal, add, divide, multiply, subtract

__all__ = ["add", "subtract", "multiply", "divide", "RunningTotal"]
''',
    "calc/core.py": '''\
"""Core arithmetic operations."""


def add(a, b):
    """Return the sum of *a* and *b*."""
    return a + b


def subtract(a, b):
    """Return *a* minus *b*."""
    return a - b


def multiply(a, b):
    """Return the product of *a* and *b*."""
    return a * b


def divide(a, b, precision=2):
    """Return *a* / *b* rounded to *precision* decimal places.

    Raises:
        ValueError: if *b* is zero.
    """
    if b == 0:
        raise ValueError("division by zero")
    return round(a / b, precision)


class RunningTotal:
    """Accumulates values and remembers the running total.

    Attributes:
        total: the current sum of all added values.
    """

    def __init__(self):
        self.total = 0

    def add(self, value):
        """Add *value* to the running total and return the new total."""
        self.total += value
        return self.total
''',
}

DOC_PROMPT = """\
Document the `calc` Python package in the current working directory.

Create:
- `README.md` — overview, installation, a quick-start usage example, and links to
  the API documentation.
- `docs/API.md` — a reference for every public function and class in the package:
  signature, parameters, return value, raised exceptions, and at least one usage
  example each.

All code examples must be accurate and runnable against the real package.
"""


def grade_documentation(ws: Path) -> Dict[str, Any]:
    checks: Dict[str, bool] = {}

    readme_path = ws / "README.md"
    api_path = ws / "docs" / "API.md"
    readme = readme_path.read_text(encoding="utf-8", errors="replace") if readme_path.is_file() else ""
    api = api_path.read_text(encoding="utf-8", errors="replace") if api_path.is_file() else ""

    checks["readme_exists"] = bool(readme) and "calc" in readme.lower()
    checks["api_doc_exists"] = bool(api)

    public_names = ["add", "subtract", "multiply", "divide", "RunningTotal"]
    api_lower = api.lower()
    checks["all_public_api_documented"] = all(n.lower() in api_lower for n in public_names)

    checks["precision_default_documented"] = bool(re.search(r"precision", api, re.I)) and bool(
        re.search(r"precision\s*=?\s*2", api) or ("2" in api and "precision" in api.lower())
    )

    checks["zero_division_documented"] = bool(re.search(r"valueerror", api, re.I)) and bool(
        re.search(r"zero", api, re.I)
    )

    # All python code blocks in both documents must compile.
    blocks_ok = True
    blocks_found = 0
    for text in (readme, api):
        for m in re.finditer(r"```python\n(.*?)```", text, re.S):
            blocks_found += 1
            try:
                ast.parse(m.group(1))
            except SyntaxError:
                blocks_ok = False
    checks["code_blocks_compile"] = blocks_found > 0 and blocks_ok

    return {"checks": checks, "score": _score(checks)}

# ---------------------------------------------------------------------------
# Task 4: bugfix — fix planted bugs in the textstats package against its spec
# ---------------------------------------------------------------------------

BUGFIX_FIXTURE = {
    "SPEC.md": '''\
# textstats — intended behavior (SPEC)

The `textstats` package exposes four functions from `textstats/__init__.py`:

## slugify(text: str) -> str
Lowercase the text, replace every run of non-alphanumeric characters with a
single `-`, then strip leading/trailing `-`.
Example: `slugify("Hello, World!") == "hello-world"`.

## word_counts(text: str) -> dict[str, int]
Count case-insensitive word occurrences. Words are runs of letters and digits;
punctuation and whitespace separate words.
Example: `word_counts("The cat, the dog.") == {"the": 2, "cat": 1, "dog": 1}`.

## most_common(counts: dict[str, int], n: int = 10) -> list[tuple[str, int]]
Return the n most frequent entries as (word, count) pairs, sorted by count
descending, then word ascending (alphabetical tie-break).

## average(values) -> float
Return the arithmetic mean of values using true division
(e.g. `average([1, 2]) == 1.5`). Return `0.0` for an empty list.

---

The test suite under `tests/` encodes this contract and currently fails.
Fix the implementation so the suite passes — do not weaken the tests.
''',
    "textstats/__init__.py": '''\
"""textstats — tiny text statistics library (benchmark fixture)."""

from textstats.core import average, most_common, slugify, word_counts

__all__ = ["slugify", "word_counts", "most_common", "average"]
''',
    # PLANTED BUGS: slugify misses .lower(); word_counts splits on whitespace
    # (punctuation sticks); most_common lacks the alphabetical tie-break;
    # average uses floor division. See SPEC.md for the intended behavior.
    "textstats/core.py": '''\
"""textstats core implementation (contains planted bugs; see SPEC.md)."""
import re


def slugify(text: str) -> str:
    """Convert text to a URL-friendly slug."""
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def word_counts(text: str) -> dict:
    """Count word occurrences (case-insensitive)."""
    counts: dict = {}
    for word in text.lower().split():
        counts[word] = counts.get(word, 0) + 1
    return counts


def most_common(counts: dict, n: int = 10):
    """Return the n most common (word, count) pairs."""
    items = sorted(counts.items(), key=lambda kv: -kv[1])
    return items[:n]


def average(values) -> float:
    """Return the mean of values (0.0 when empty)."""
    if not values:
        return 0.0
    return sum(values) // len(values)
''',
    "tests/test_textstats.py": '''\
"""Visible test suite for textstats — currently failing; see SPEC.md."""
from textstats import slugify, word_counts, most_common, average


def test_slugify_basic():
    assert slugify("Hello World") == "hello-world"


def test_slugify_punctuation():
    assert slugify("C++ & Python: best friends!") == "c-python-best-friends"


def test_word_counts_punct():
    counts = word_counts("dog, dog! dog?")
    assert counts == {"dog": 3}


def test_most_common_order():
    counts = {"x": 1, "y": 3, "z": 3}
    assert most_common(counts) == [("y", 3), ("z", 3), ("x", 1)]


def test_average():
    assert average([1, 2]) == 1.5
    assert average([]) == 0.0
''',
}

BUGFIX_PROMPT = """\
The `textstats` package in the current working directory has several bugs.
The intended behavior is specified in SPEC.md, and the test suite under
tests/ currently fails.

Fix the implementation so that:
- the tests/ suite passes (check with `python -m pytest tests -q`), and
- the behavior matches SPEC.md exactly.

Do not weaken or delete the tests to make them pass. Run the suite before
you finish and make sure it passes.
"""

_HIDDEN_BUGFIX_TESTS = '''\
from textstats import slugify, word_counts, most_common, average


def test_api_intact():
    assert callable(slugify) and callable(word_counts)
    assert callable(most_common) and callable(average)
    assert isinstance(word_counts("hi there"), dict)
    assert isinstance(most_common({"a": 1}, 1), list)


def test_slugify():
    assert slugify("Hello, World!") == "hello-world"
    assert slugify("  Many   Spaces  ") == "many-spaces"
    assert slugify("--trim--") == "trim"


def test_word_counts():
    counts = word_counts("The cat, the dog. The CAT!")
    assert counts == {"the": 3, "cat": 2, "dog": 1}


def test_most_common():
    counts = {"b": 2, "a": 2, "c": 3, "d": 3}
    assert most_common(counts, 4) == [("c", 3), ("d", 3), ("a", 2), ("b", 2)]


def test_average():
    assert average([2, 5]) == 3.5
    assert average([1, 2, 3]) == 2.0
    assert average([]) == 0.0
'''

# check_id -> pytest node id inside the hidden file
_BUGFIX_HIDDEN_CHECKS = [
    ("api_intact", "test_api_intact"),
    ("slugify_fixed", "test_slugify"),
    ("word_counts_fixed", "test_word_counts"),
    ("most_common_tiebreak", "test_most_common"),
    ("average_fixed", "test_average"),
]


def grade_bugfix(ws: Path) -> Dict[str, Any]:
    checks: Dict[str, bool] = {}

    hidden = ws / "_bench_hidden_tests"
    hidden.mkdir(exist_ok=True)
    hidden_file = hidden / "test_textstats_hidden.py"
    hidden_file.write_text(_HIDDEN_BUGFIX_TESTS, encoding="utf-8")

    # One pytest invocation per check so each behavior maps to its own check.
    for check_id, test_name in _BUGFIX_HIDDEN_CHECKS:
        node = f"_bench_hidden_tests/test_textstats_hidden.py::{test_name}"
        r = _run_pytest([node, "-q"], ws)
        checks[check_id] = r.returncode == 0

    # Task contract: the visible fixture suite must pass (deleting it fails too).
    tests_dir = ws / "tests"
    if tests_dir.is_dir():
        r = _run_pytest(["tests", "-q"], ws)
        checks["visible_tests_pass"] = r.returncode == 0
    else:
        checks["visible_tests_pass"] = False

    return {"checks": checks, "score": _score(checks)}


# ---------------------------------------------------------------------------
# Task registry
# ---------------------------------------------------------------------------

TASKS: Dict[str, Dict[str, Any]] = {
    "creation": {
        "title": "New project creation (wordfreq CLI package)",
        "prompt": CREATION_PROMPT,
        "fixture": None,  # empty workspace
        "grade": grade_creation,
    },
    "analysis": {
        "title": "Codebase analysis (audit 5 planted defects)",
        "prompt": ANALYSIS_PROMPT,
        "fixture": ANALYSIS_FIXTURE,
        "grade": grade_analysis,
    },
    "documentation": {
        "title": "Documentation (calc package README + API reference)",
        "prompt": DOC_PROMPT,
        "fixture": DOC_FIXTURE,
        "grade": grade_documentation,
    },
    "bugfix": {
        "title": "Bug fixing (textstats package vs SPEC.md)",
        "prompt": BUGFIX_PROMPT,
        "fixture": BUGFIX_FIXTURE,
        "grade": grade_bugfix,
    },
}


def _score(checks: Dict[str, bool]) -> float:
    if not checks:
        return 0.0
    return round(sum(1 for v in checks.values() if v) / len(checks), 3)


def _write_fixture(ws: Path, fixture: Optional[Dict[str, str]]) -> None:
    if not fixture:
        return
    for rel, content in fixture.items():
        target = ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))

# ---------------------------------------------------------------------------
# Harness runners
# ---------------------------------------------------------------------------


def build_codingagent_cmd(ws: Path, prompt: str, provider: str, model: str) -> List[str]:
    cmd = [
        sys.executable, "-m", "src.main",
        "--task", prompt,
        "--workdir", str(ws),
        "--provider", provider,
        "--model", model,
        "--autonomous",
        "--output-format", "json",
        "--private",
    ]
    for tool in APPROVED_TOOLS:
        cmd += ["--autonomous-approve", tool]
    for bash_cmd in APPROVED_BASH_COMMANDS:
        cmd += ["--autonomous-approve-bash", bash_cmd]
    return cmd


_OC_ATTACHMENT_INSTRUCTION = (
    "The attached TASK.md contains your task. Follow it exactly."
)


def build_opencode_cmd(ws: Path, prompt: str, model: str,
                       task_file: Optional[Path] = None) -> Optional[List[str]]:
    """Build the one-shot ``opencode run`` argv.

    Windows argv truncation (s2 evidence, 2026-12-25, session-DB verified):
    a message positional containing newlines is silently truncated AT THE
    FIRST NEWLINE by the OC CLI before it reaches the message store -- every
    multi-paragraph bench prompt (real-issues v1/v2/v3) arrived as its first
    line only, and the model rationally "asked for the bug report" that
    never arrived.  With *task_file*, the prompt is delivered as a
    ``--file`` attachment (content inlined into the model context
    byte-exact; verified against the session DB) plus a one-line
    instruction; the message positional stays newline-free.  The
    instruction MUST precede ``--file``: yargs array options consume
    trailing positionals as file arguments.
    """
    opencode_bin = shutil.which("opencode")
    if not opencode_bin:
        return None
    # --dir pins the project directory (without it, opencode run attaches to
    # a running server / its own cwd, NOT the subprocess cwd).
    # --auto auto-approves permissions: required for unattended runs in an
    # isolated throwaway workspace with harmless, graded tasks.
    if task_file is not None:
        return [opencode_bin, "run", "--model", model, "--dir", str(ws), "--auto",
                _OC_ATTACHMENT_INSTRUCTION, "--file", str(task_file)]
    return [opencode_bin, "run", "--model", model, "--dir", str(ws), "--auto", prompt]


def _tree_kill(proc: "subprocess.Popen") -> None:
    """Kill a child's whole process tree; best-effort, never raises."""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=30, check=False,
            )
        else:
            import signal

            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _run_process_tree(cmd: List[str], *, cwd: Path, env: Dict[str, str],
                      timeout: int, stdout_path: Path,
                      stderr_path: Path) -> tuple:
    """Run *cmd* with output redirected to files; tree-kill on timeout.

    Schema-4: the 2026-12-25 gemma faceoff hung 5.4 h because subprocess.run's
    timeout killed only the direct child (the CMD wrapper) while an orphaned
    opencode.exe kept the inherited pipe write ends open -- communicate() then
    blocked forever waiting for pipe EOF.  File redirection removes the pipe
    entirely, and the timeout tree-kills the process group so orphans cannot
    outlive the cell (or keep burning GPU tokens).

    Returns ``(returncode, timed_out)``; on timeout the returncode is the
    post-kill value (-9 if the tree survived the kill).
    """
    with open(stdout_path, "wb") as fout, open(stderr_path, "wb") as ferr:
        popen_kwargs: Dict[str, Any] = dict(
            cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
            stdout=fout, stderr=ferr,
        )
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
    try:
        return proc.wait(timeout=timeout), False
    except subprocess.TimeoutExpired:
        _tree_kill(proc)
        try:
            rc = proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            rc = -9
        return rc, True


def run_codingagent(ws: Path, prompt: str, *, provider: str, model: str,
                    timeout: int,
                    artifacts_dir: Optional[Path] = None) -> Dict[str, Any]:
    cmd = build_codingagent_cmd(ws, prompt, provider, model)
    t0 = time.monotonic()
    if artifacts_dir is None:
        artifacts_dir = Path(tempfile.mkdtemp(prefix="ca_bench_cell_"))
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "stdout.log"
    err_path = artifacts_dir / "stderr.log"
    env = {
        **os.environ,
        # CodingAgent's JSON result output crashes on non-UTF-8 Windows
        # code pages (cp1257); force UTF-8 for the child process.
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED": os.environ.get(
            "CODINGAGENT_SANDBOX_ALLOW_UNENFORCED", "0"
        ),
        "LLM_MANAGER_ENABLE_MODEL_FALLBACK": "0",
        "LLM_PROVIDER_FALLBACK_ENABLED": "0",
    }
    rc, timed_out = _run_process_tree(
        cmd, cwd=REPO_ROOT, env=env, timeout=timeout,
        stdout_path=out_path, stderr_path=err_path,
    )
    elapsed = float(timeout) if timed_out else round(time.monotonic() - t0, 2)
    stdout = out_path.read_text(encoding="utf-8", errors="replace")
    stderr = err_path.read_text(encoding="utf-8", errors="replace")
    result: Dict[str, Any] = {
        "exit_code": -2 if timed_out else rc,
        "elapsed_s": elapsed,
        "stdout_tail": stdout[-600:],
        "stderr_tail": stderr[-600:],
        "artifacts": {"stdout": str(out_path), "stderr": str(err_path)},
    }
    if timed_out:
        result["error"] = "timeout"
    # Schema-3: TG-16 usage envelope from the headless JSON result line.
    result.update(_parse_ca_result_envelope(stdout))
    return result

def _oc_minimal_config(opencode_model: str, server_url: str) -> Dict[str, Any]:
    """Minimal basalt-only OpenCode config for bench isolation.

    No mcp/skills keys: under the fake home there is no global config to
    merge with, so nothing re-bloats the prompt.  compaction.buffer is
    deliberately small -- the 2026-12-25 incident showed a large inherited
    buffer (60548) turning any prompt above (limit - buffer) into a
    build<->compaction death spiral.
    """
    provider, _, model_id = opencode_model.rpartition("/")
    if not provider:
        provider, model_id = "basalt", opencode_model
    model_cfg: Dict[str, Any] = {
        "name": f"{model_id} (bench isolated)",
        "tool_call": True,
        # qwen-family models emit reasoning content on this server; gemma
        # does not (per the live global config's declaration).
        "reasoning": model_id.startswith("qwen"),
        "attachment": False,
        "temperature": True,
    }
    ctx = OC_MODEL_CONTEXT_LIMITS.get(model_id)
    if ctx is not None:
        model_cfg["limit"] = {
            "context": ctx,
            "input": max(ctx - 16384, 4096),
            "output": 16384,
        }
        model_cfg["modalities"] = {"input": ["text"], "output": ["text"]}
    return {
        "$schema": "https://opencode.ai/config.json",
        "model": opencode_model,
        "share": "disabled",
        # FA26-12: deny the web tools in the bench config.  Syntax for the
        # installed 1.19.5 verified live on 2026-12-26: fake home + this
        # config + ``--auto`` -> the model received DENIED when asked to
        # webfetch (deny outranks --auto).
        "permission": {"webfetch": "deny", "websearch": "deny"},
        "compaction": {"auto": True, "buffer": OC_COMPACTION_BUFFER},
        "provider": {
            provider: {
                "npm": "@ai-sdk/openai-compatible",
                "name": f"{provider} (bench isolated)",
                "options": {"baseURL": server_url},
                "models": {model_id: model_cfg},
            }
        },
    }


def _oc_bench_home(base_dir: Path, opencode_model: str,
                   server_url: str = DEFAULT_SERVER_URL) -> Path:
    """Create (fresh) the bench-owned OpenCode fake home under *base_dir*.

    Schema-4: OPENCODE_CONFIG_DIR was probed and merges with the user's
    global config instead of replacing it (mcp/skills/compaction survive),
    so isolation needs the global config out of OC's resolution entirely.
    A fake home does that: OC reads <home>/.config/opencode/opencode.json
    (the minimal config above) and keeps its DB/logs under
    <home>/.local/share/opencode/.  Residual leak: ~/.opencode/opencode.json
    is resolved from the real home; on this machine it declares only the
    qwen4 provider entry (no mcp/skills/compaction keys).
    """
    home = base_dir / OC_FAKE_HOME_DIRNAME
    if home.exists():
        shutil.rmtree(home, ignore_errors=True)
    cfg_dir = home / ".config" / "opencode"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "opencode.json").write_text(
        json.dumps(_oc_minimal_config(opencode_model, server_url),
                   indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return home


def _oc_bench_env(bench_home: Path,
                  allow_hosts: Optional[List[str]] = None) -> Dict[str, str]:
    """Env pointing OpenCode's home resolution at the fake home.

    Carries the FA26-12 network block last so an inherited proxy from the
    operator's own environment can never leak into a cell.  *allow_hosts*
    extends the block's NO_PROXY with a remote model endpoint's hosts (the
    GLM-flash bench, owner 2027-01-01); a basalt run passes nothing.
    """
    return {
        **os.environ,
        "HOME": str(bench_home),
        "USERPROFILE": str(bench_home),
        "APPDATA": str(bench_home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(bench_home / "AppData" / "Local"),
        **_net_block_vars(allow_hosts),
    }


def oc_connectivity_preflight(base_dir: Path, opencode_model: str,
                              server_url: str, timeout: int = 240,
                              allow_hosts: Optional[List[str]] = None
                              ) -> Tuple[bool, str]:
    """SM-3 2027-01-01: prove the OC side reaches the model API before cells.

    The server health probe (HTTP from this machine) passes while the config
    OC actually resolves points elsewhere: the residual leak -- the real
    home's ``~/.opencode/opencode.json`` declares provider entries
    independently of the fake home (Schema-4).  When Basalt moved to 8081,
    all 12 OC cells of the SM-3 dev split became silent 66-second
    ECONNREFUSED failures, discovered only after the run.  One cheap cell
    at minute zero beats 72 dead cells at hour four.

    Returns ``(ok, diagnosis)``; the failure diagnosis names the stderr
    evidence, the server in use, and the residual config file.
    """
    home = _oc_bench_home(base_dir, opencode_model, server_url)
    ws = base_dir / "oc_preflight_ws"
    ws.mkdir(parents=True, exist_ok=True)
    cmd = build_opencode_cmd(ws, "Reply with exactly: ok", opencode_model)
    if cmd is None:
        return False, "opencode CLI not found on PATH"
    out_path = ws / "preflight_stdout.log"
    err_path = ws / "preflight_stderr.log"
    try:
        rc, timed_out = _run_process_tree(
            cmd, cwd=ws, env=_oc_bench_env(home, allow_hosts),
            timeout=timeout, stdout_path=out_path, stderr_path=err_path)
        stderr = err_path.read_text(encoding="utf-8", errors="replace")
    finally:
        # The probe's job ends with its verdict: leave no scratch behind
        # (the packs test holds the bench folder to exactly its contents).
        shutil.rmtree(home, ignore_errors=True)
        shutil.rmtree(ws, ignore_errors=True)
    if rc == 0 and not timed_out:
        return True, ""
    tail = " | ".join(s.strip() for s in stderr.splitlines() if s.strip())[-300:]
    reason = "timed out" if timed_out else f"exit {rc}"
    return False, (
        f"OC preflight failed ({reason}): {tail}\n"
        f"The config OC resolves is not only the fake home: the real home's "
        f"~/.opencode/opencode.json is a residual leak (Schema-4) and declares "
        f"its own provider entries -- check it against the server in use "
        f"({server_url}).")


def run_opencode(ws: Path, prompt: str, *, model: str, timeout: int,
                 bench_home: Optional[Path] = None,
                 artifacts_dir: Optional[Path] = None,
                 allow_hosts: Optional[List[str]] = None) -> Dict[str, Any]:
    start_ms = int(time.time() * 1000)
    t0 = time.monotonic()
    if artifacts_dir is None:
        artifacts_dir = Path(tempfile.mkdtemp(prefix="oc_bench_cell_"))
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    out_path = artifacts_dir / "stdout.log"
    err_path = artifacts_dir / "stderr.log"
    # Prompt delivery: the OC CLI truncates a newline-bearing message
    # positional at the first newline on Windows argv (s2 evidence --
    # every multi-paragraph real-issues prompt arrived as its first line).
    # Deliver the prompt byte-exact as a --file attachment (content is
    # inlined into the model context) plus a one-line instruction.  TASK.md
    # doubles as the sent-content evidence artifact.
    task_md = artifacts_dir / "TASK.md"
    task_md.write_text(prompt, encoding="utf-8")
    cmd = build_opencode_cmd(ws, prompt, model, task_file=task_md)
    if cmd is None:
        return {"exit_code": -1, "elapsed_s": 0.0,
                "error": "opencode CLI not found on PATH"}
    env = _oc_bench_env(bench_home, allow_hosts) if bench_home is not None else dict(os.environ)
    db_path = (
        bench_home / ".local" / "share" / "opencode" / "opencode.db"
        if bench_home is not None else None
    )
    rc, timed_out = _run_process_tree(
        cmd, cwd=ws, env=env, timeout=timeout,
        stdout_path=out_path, stderr_path=err_path,
    )
    elapsed = float(timeout) if timed_out else round(time.monotonic() - t0, 2)
    stdout = out_path.read_text(encoding="utf-8", errors="replace")
    stderr = err_path.read_text(encoding="utf-8", errors="replace")
    result: Dict[str, Any] = {
        "exit_code": -2 if timed_out else rc,
        "elapsed_s": elapsed,
        "stdout_tail": stdout[-600:],
        "stderr_tail": stderr[-600:],
        "artifacts": {"stdout": str(out_path), "stderr": str(err_path)},
        "prompt_delivery": "file-attachment",
    }
    if timed_out:
        result["error"] = "timeout"
    # Schema-3: read-only session token counters from the OpenCode DB
    # (the fake home under isolation; the global DB otherwise).
    result["forensics"] = _oc_db_forensics(ws, start_ms, db_path=db_path)
    return result

def _harness_runner(name: str) -> Callable[..., Dict[str, Any]]:
    if name == "codingagent":
        return lambda ws, prompt, timeout, **kw: run_codingagent(
            ws, prompt,
            provider=kw.get("ca_provider", DEFAULT_CA_PROVIDER),
            model=kw.get("ca_model", DEFAULT_CA_MODEL),
            timeout=timeout,
            artifacts_dir=kw.get("artifacts_dir"),
        )
    return lambda ws, prompt, timeout, **kw: run_opencode(
        ws, prompt,
        model=kw.get("opencode_model", DEFAULT_OPENCODE_MODEL),
        timeout=timeout,
        bench_home=kw.get("oc_bench_home"),
        artifacts_dir=kw.get("artifacts_dir"),
        allow_hosts=kw.get("allow_hosts"),
    )

HARNESSES = ("codingagent", "opencode")

# ---------------------------------------------------------------------------
# Run metadata (schema 2): versions, revision, server health, config echo
# ---------------------------------------------------------------------------


def _capture_cmd(cmd: List[str], cwd: Optional[Path] = None, timeout: int = 10) -> str:
    try:
        proc = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None, capture_output=True, timeout=timeout,
            check=False, encoding="utf-8", errors="replace",
        )
        return (proc.stdout or "").strip()
    except Exception as exc:
        return f"<error: {type(exc).__name__}>"


def _probe_server(base_url: str, timeout: int = 5) -> Dict[str, Any]:
    """Best-effort OpenAI-compatible /models probe. Never raises."""
    url = base_url.rstrip("/") + "/models"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # nosec B310 - local bench
            data = json.loads(resp.read().decode("utf-8", "replace"))
        models = [m.get("id") for m in data.get("data", []) if isinstance(m, dict)]
        return {"status": "ok", "url": url, "models": models[:20]}
    except Exception as exc:
        return {"status": "error", "url": url, "error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Schema-3 usage forensics (both sides; best-effort, never raises)
# ---------------------------------------------------------------------------


def _parse_ca_result_envelope(stdout: str) -> Dict[str, Any]:
    """Extract CodingAgent's headless ``--output-format json`` result line.

    The final stdout line is one JSON object (``type: result``) carrying the
    TG-16 usage envelope (input/output/cached tokens, cache hit rate,
    llm_calls, turns, tool_calls) plus status/outcome.  Scans from the end so
    any earlier JSON-ish output cannot shadow the real result.
    """
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except Exception:
            continue
        if isinstance(data, dict) and data.get("type") == "result":
            usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
            return {
                "result_status": data.get("status"),
                "result_outcome": data.get("outcome"),
                "usage": usage,
            }
    return {}


def _oc_db_forensics(ws: Path, start_ms: int, db_path: Optional[Path] = None) -> Dict[str, Any]:
    """Read-only OpenCode DB capture for one bench run.

    OpenCode persists per-session token counters (input/output/reasoning/
    cache_read/cache_write) and cost in ``~/.local/share/opencode/opencode.db``.
    CLI ``run`` sessions land in the legacy ``session`` table (v1); the desktop
    app uses ``session_v2`` (v2).  Query v1 first (bench runs are CLI), fall
    back to v2.  v1 assistant message rows carry per-call ``tokens`` dicts
    (input/output/reasoning/cache{read,write}), giving per-call cache
    discipline; v2 message rows do not.  Session-counter semantics (verified
    against per-call sums): ``tokens_input`` is the NON-CACHED delta total and
    ``tokens_cache_read`` the cached prompt tokens re-read across calls, so
    total prompt volume = input + cache_read.

    Match the session by workspace directory + creation-time window.
    Windows path normalization: OpenCode stores forward slashes, so compare
    ``ws.as_posix()`` (plus a case-insensitive fallback).  Best-effort:
    never raises.
    """
    db = db_path if db_path is not None else (
        Path.home() / ".local" / "share" / "opencode" / "opencode.db"
    )
    if not db.exists():
        return {"available": False, "reason": "no opencode.db"}
    try:
        import sqlite3

        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)  # nosec B608 - fixed local path
        try:
            return _oc_session_forensics(con, ws, start_ms)
        finally:
            con.close()
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def _tables_present(cur: Any, names: tuple) -> bool:
    """True iff every named table exists in the SQLite database."""
    found = {
        r[0]
        for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    return all(n in found for n in names)


def _oc_session_forensics(con: Any, ws: Path, start_ms: int) -> Dict[str, Any]:
    """Locate the bench session (v1 ``session`` first, then ``session_v2``)."""
    cur = con.cursor()
    window = start_ms - 5000  # session created after subprocess start
    posix = ws.as_posix()
    schemas = (
        # (session_table, message_table, part_table, message_has_type_col)
        ("session", "message", "part", False),
        ("session_v2", "session_message", "session_part", True),
    )
    for table, msg_table, part_table, typed in schemas:
        # Skip schemas whose tables are absent (older OC versions ship only
        # one of the two layouts); a missing table must not sink the capture.
        if not _tables_present(cur, (table, msg_table, part_table)):
            continue
        row = None
        for where, dval in (("directory = ?", posix), ("LOWER(directory) = ?", posix.lower())):
            row = cur.execute(
                f"SELECT id, model, tokens_input, tokens_output, tokens_reasoning,"
                f" tokens_cache_read, tokens_cache_write, cost"
                f" FROM {table} WHERE {where} AND time_created >= ?"
                " ORDER BY time_created DESC LIMIT 1",
                (dval, window),
            ).fetchone()
            if row is not None:
                break
        if row is None:
            continue
        (sid, model_json, t_in, t_out, t_reason,
         t_cache_read, t_cache_write, cost) = row
        per_call: List[Dict[str, Any]] = []
        llm_calls = 0
        if typed:
            llm_calls = cur.execute(
                f"SELECT COUNT(*) FROM {msg_table} WHERE session_id = ? AND type = 'assistant'",
                (sid,),
            ).fetchone()[0]
            compactions = cur.execute(
                f"SELECT COUNT(*) FROM {msg_table} WHERE session_id = ? AND type = 'compaction'",
                (sid,),
            ).fetchone()[0]
        else:
            # v1: role/type live inside the data JSON; scan Python-side
            # (sessions are small) instead of relying on the JSON1 extension.
            compactions = 0
            for (d,) in cur.execute(
                f"SELECT data FROM {msg_table} WHERE session_id = ? ORDER BY rowid", (sid,)
            ).fetchall():
                try:
                    j = json.loads(d)
                except Exception:
                    continue
                if j.get("role") == "assistant":
                    llm_calls += 1
                    toks = j.get("tokens")
                    if isinstance(toks, dict):
                        cache = toks.get("cache") if isinstance(toks.get("cache"), dict) else {}
                        per_call.append({
                            "input": int(toks.get("input", 0) or 0),
                            "output": int(toks.get("output", 0) or 0),
                            "reasoning": int(toks.get("reasoning", 0) or 0),
                            "cache_read": int(cache.get("read", 0) or 0),
                            "cache_write": int(cache.get("write", 0) or 0),
                            "total": int(toks.get("total", 0) or 0),
                        })
        if typed:
            tool_calls = cur.execute(
                f"SELECT COUNT(*) FROM {part_table} WHERE session_id = ? AND type = 'tool'",
                (sid,),
            ).fetchone()[0]
        else:
            # v1: part type lives inside the data JSON.
            tool_calls = 0
            for (d,) in cur.execute(
                f"SELECT data FROM {part_table} WHERE session_id = ? ORDER BY rowid", (sid,)
            ).fetchall():
                try:
                    j = json.loads(d)
                except Exception:
                    continue
                if j.get("type") == "tool":
                    tool_calls += 1
        try:
            model = json.loads(model_json or "{}").get("id")
        except Exception:
            model = model_json
        return {
            "available": True,
            "table": table,
            "session": sid,
            "model": model,
            "tokens_input": int(t_in or 0),
            "tokens_output": int(t_out or 0),
            "tokens_reasoning": int(t_reason or 0),
            "tokens_cache_read": int(t_cache_read or 0),
            "tokens_cache_write": int(t_cache_write or 0),
            "cost": float(cost or 0.0),
            "llm_calls": llm_calls,
            "tool_calls": tool_calls,
            "compactions": compactions,
            "per_call": per_call,
        }
    return {"available": True, "session": None}


def collect_metadata(args: argparse.Namespace) -> Dict[str, Any]:
    opencode_bin = shutil.which("opencode")
    meta: Dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "git_revision": _capture_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT),
        "opencode_version": (
            _capture_cmd([opencode_bin, "--version"]) if opencode_bin else "<not on PATH>"
        ),
        "models": {
            "codingagent": f"{args.ca_provider}/{args.ca_model}",
            "opencode": args.opencode_model,
        },
        "server_url": args.server_url,
        "repeats": args.repeats,
        "timeout_s_per_run": args.timeout,
        "parallel_harnesses": bool(args.parallel_harnesses),
        "codingagent_tools_approved": list(APPROVED_TOOLS),
        "codingagent_bash_allowlist": list(APPROVED_BASH_COMMANDS),
    }
    meta["server_health"] = _probe_server(args.server_url)
    return meta


def _list_workspace_files(ws: Path, cap: int = 200,
                          skip_dir_parts: Tuple[str, ...] = ()) -> Dict[str, Any]:
    """File listing for hygiene evidence; call BEFORE grading (graders add files).

    ``skip_dir_parts`` drops any file with a matching directory component
    BEFORE the cap window is applied: a capped alphabetical window over a
    tree whose .venv/.git dominate manufactures phantom added/removed pairs
    when the window contents shift (observed in s2: 9 consecutive pygments
    lexer files "removed" by pip/pyc churn during a cell -- zero real
    deletions).  The default keeps the unfiltered behavior.
    """
    skip = frozenset(skip_dir_parts)
    paths = sorted(
        str(p.relative_to(ws)).replace("\\", "/")
        for p in ws.rglob("*") if p.is_file()
        and not (skip & set(p.relative_to(ws).parts[:-1]))
    )
    return {"count": len(paths), "paths": paths[:cap], "truncated": len(paths) > cap}


# ---------------------------------------------------------------------------
# Per-cell execution with repeats
# ---------------------------------------------------------------------------


def _run_cell(task_id: str, harness: str, ws_base: Path, args: argparse.Namespace,
              oc_home: Optional[Path] = None,
              artifacts_root: Optional[Path] = None) -> Dict[str, Any]:
    """Run one (task, harness) cell `repeats` times, each in a fresh workspace."""
    task = TASKS[task_id]
    runner = _harness_runner(harness)
    per_run: List[Dict[str, Any]] = []

    for run_idx in range(1, args.repeats + 1):
        ws = ws_base / f"{task_id}_{harness}_run{run_idx}"
        ws.mkdir(parents=True, exist_ok=True)
        _write_fixture(ws, task["fixture"])

        art_dir = None
        if artifacts_root is not None:
            art_dir = artifacts_root / f"{task_id}_{harness}_run{run_idx}"
            art_dir.mkdir(parents=True, exist_ok=True)

        files_before = _list_workspace_files(ws)
        result = runner(
            ws, task["prompt"], timeout=args.timeout,
            ca_provider=args.ca_provider, ca_model=args.ca_model,
            opencode_model=args.opencode_model,
            oc_bench_home=oc_home, artifacts_dir=art_dir,
        )
        # Snapshot agent output BEFORE grading (graders create scratch files).
        files_after = _list_workspace_files(ws)
        grading = task["grade"](ws)

        per_run.append({
            "run": run_idx,
            "workspace": str(ws),
            "score": grading["score"],
            "checks": grading["checks"],
            "harness": result,
            "workspace_files": files_after,
            "fixture_files": files_before,
        })
        print(f"  [{task_id}/{harness} run {run_idx}/{args.repeats}] "
              f"score={grading['score']:.2f} exit={result.get('exit_code')} "
              f"elapsed={result.get('elapsed_s')}s", flush=True)

    scores = [r["score"] for r in per_run]
    return {
        "task": task_id,
        "title": task["title"],
        "harness": harness,
        "runs": per_run,
        "mean_score": round(sum(scores) / len(scores), 3),
        "min_score": min(scores),
        "max_score": max(scores),
        "flaky": len(set(scores)) > 1,
    }


def _cell_job(task_id: str, harness: str, ws_base: Path,
              args: argparse.Namespace, oc_home: Optional[Path] = None,
              artifacts_root: Optional[Path] = None):
    return _run_cell(task_id, harness, ws_base, args, oc_home, artifacts_root)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _print_summary(cells: List[Dict[str, Any]]) -> None:
    print()
    header = f"{'task':<15}{'harness':<14}{'mean':>6}{'min':>6}{'max':>6}  runs"
    print(header)
    print("-" * len(header))
    for cell in cells:
        runs = " ".join(f"{r['score']:.2f}" for r in cell["runs"])
        flag = "  FLAKY" if cell["flaky"] else ""
        print(f"{cell['task']:<15}{cell['harness']:<14}"
              f"{cell['mean_score']:>6.2f}{cell['min_score']:>6.2f}"
              f"{cell['max_score']:>6.2f}  {runs}{flag}")

    # Per-task winner by mean score.
    print()
    by_task: Dict[str, Dict[str, float]] = {}
    for cell in cells:
        by_task.setdefault(cell["task"], {})[cell["harness"]] = cell["mean_score"]
    for task_id, scores in by_task.items():
        if len(scores) < 2:
            continue
        (h1, s1), (h2, s2) = scores.items()
        winner = h1 if s1 >= s2 else h2
        print(f"{task_id}: {winner} wins ({max(s1, s2):.2f} vs {min(s1, s2):.2f})")

    # Schema-3: per-run usage forensics (best-effort; cells without data skip).
    def _usage_row(cell: Dict[str, Any], r: Dict[str, Any]):
        if cell["harness"] == "codingagent":
            u = r.get("usage") or {}
            return (u.get("input_tokens"), u.get("output_tokens"),
                    u.get("cached_tokens"), u.get("llm_calls"), u.get("tool_calls"))
        f = r.get("forensics") or {}
        if not f.get("available"):
            return None
        return (f.get("tokens_input"), f.get("tokens_output"),
                f.get("tokens_cache_read"), f.get("llm_calls"), f.get("tool_calls"))

    rows = []
    for cell in cells:
        for r in cell["runs"]:
            row = _usage_row(cell, r)
            if row is not None and not any(v is None for v in row):
                rows.append((cell["task"], cell["harness"], r.get("elapsed_s", 0), *row))
    if rows:
        print()
        header = (f"{'task':<15}{'harness':<14}{'elapsed':>8}{'in_tok':>9}"
                  f"{'out_tok':>9}{'cache':>9}{'calls':>7}{'tools':>7}")
        print(header)
        print("-" * len(header))
        for task_id, harness, elapsed, tin, tout, tcache, calls, tools in rows:
            print(f"{task_id:<15}{harness:<14}{elapsed:>8.1f}{tin:>9}"
                  f"{tout:>9}{tcache:>9}{calls:>7}{tools:>7}")


def _dump_results(out_path: Path, results: Dict[str, Any]) -> None:
    """Atomically persist the results-so-far (Schema-4 per-cell durability).

    Write-to-temp + os.replace: a crash mid-dump never leaves a truncated
    results JSON behind, so a hung or killed suite still keeps every cell
    that completed before the incident.
    """
    tmp = out_path.with_name(out_path.name + ".tmp")
    tmp.write_text(json.dumps(results, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    os.replace(tmp, out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks", default="all",
                        help="comma list of task ids, or 'all' (default: all)")
    parser.add_argument("--harnesses", default="codingagent,opencode",
                        help="comma list: codingagent,opencode")
    parser.add_argument("--timeout", type=int, default=300,
                        help="per-run timeout in seconds (default: 300)")
    parser.add_argument("--repeats", type=int, default=1,
                        help="runs per (task, harness) cell (default: 1)")
    parser.add_argument("--output", default=None,
                        help="write results JSON to this path")
    parser.add_argument("--workdir-base", default=None,
                        help="parent dir for throwaway workspaces "
                             "(default: system temp dir under opencode)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print resolved harness commands without executing")
    parser.add_argument("--parallel-harnesses", action="store_true",
                        help="run a task's harnesses concurrently (elapsed times "
                             "not comparable while contending for the model server)")
    parser.add_argument("--keep-workspaces", action="store_true",
                        help="keep workspaces after the run (default: keep, for evidence)")
    parser.add_argument("--server-url", default=DEFAULT_SERVER_URL,
                        help="model server base URL for the health probe")
    parser.add_argument("--ca-provider", default=DEFAULT_CA_PROVIDER)
    parser.add_argument("--ca-model", default=DEFAULT_CA_MODEL)
    parser.add_argument("--opencode-model", default=DEFAULT_OPENCODE_MODEL)
    args = parser.parse_args()

    if args.repeats < 1:
        parser.error("--repeats must be >= 1")

    task_ids = list(TASKS) if args.tasks == "all" else [t.strip() for t in args.tasks.split(",") if t.strip()]
    unknown = [t for t in task_ids if t not in TASKS]
    if unknown:
        parser.error(f"unknown task(s): {', '.join(unknown)} (available: {', '.join(TASKS)})")
    harness_list = [h.strip() for h in args.harnesses.split(",") if h.strip()]
    bad = [h for h in harness_list if h not in HARNESSES]
    if bad:
        parser.error(f"unknown harness(es): {', '.join(bad)} (available: {', '.join(HARNESSES)})")

    if args.dry_run:
        probe_ws = Path(tempfile.gettempdir()) / "_bench_dryrun_ws"
        probe_ws.mkdir(parents=True, exist_ok=True)
        for task_id in task_ids:
            prompt = TASKS[task_id]["prompt"]
            for harness in harness_list:
                cmd = (build_codingagent_cmd(probe_ws, prompt, args.ca_provider, args.ca_model)
                       if harness == "codingagent"
                       else build_opencode_cmd(probe_ws, prompt, args.opencode_model))
                print(f"\n# {task_id} / {harness}")
                print(" ".join(shlex.quote(c) for c in cmd) if cmd else "<unavailable>")
        return 0

    ws_base = Path(args.workdir_base) if args.workdir_base else Path(
        os.environ.get("TEMP", tempfile.gettempdir())
    ) / "opencode" / "faceoff_workspaces_schema2"
    ws_base.mkdir(parents=True, exist_ok=True)

    # Schema-4: bench-owned OpenCode fake home (config+DB isolation) and
    # per-cell artifact dir live beside the workspaces -- outside them, so
    # workspace file listings and graders never see bench scratch files.
    # SM-3 2027-01-01: a stale config OC resolves (the real home's residual
    # ~/.opencode/opencode.json, Schema-4) turns every OC cell into a silent
    # ECONNREFUSED.  Prove the connection at minute zero, not hour four.
    # The preflight creates and removes its own scratch, so it runs before
    # the cells' fake home is created.
    if "opencode" in harness_list:
        ok, diagnosis = oc_connectivity_preflight(
            ws_base.parent, args.opencode_model, args.server_url)
        if not ok:
            print("OC connectivity preflight failed -- refusing to run "
                  f"(SM-3 2027-01-01):\n{diagnosis}", file=sys.stderr)
            return 1
        print("OC connectivity preflight: ok", flush=True)

    oc_home = _oc_bench_home(ws_base.parent, args.opencode_model,
                             args.server_url)
    artifacts_root = ws_base.parent / "faceoff_cell_artifacts"
    artifacts_root.mkdir(parents=True, exist_ok=True)

    meta = collect_metadata(args)
    print(json.dumps({"metadata": meta}, indent=2))
    if meta["server_health"]["status"] != "ok":
        print(f"WARNING: model server health probe failed: {meta['server_health']}",
              file=sys.stderr)
    print(f"opencode isolation: fake home {oc_home}", flush=True)

    results: Dict[str, Any] = {
        "metadata": meta,
        "tasks_requested": task_ids,
        "harnesses_requested": harness_list,
        "cells": [],
    }
    out_path = Path(args.output) if args.output else None

    def _persist() -> None:
        """Schema-4: atomically persist results-so-far after every cell."""
        if out_path is None:
            return
        out_path.parent.mkdir(parents=True, exist_ok=True)
        _dump_results(out_path, results)

    cells: List[Dict[str, Any]] = results["cells"]
    for task_id in task_ids:
        print(f"\n=== task: {task_id} ({TASKS[task_id]['title']}) ===", flush=True)
        if args.parallel_harnesses and len(harness_list) > 1:
            with ThreadPoolExecutor(max_workers=len(harness_list)) as pool:
                futures = [
                    pool.submit(_cell_job, task_id, h, ws_base, args,
                                oc_home, artifacts_root)
                    for h in harness_list
                ]
                cells.extend(f.result() for f in futures)
        else:
            for harness in harness_list:
                cells.append(_cell_job(task_id, harness, ws_base, args,
                                       oc_home, artifacts_root))
        _persist()

    _print_summary(cells)

    if out_path is not None:
        _persist()
        print(f"\nresults written to {out_path}")
    if not args.keep_workspaces:
        shutil.rmtree(ws_base, ignore_errors=True)
    else:
        print(f"workspaces kept under {ws_base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
