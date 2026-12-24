"""Tests for frozen snapshot memory (FrozenMemoryStore / get_memory_for_prompt)."""

from pathlib import Path
from src.core.memory.frozen_snapshot import FrozenMemoryStore


def test_fresh_store_has_empty_snapshot():
    store = FrozenMemoryStore()
    assert store.get_frozen_snapshot() == ""


def test_load_from_disk_populates_snapshot(tmp_path: Path):
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Completed login flow\n- [ ] Add tests\n", encoding="utf-8")
    store = FrozenMemoryStore()
    # Monkey-patch by replacing the reference
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        snapshot = store.get_frozen_snapshot()
        assert "Completed login flow" in snapshot
        assert "MEMORY" in snapshot
    finally:
        fs_mod.get_memory_path = original


def test_get_live_entries(tmp_path: Path):
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Task 1\n- [ ] Task 2\n", encoding="utf-8")
    store = FrozenMemoryStore()
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        entries = store.get_live_entries()
        assert len(entries) == 2
        assert "- [x] Task 1" in entries
    finally:
        fs_mod.get_memory_path = original


def test_get_usage_after_load(tmp_path: Path):
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Hello world\n", encoding="utf-8")
    store = FrozenMemoryStore()
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        usage = store.get_usage()
        assert usage["entry_count"] == 1
        assert usage["char_count"] > 0
    finally:
        fs_mod.get_memory_path = original


def test_lazy_load_via_get_memory_for_prompt(tmp_path: Path):
    """Verify that get_memory_for_prompt loads from disk on first call."""
    import src.core.memory.frozen_snapshot as fs_mod
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Lazy loaded\n", encoding="utf-8")
    original_get = fs_mod.get_memory_path
    original_store = fs_mod._memory_store
    try:
        fs_mod._memory_store = None  # force fresh singleton
        fs_mod.get_memory_path = lambda: mem_path
        snapshot = fs_mod.get_memory_for_prompt()
        assert "Lazy loaded" in snapshot
    finally:
        fs_mod._memory_store = original_store
        fs_mod.get_memory_path = original_get


def test_reload_refreshes_snapshot(tmp_path: Path):
    """Reload must not deadlock (regression: _load_lock was Lock, not RLock)."""
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Version 1\n", encoding="utf-8")
    store = FrozenMemoryStore()
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        assert "Version 1" in store.get_frozen_snapshot()
        mem_path.write_text("- [x] Version 2\n", encoding="utf-8")
        store.reload()
        assert "Version 2" in store.get_frozen_snapshot()
    finally:
        fs_mod.get_memory_path = original


# ---------------------------------------------------------------------------
# FU23-H4: session-boundary refresh + enforced char limit
# ---------------------------------------------------------------------------


def test_render_snapshot_truncates_to_char_limit(tmp_path: Path):
    """FU23-H4/DE26: the declared char limit is enforced, not advisory."""
    import re

    mem_path = tmp_path / ".memory.md"
    # 100 entries × ~61 chars ≈ 6.2k chars — far over a 500-char limit.
    entries = [f"- [x] Entry {i:03d} " + "z" * 45 for i in range(100)]
    mem_path.write_text("\n".join(entries) + "\n", encoding="utf-8")
    store = FrozenMemoryStore(memory_char_limit=500)
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        snapshot = store.get_frozen_snapshot()
        lines = snapshot.splitlines()
        match = re.search(
            r"\[(\d+)% — ([\d,]+)/([\d,]+) chars\]", lines[1]
        )
        assert match is not None, f"header format changed: {lines[1]!r}"
        pct = int(match.group(1))
        current = int(match.group(2).replace(",", ""))
        limit = int(match.group(3).replace(",", ""))
        assert limit == 500
        # The header reports the rendered (truncated) size, within the limit.
        assert current <= limit
        assert pct <= 100
        # Not every entry is injected; the omission is visible, file order kept.
        assert snapshot.count("- [x] Entry") < 100
        assert "entries omitted" in snapshot
        assert "- [x] Entry 000" in snapshot
        # Live entries are unaffected by the render limit.
        assert len(store.get_live_entries()) == 100
    finally:
        fs_mod.get_memory_path = original


