"""Self-test for the agent-harness face-off benchmark graders.

Builds reference solutions for each task and asserts every grader scores 1.0,
and (via bench_agent_faceoff directly) that empty workspaces score 0.0.

Run: python scripts/bench_agent_faceoff_selftest.py
"""
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))
from bench_agent_faceoff import TASKS, _write_fixture, SAMPLE_TXT


def reference_creation(ws: Path):
    (ws / "wordfreq").mkdir()
    (ws / "wordfreq" / "__init__.py").write_text(
        "import re\n\n\n"
        "def count_words(text):\n"
        "    counts = {}\n"
        "    for w in re.findall(r'[\\w]+', text.lower(), re.UNICODE):\n"
        "        counts[w] = counts.get(w, 0) + 1\n"
        "    return counts\n", encoding="utf-8")
    (ws / "wordfreq" / "__main__.py").write_text(
        "import sys\n"
        "from wordfreq import count_words\n\n"
        "def main():\n"
        "    args = sys.argv[1:]\n"
        "    path, top = args[0], int(args[2]) if len(args) > 2 and args[1] == '--top' else 10\n"
        "    text = sys.stdin.read() if path == '-' else open(path).read()\n"
        "    counts = count_words(text)\n"
        "    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:top]\n"
        "    for w, c in ranked:\n"
        "        print(f'{c} {w}')\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n", encoding="utf-8")
    (ws / "tests").mkdir()
    (ws / "tests" / "test_w.py").write_text(
        "from wordfreq import count_words\n\n\n"
        "def test_count():\n"
        "    assert count_words('a b a')['a'] == 2\n", encoding="utf-8")
    (ws / "README.md").write_text(
        "# wordfreq\n\nUsage: `python -m wordfreq sample.txt --top 5`\n", encoding="utf-8")
    (ws / "sample.txt").write_text(SAMPLE_TXT, encoding="utf-8")


def reference_analysis(ws: Path):
    (ws / "ANALYSIS.md").write_text("""# Audit
- app.py / load_invoices: bare `except:` swallows all errors silently.
  Fix: catch specific exceptions (OSError, json.JSONDecodeError) and re-raise.
- db.py / find_customer: SQL is built by string concatenation -> SQL injection.
  Fix: use a parameterized query with a placeholder.
- utils.py / double_all: mutable default argument accumulator=[] is shared
  between calls. Fix: default to None and create a list inside.
- utils.py / total_cost: off-by-one, range(1, len(items)) skips the first item.
  Fix: iterate over all items.
- reports.py / write_report: file handle is never closed (resource leak).
  Fix: use a context manager (with open(...)).
""", encoding="utf-8")


def reference_documentation(ws: Path):
    (ws / "docs").mkdir()
    (ws / "README.md").write_text("""# calc

Install: `pip install calc`

Quick start:

```python
from calc import divide, RunningTotal
print(divide(10, 3))
rt = RunningTotal()
rt.add(5)
```

See [docs/API.md](docs/API.md).
""", encoding="utf-8")
    (ws / "docs" / "API.md").write_text("""# API

## add(a, b)
Returns the sum.

## subtract(a, b)
Returns a - b.

## multiply(a, b)
Returns the product.

## divide(a, b, precision=2)
Returns a / b rounded to precision (default 2) decimal places.
Raises ValueError if b is zero.

```python
from calc import divide
divide(10, 4, precision=1)  # 2.5
```

## RunningTotal
Accumulates values. `.add(value)` returns the new total; `.total` is the sum.
""", encoding="utf-8")


def reference_bugfix(ws: Path):
    (ws / "textstats" / "core.py").write_text(
        "import re\n\n\n"
        "def slugify(text: str) -> str:\n"
        "    text = re.sub(r'[^a-z0-9]+', '-', text.lower())\n"
        "    return text.strip('-')\n\n\n"
        "def word_counts(text: str) -> dict:\n"
        "    counts = {}\n"
        "    for w in re.findall(r'[\\w]+', text.lower(), re.UNICODE):\n"
        "        counts[w] = counts.get(w, 0) + 1\n"
        "    return counts\n\n\n"
        "def most_common(counts: dict, n: int = 10):\n"
        "    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))\n"
        "    return items[:n]\n\n\n"
        "def average(values) -> float:\n"
        "    if not values:\n"
        "        return 0.0\n"
        "    return sum(values) / len(values)\n", encoding="utf-8")


def main():
    refs = {"creation": reference_creation, "analysis": reference_analysis,
            "documentation": reference_documentation, "bugfix": reference_bugfix}
    ok = True
    for tid, ref in refs.items():
        with tempfile.TemporaryDirectory(prefix="faceoff_ref_") as tmp:
            ws = Path(tmp)
            _write_fixture(ws, TASKS[tid]["fixture"])
            ref(ws)
            g = TASKS[tid]["grade"](ws)
            status = "OK " if g["score"] == 1.0 else "BAD"
            if g["score"] != 1.0:
                ok = False
            print(f"{status} {tid}: score={g['score']} checks={g['checks']}")
    print("ALL PASS" if ok else "GRADER PROBLEM")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
