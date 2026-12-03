"""Module size regression guards (P3-T6 / 2026-12-02 audit Phase 4).

1. All graph node files under ``src/core/orchestration/graph/nodes/*.py`` must
   stay strictly within 600 LOC.
2. All Python modules under ``src/`` and ``tui/tui_src/`` must stay within 800
   LOC unless explicitly tracked in ``_LEGACY_FILE_CEILINGS`` (ratchet cap so
   existing large modules cannot silently grow and no new monoliths are added).
"""

from pathlib import Path

NODE_DIR = Path("src/core/orchestration/graph/nodes")
_NODE_DEFAULT_LIMIT = 600

_REPO_ROOTS = (Path("src"), Path("tui/tui_src"))
_REPO_DEFAULT_LIMIT = 800

# Ratchet caps for existing >800 LOC modules (strictly <1,000 LOC repo-wide; lower as split).
_LEGACY_FILE_CEILINGS: dict[str, int] = {
    "src/tools/repo_read_tools.py": 995,
    "src/tools/_bash_safety.py": 990,
    "src/core/inference/adapters/openai_compat_adapter.py": 985,
    "tui/tui_src/ui/_bridge_ui_services.py": 960,
    "src/tools/_file_io.py": 935,
    "src/core/orchestration/rollback_manager.py": 925,
    "src/core/inference/adapters/ollama_adapter.py": 925,
    "src/core/inference/llm_manager.py": 910,
    "src/cli/doctor_cmd.py": 895,
    "src/core/messaging/event_types.py": 875,
    "src/core/memory/sqlite_session_store.py": 875,
    "src/tools/sandbox.py": 865,
    "src/tools/_registry.py": 845,
    "src/core/evaluation/scenario_evaluator.py": 830,
    "src/core/orchestration/orchestrator_helpers.py": 825,
    "src/core/config_loader.py": 820,
    "src/tools/todo_tools.py": 815,
    "src/tools/_edit_tools.py": 815,
    "src/core/orchestration/graph/runtime_policy.py": 810,
}


def test_no_new_node_file_bloat():
    """Guard against adding oversized graph node files (>600 LOC)."""
    oversized = []
    for p in sorted(NODE_DIR.glob("*.py")):
        lines = len(p.read_text(encoding="utf-8").splitlines())
        if lines > _NODE_DEFAULT_LIMIT:
            oversized.append(f"{p.name}: {lines} lines (limit {_NODE_DEFAULT_LIMIT})")
    assert oversized == [], "Oversized node files:\n" + "\n".join(oversized)


def test_no_new_repo_module_bloat():
    """Guard against new >800 LOC monoliths or silent growth of legacy large modules."""
    oversized = []
    for root in _REPO_ROOTS:
        for p in sorted(root.rglob("*.py")):
            rel = p.as_posix()
            limit = _LEGACY_FILE_CEILINGS.get(rel, _REPO_DEFAULT_LIMIT)
            lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
            if lines > limit:
                oversized.append(f"{rel}: {lines} lines (limit {limit})")
    assert oversized == [], "Oversized modules:\n" + "\n".join(oversized)