def test_render_snapshot_unchanged_when_within_limit(tmp_path: Path):
    """Within-limit rendering keeps the legacy byte format (no omission note)."""
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Small one\n- [x] Small two\n", encoding="utf-8")
    store = FrozenMemoryStore()
    import src.core.memory.frozen_snapshot as fs_mod
    original = fs_mod.get_memory_path
    fs_mod.get_memory_path = lambda: mem_path
    try:
        store.load_from_disk()
        snapshot = store.get_frozen_snapshot()
        lines = snapshot.splitlines()
        assert lines[0] == "=" * 46
        assert lines[2] == "=" * 46
        assert "MEMORY" in lines[1] and "/2,200 chars]" in lines[1]
        assert "omitted" not in snapshot
        assert "- [x] Small one" in snapshot
        assert "- [x] Small two" in snapshot
        # Legacy format: body is exactly the joined entries after the header.
        assert snapshot.endswith("- [x] Small one\n- [x] Small two")
    finally:
        fs_mod.get_memory_path = original


def test_refresh_frozen_memory_recaptures(tmp_path: Path):
    """FU23-H4: the session-boundary helper re-captures; it never raises."""
    import src.core.memory.frozen_snapshot as fs_mod
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Session one memory\n", encoding="utf-8")
    original_get = fs_mod.get_memory_path
    original_store = fs_mod._memory_store
    try:
        fs_mod._memory_store = None  # force fresh singleton
        fs_mod.get_memory_path = lambda: mem_path
        assert "Session one memory" in fs_mod.get_memory_for_prompt()
        mem_path.write_text("- [x] Session two memory\n", encoding="utf-8")
        # Mid-session the snapshot stays frozen (prompt-cache stability).
        assert "Session two memory" not in fs_mod.get_memory_for_prompt()
        # The session boundary re-captures.
        fs_mod.refresh_frozen_memory()
        snapshot = fs_mod.get_memory_for_prompt()
        assert "Session two memory" in snapshot
        assert "Session one memory" not in snapshot
        # A missing memory file must not raise through the fail-safe helper.
        mem_path.unlink()
        fs_mod.refresh_frozen_memory()
    finally:
        fs_mod._memory_store = original_store
        fs_mod.get_memory_path = original_get


def test_start_new_task_refreshes_frozen_snapshot(tmp_path: Path):
    """FU23-H4: a task/session start re-captures the snapshot (TUI path)."""
    from unittest.mock import MagicMock

    import src.core.memory.frozen_snapshot as fs_mod
    from src.core.orchestration.task_lifecycle import start_new_task_impl

    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Task one memory\n", encoding="utf-8")
    original_get = fs_mod.get_memory_path
    original_store = fs_mod._memory_store
    try:
        fs_mod._memory_store = None  # force fresh singleton
        fs_mod.get_memory_path = lambda: mem_path

        orch = MagicMock()
        orch._current_task_id = "old12345"
        orch.msg_mgr = MagicMock()
        orch.msg_mgr.messages = ["old_msg"]
        orch.working_dir = str(tmp_path)

        # Session one boundary: snapshot captures the file as of now.
        start_new_task_impl(orch)
        assert "Task one memory" in fs_mod.get_memory_store().get_frozen_snapshot()

        # Memory changes mid-session: frozen, not injected.
        mem_path.write_text("- [x] Task two memory\n", encoding="utf-8")
        assert "Task two memory" not in fs_mod.get_memory_for_prompt()

        # Session two boundary: the new capture wins.
        start_new_task_impl(orch)
        snapshot = fs_mod.get_memory_store().get_frozen_snapshot()
        assert "Task two memory" in snapshot
        assert "Task one memory" not in snapshot
    finally:
        fs_mod._memory_store = original_store
        fs_mod.get_memory_path = original_get


def test_load_memory_snapshot_recaptures(tmp_path: Path):
    """FU23-H4: the documented session-start API re-captures (was first-load only)."""
    import src.core.memory.frozen_snapshot as fs_mod
    mem_path = tmp_path / ".memory.md"
    mem_path.write_text("- [x] Version 1\n", encoding="utf-8")
    original_get = fs_mod.get_memory_path
    original_store = fs_mod._memory_store
    try:
        fs_mod._memory_store = None  # force fresh singleton
        fs_mod.get_memory_path = lambda: mem_path
        assert "Version 1" in fs_mod.load_memory_snapshot()
        mem_path.write_text("- [x] Version 2\n", encoding="utf-8")
        snapshot = fs_mod.load_memory_snapshot()
        assert "Version 2" in snapshot
        assert "Version 1" not in snapshot
    finally:
        fs_mod._memory_store = original_store
        fs_mod.get_memory_path = original_get
