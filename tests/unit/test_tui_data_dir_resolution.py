"""Unit tests for the TUI data-dir resolution parity with core get_data_dir().

The TUI writes conversation/prompt history under
``_bridge_session._resolve_data_dir()``.  Core ``get_data_dir()`` (which the TUI
itself falls back to) expands ``~`` in ``CODINGAGENT_DATA_DIR``; the TUI resolver
must agree, or the two sides of one session use different data directories.
"""

from __future__ import annotations

from pathlib import Path

import pytest


def test_resolve_data_dir_expands_tilde_and_matches_core(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A '~' CODINGAGENT_DATA_DIR (set programmatically, via .env or a systemd
    unit — none of which shell-expand '~') must resolve to the same
    home-expanded directory on the TUI and core sides.  Bug-hunt probe: the TUI
    returned a literal '~' path relative to cwd while core expanded it."""
    from tui.tui_src.ui import _bridge_session as _bs
    import src.core.paths as core_paths

    tilde_dir = "~/codagent_tilde_probe"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", tilde_dir)
    # Force the dynamic-env branch of _resolve_data_dir: make the cached
    # _AGENT_DIR equal the default sentinel so the first guard is skipped.
    monkeypatch.setattr(_bs, "_AGENT_DIR", _bs._DEFAULT_AGENT_DIR)

    tui_dir = _bs._resolve_data_dir()
    core_dir = core_paths.get_data_dir()

    assert tui_dir == core_dir, (
        "TUI _resolve_data_dir and core get_data_dir must agree on a '~' dir: "
        f"tui={tui_dir!r} core={core_dir!r}"
    )
    assert tui_dir.is_absolute(), f"data dir must be absolute, got {tui_dir!r}"
    assert not str(tui_dir).startswith("~"), (
        f"'~' must be expanded, not kept literally: {tui_dir!r}"
    )
    assert tui_dir == Path(tilde_dir).expanduser()


def test_resolve_data_dir_non_tilde_env_is_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A plain absolute CODINGAGENT_DATA_DIR must still resolve verbatim
    (expanduser is a no-op for it), so the fix does not perturb the common case."""
    from tui.tui_src.ui import _bridge_session as _bs

    plain = tmp_path / "plain_data_dir"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(plain))
    monkeypatch.setattr(_bs, "_AGENT_DIR", _bs._DEFAULT_AGENT_DIR)

    assert _bs._resolve_data_dir() == plain
