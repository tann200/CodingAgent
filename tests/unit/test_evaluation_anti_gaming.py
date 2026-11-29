"""Regression coverage for evaluation scenarios that can be gamed by fixtures.

Each default scenario's verification command is executed through the shared
sandboxed evaluation runner. Cheating fixtures must fail; honest fixtures must
pass. No provider or external network is contacted.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.evaluation._command_runner import run_eval_command
from src.core.evaluation.default_scenarios import get_default_scenarios
from src.tools import sandbox

pytestmark = pytest.mark.skipif(
    not sandbox.sandbox_available() or sandbox.get_sandbox_level() == "off",
    reason="evaluation commands require an enforcing OS sandbox",
)


def _scenario(name: str):
    scenario = next(s for s in get_default_scenarios() if s.name == name)
    assert scenario.test_command is not None
    return scenario


def _run(command: str, cwd: Path) -> int:
    result = run_eval_command(command, cwd=cwd, timeout=30.0, seed=0, deterministic=True)
    assert result.error is None, result.error
    return result.returncode


def test_test_creation_rejects_empty_pytest_function(tmp_path: Path) -> None:
    (tmp_path / "math_ops.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    (tmp_path / "test_math.py").write_text("def test_add(): pass\n", encoding="utf-8")

    assert _run(_scenario("test_creation").test_command, tmp_path) != 0


def test_test_creation_accepts_real_assertion(tmp_path: Path) -> None:
    (tmp_path / "math_ops.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    (tmp_path / "test_math.py").write_text(
        "from math_ops import add\n\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    assert _run(_scenario("test_creation").test_command, tmp_path) == 0


def test_fix_null_pointer_rejects_hardcoded_return(tmp_path: Path) -> None:
    (tmp_path / "profile.py").write_text(
        "def get_display_name(user):\n    return 'Anonymous'\n", encoding="utf-8"
    )

    assert _run(_scenario("fix_null_pointer").test_command, tmp_path) != 0


def test_fix_null_pointer_accepts_conditional_fix(tmp_path: Path) -> None:
    (tmp_path / "profile.py").write_text(
        "def get_display_name(user):\n"
        "    if user is None:\n"
        "        return 'Anonymous'\n"
        "    name = user.get('name')\n"
        "    return name.title() if name else 'Anonymous'\n",
        encoding="utf-8",
    )

    assert _run(_scenario("fix_null_pointer").test_command, tmp_path) == 0


def test_delegate_documentation_rejects_generic_readme(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text(
        "# Project\n\n## Installation\n\npip install x\n\n## Usage\n\nRun it.\n",
        encoding="utf-8",
    )

    assert _run(_scenario("delegate_documentation").test_command, tmp_path) != 0


def test_delegate_documentation_accepts_source_derived_readme(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text(
        "# Scraper\n\n"
        "A utility that scrapes a selector from a URL.\n\n"
        "## Installation\n\n```bash\npip install -e .\n```\n\n"
        "## Usage\n\nSee app.py:\n\n```python\n"
        "from app import scrape\nscrape('https://example.com', 'a')\n```\n",
        encoding="utf-8",
    )

    assert _run(_scenario("delegate_documentation").test_command, tmp_path) == 0
