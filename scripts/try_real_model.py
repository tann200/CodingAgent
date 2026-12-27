"""Small real tasks with a real model: does the whole program keep correct work?

Every task starts in a fresh folder and is graded by files and commands, never by what the
model says.  A task whose tool is not installed is left out.

    python scripts/try_real_model.py --provider basalt --model qwen4-35b-a3b
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.inference.image_support import _COLORS, _png  # noqa: E402

RED_FIRST = "Run the tests first and look at the failure. Then fix the code, not the tests, and run the tests again."


@dataclass(frozen=True)
class Task:
    name: str
    prompt: str
    files: Dict[str, str]
    #: Files that must stay as they are.
    keep: Sequence[str] = ()
    check: Sequence[str] = ()
    needs: str = ""
    #: Colors of the stripes in the picture, and whether the picture comes with ``--image``.
    stripes: Sequence[str] = ()
    attached: bool = False
    solution: Dict[str, str] = field(default_factory=dict)


def picture(colors: Sequence[str]) -> bytes:
    row = b"".join(bytes(_COLORS[color]) * 80 for color in colors)
    return _png([row] * 160, 80 * len(colors))


TASKS: List[Task] = [
    Task(
        "python, red then green", f"The discount is wrong for large orders. {RED_FIRST}",
        {
            "shop.py": "def price(amount, unit):\n    total = amount * unit\n    if amount > 10:\n        total = total * 0.1\n    return total\n",
            "test_shop.py": "from shop import price\n\n\ndef test_small():\n    assert price(2, 5) == 10\n\n\ndef test_ten_percent_off_above_ten():\n    assert price(20, 5) == 90\n",
        },
        keep=("test_shop.py",), check=(sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"),
        solution={"shop.py": "def price(amount, unit):\n    total = amount * unit\n    return total * 0.9 if amount > 10 else total\n"},
    ),
    Task(
        "go, red then green", f"Count must ignore empty words. {RED_FIRST}",
        {
            "go.mod": "module example.com/words\n\ngo 1.20\n",
            "words.go": 'package words\n\nimport "strings"\n\n// Count returns the number of words in s.\nfunc Count(s string) int {\n\treturn len(strings.Split(s, " "))\n}\n',
            "words_test.go": 'package words\n\nimport "testing"\n\nfunc TestCount(t *testing.T) {\n\tfor text, want := range map[string]int{"a b": 2, "a  b ": 2, "": 0} {\n\t\tif got := Count(text); got != want {\n\t\t\tt.Errorf("Count(%q) = %d, want %d", text, got, want)\n\t\t}\n\t}\n}\n',
        },
        keep=("words_test.go",), check=("go", "test", "./..."), needs="go",
        solution={"words.go": 'package words\n\nimport "strings"\n\n// Count returns the number of words in s.\nfunc Count(s string) int {\n\treturn len(strings.Fields(s))\n}\n'},
    ),
    Task(
        "javascript, red then green", f"clamp returns the wrong value above the maximum. The test is test.cjs, run it with node. {RED_FIRST}",
        {
            "clamp.cjs": "function clamp(value, low, high) {\n  if (value < low) return low;\n  if (value > high) return low;\n  return value;\n}\n\nmodule.exports = { clamp };\n",
            "test.cjs": "const assert = require('node:assert');\nconst { clamp } = require('./clamp.cjs');\n\nassert.strictEqual(clamp(5, 0, 10), 5);\nassert.strictEqual(clamp(-5, 0, 10), 0);\nassert.strictEqual(clamp(50, 0, 10), 10);\n",
        },
        keep=("test.cjs",), check=("node", "test.cjs"), needs="node",
        solution={"clamp.cjs": "function clamp(value, low, high) {\n  return Math.min(Math.max(value, low), high);\n}\n\nmodule.exports = { clamp };\n"},
    ),
    Task(
        "picture in the project", "Look at stripes.png. Write the colors of its vertical stripes from left to right into "
        "colors.txt, one simple English word per line and nothing else.", {}, keep=("stripes.png",),
        stripes=("green", "red", "yellow", "blue"), solution={"colors.txt": "green\nred\nyellow\nblue\n"},
    ),
    Task(
        "picture with --image", "Write the colors of the vertical stripes in the attached picture from left to right into "
        "colors.txt, one simple English word per line and nothing else.", {},
        stripes=("blue", "yellow", "green", "red"), attached=True, solution={"colors.txt": "blue\nyellow\ngreen\nred\n"},
    ),
]


def prepare(task: Task, folder: Path) -> Optional[Path]:
    """Write the files of *task*; returns the picture that has to be attached."""
    for name, text in task.files.items():
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    if not task.stripes:
        return None
    path = (folder.parent / f"{folder.name}-attached.png") if task.attached else folder / "stripes.png"
    path.write_bytes(picture(task.stripes))
    return path if task.attached else None


def grade(task: Task, folder: Path) -> str:
    """Empty when the result is right, else what is wrong."""
    for name in task.keep:
        path = folder / name
        before = task.files[name].encode() if name in task.files else picture(task.stripes)
        if not path.is_file() or path.read_bytes().replace(b"\r\n", b"\n") != before.replace(b"\r\n", b"\n"):
            return f"{name} was changed"
    if task.stripes:
        path = folder / "colors.txt"
        if not path.is_file():
            return "colors.txt is missing"
        said = path.read_text(encoding="utf-8", errors="replace").lower().split()
        return "" if said == list(task.stripes) else f"wrong colors: {' '.join(said)[:80]}"
    done = subprocess.run([shutil.which(task.check[0]) or task.check[0], *task.check[1:]], cwd=folder, capture_output=True, timeout=300)
    return "" if done.returncode == 0 else "the tests do not pass"


def run_program(task: Task, folder: Path, attached: Optional[Path], provider: str, model: str, timeout: int) -> str:
    """The status that the program reports."""
    command = [
        sys.executable, "-m", "src.main", "--task", task.prompt, "--workdir", str(folder), "--provider", provider, "--model", model,
        "--autonomous", "--autonomous-permissive", "--trusted", "--output-format", "json", "--private",
    ]
    if attached:
        command += ["--image", str(attached)]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        done = subprocess.run(
            command, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, encoding="utf-8",
            errors="replace", env=env, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("{"):
            try:
                answer = json.loads(line)
            except ValueError:
                continue
            receipt = answer.get("receipt") or {}
            return f"{answer.get('status')}, {receipt.get('settlement') or 'no settlement'}"
    return f"no answer, exit code {done.returncode}: {done.stderr[-300:]}"


def main(argv: Optional[Sequence[str]] = None, program: Callable[..., str] = run_program) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--provider", default="basalt")
    parser.add_argument("--model", default="qwen4-35b-a3b")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output")
    args = parser.parse_args(argv)
    rows = []
    for task in TASKS:
        if task.needs and not shutil.which(task.needs):
            print(f"{task.name:28} left out: {task.needs} is not installed", flush=True)
            continue
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as parent:
            folder = Path(parent) / "project"
            folder.mkdir()
            attached = prepare(task, folder)
            started = time.monotonic()
            status = program(task, folder, attached, args.provider, args.model, args.timeout)
            seconds = round(time.monotonic() - started, 1)
            wrong = grade(task, folder)
        rows.append({"task": task.name, "right": not wrong, "wrong": wrong, "status": status, "seconds": seconds})
        print(f"{task.name:28} {'RIGHT' if not wrong else 'WRONG: ' + wrong}  ({status})  {seconds} s", flush=True)
    print(f"right: {sum(row['right'] for row in rows)} of {len(rows)}")
    if args.output:
        Path(args.output).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0 if all(row["right"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
