"""Live unattended completion through the real CLI and Ollama's llama.cpp runner.

Excluded from the offline gate by the ``real_llm``/``ollama`` markers. Run
explicitly with::

    .venv/bin/python -m pytest tests/acceptance/test_live_ollama_task_completion.py \
      -m ollama -p no:logging -o addopts='' -q

No credentials are used or printed; the endpoint and model are local.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = [pytest.mark.real_llm, pytest.mark.ollama, pytest.mark.slow]

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL") or os.getenv("OLLAMA_URL") or "http://127.0.0.1:11434"


def _ollama_has_loaded_model(base_url: str) -> bool:
    import httpx

    try:
        response = httpx.get(f"{base_url}/api/ps", timeout=3.0)
        response.raise_for_status()
        models = response.json().get("models") or []
    except Exception:
        return False
    return any(
        isinstance(model, dict) and str(model.get("name") or "").startswith("qwen3.5")
        for model in models
    )


def test_real_ollama_unattended_task_completes(tmp_path: Path) -> None:
    """A real CLI process completes a task using the local llama.cpp runtime."""
    base_url = _ollama_base_url()
    if not _ollama_has_loaded_model(base_url):
        pytest.skip(f"no qwen3.5 model loaded in Ollama at {base_url}")

    env = dict(os.environ)
    env["OLLAMA_BASE_URL"] = base_url
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "src.main",
            "--task",
            "Reply with exactly: LIVEOK",
            "--output",
            "json",
            "--workdir",
            str(tmp_path),
        ],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )

    assert result.returncode == 0, result.stderr[-2000:]
    lines = [line for line in result.stdout.splitlines() if line.strip().startswith("{")]
    assert lines, result.stdout[-2000:]
    payload = json.loads(lines[-1])
    assert payload.get("status") == "completed", payload
    assert "LIVEOK" in str(payload.get("result") or ""), payload
    assert "context build failed" not in result.stderr, result.stderr[-2000:]

    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    assert int(usage.get("input_tokens", 0) or 0) > 0, payload
    assert int(usage.get("output_tokens", 0) or 0) > 0, payload
