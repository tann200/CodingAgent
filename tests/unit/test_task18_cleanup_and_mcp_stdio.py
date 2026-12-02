"""Regression tests for TASK-18: dead artifact removal & MCPStdioServer hardening."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch


def test_dead_artifacts_removed():
    for rel in (
        "src/config/schema.json",
        "src/core/prompts/templates/plan_reminder.txt",
        "src/core/prompts/templates/build_switch.txt",
        "src/core/prompts/templates/max_steps.txt",
        "src/core/prompts/templates/reasoning.md",
        "src/core/prompts/templates/README.md",
        "src/core/orchestration/schema.json",
        "tui/tui_src/ui/components/cards.py",
        "tui/tui_src/config",
        "tui/tui_src/core",
        "tests/_ci_artifacts",
    ):
        assert not Path(rel).exists(), f"Dead artifact still exists: {rel}"
