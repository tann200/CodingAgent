"""Full-stack TUI + System end-to-end tests.

Exercises the real production stack together without mocking bridge, EventBus,
Orchestrator, tools, approval gates, rollback, or SQLite persistence:

    Textual AgentApp (headless Pilot)
        -> AgentBridge (background worker thread + MessageBus/EventBus)
            -> real Orchestrator + AgentRunner 6-stage loop
                -> real built-in tools (read_file, edit_file, bash)
                -> real ApprovalGate / PermissionPolicy / RollbackManager
                -> real SqliteSessionStore

Only the outbound LLM call is scripted for the deterministic CI tests; a marked
live-Ollama test (``@pytest.mark.ollama`` + ``@pytest.mark.real_llm``) runs the
exact same TUI stack against a real loaded local model.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, List

import pytest
from textual.widgets import Button, Static

from tests.integration.mocks.deterministic_adapter import DeterministicAdapter
from tui.tui_src.ui.app import AgentApp
from tui.tui_src.ui.components import ChatTextArea

_CALL_MODEL_TARGETS = (
    "src.core.orchestration.graph.nodes.frontier_loop_node.call_model",
    "src.core.inference.llm_manager.call_model",
)


def _init_git_repo(ws: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.email", "e2e@local"], cwd=ws, check=True)
    subprocess.run(["git", "config", "user.name", "E2E"], cwd=ws, check=True)
    # Agent state must never be tracked: the production revert flow runs
    # `git stash --include-untracked`, and on Windows a live SQLite
    # session.db cannot be removed while the app holds it (EINVAL), which
    # fails the stash and races the subsequent checkout.
    (ws / ".gitignore").write_text(".codingAgent/\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=ws, check=True)


def _isolate_tui_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Keep TUI history/prefs/sessions/data strictly inside *tmp_path* (never touch host home)."""
    data_dir = tmp_path / "_tui_data"
    sessions_dir = data_dir / "sessions"
    sessions_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("CODINGAGENT_PREFS", str(data_dir / "prefs.json"))
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CODINGAGENT_OFFLINE_TEST_ISOLATION", "1")
    from tui.tui_src.ui import _bridge_session as _bs_mod
    from tui.tui_src.ui._bridge_ui_services import BridgeUiServicesMixin

    monkeypatch.setattr(
        BridgeUiServicesMixin,
        "get_data_dir",
        staticmethod(lambda: data_dir),
    )
    monkeypatch.setattr(
        BridgeUiServicesMixin,
        "get_sessions_dir",
        staticmethod(lambda: sessions_dir),
    )
    monkeypatch.setattr(_bs_mod, "_AGENT_DIR", data_dir)
    monkeypatch.setattr(_bs_mod, "HISTORY_PATH", data_dir / "tui_conversation_history.json")
    try:
        monkeypatch.setattr(
            "src.core.memory.distiller.generate_session_title",
            lambda _msg: "E2E TUI Session",
        )
    except AttributeError:
        pass
    return data_dir


def _bind_scripted_llm(
    monkeypatch: pytest.MonkeyPatch,
    app: AgentApp,
    responses: List[str],
    *,
    scenario_name: str = "tui_e2e",
    on_call: Callable[[int], None] | None = None,
) -> DeterministicAdapter:
    """Attach a scripted adapter to the real Orchestrator created by AgentApp."""
    adapter = DeterministicAdapter(scenarios={scenario_name: responses})
    adapter.set_scenario(scenario_name)
    orch = app._bridge._orchestrator
    assert orch is not None, "AgentBridge failed to construct a real Orchestrator"
    orch.adapter = adapter
    call_idx = {"n": 0}

    async def _scripted_call_model(messages, model=None, provider=None, *args, **kwargs):
        call_idx["n"] += 1
        if on_call is not None:
            on_call(call_idx["n"])
        return adapter.generate(messages, model=model, provider=provider, **kwargs)

    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, _scripted_call_model)
        except AttributeError:
            pass
    return adapter


async def _wait_until(
    pilot: Any,
    predicate: Callable[[], bool],
    *,
    timeout: float = 25.0,
    interval: float = 0.05,
) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        await pilot.pause(interval)
        if predicate():
            return True
    return predicate()


def _submit_chat(app: AgentApp, text: str) -> None:
    ta = app.query_one("#user_input", ChatTextArea)
    ta.load_text(text)
    ta.post_message(ChatTextArea.Submitted(text, ta))


def _collect_chat_text(app: AgentApp) -> str:
    chat_log = app.query_one("#chat_log")
    chunks: list[str] = []
    for widget in chat_log.query(Static):
        try:
            rendered = widget.render()
            chunks.append(str(rendered))
        except Exception:
            pass
    return "\n".join(chunks)


def test_init_git_repo_ignores_agent_state(tmp_path: Path) -> None:
    """The fixture repo must gitignore .codingAgent.

    The production revert flow (session_screen._do_revert) runs
    ``git stash --include-untracked`` before the checkout; when agent
    state is untracked-but-not-ignored, Windows cannot unlink the live
    SQLite session.db while the app holds it (EINVAL), the stash fails,
    and the failure races the subsequent checkout (observed full-gate
    flake in the git-revert e2e test).
    """
    _init_git_repo(tmp_path)
    agent_dir = tmp_path / ".codingAgent"
    agent_dir.mkdir()
    (agent_dir / "session.db").write_text("sqlite-placeholder", encoding="utf-8")
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert ".codingAgent" not in status.stdout


@pytest.mark.asyncio
async def test_tui_e2e_real_read_edit_verify_commit_and_sqlite_persistence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full-stack TUI coding turn: submit via ChatTextArea -> real read/edit/pytest -> SQLite commit."""
    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    # Force /share down the file-export path (never mutate the host clipboard in tests)
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a - b\n", encoding="utf-8")
    (ws / "test_calc.py").write_text(
        "from calc import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    # Switch to operational coding role so workspace_write edits run cleanly.
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")

    scenario = [
        "```yaml\nname: read_file\narguments:\n  path: calc.py\n```",
        (
            "```yaml\nname: edit_file_atomic\narguments:\n  path: calc.py\n"
            '  old_string: "    return a - b"\n'
            '  new_string: "    return a + b"\n'
            "```"
        ),
        "Fixed `add()` in `calc.py` to return `a + b`.",
    ]
    _bind_scripted_llm(monkeypatch, app, scenario, scenario_name="fix_add")

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(app, "Fix add() in calc.py so test_calc.py passes.")

        started = await _wait_until(
            pilot,
            lambda: app.agent_running or len(app._bridge.history) >= 2,
            timeout=10.0,
        )
        assert started, "TUI never dispatched the user prompt to AgentBridge"

        finished = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=30.0,
        )
        assert finished, "Agent turn did not finish within timeout"
        await pilot.pause(0.15)

        # 1. Real workspace file was edited and committed (not rolled back)
        updated = (ws / "calc.py").read_text(encoding="utf-8")
        assert "return a + b" in updated
        assert "return a - b" not in updated

        # 2. Real pytest passes on the edited repo
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ws,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr

        # 3. TUI history & chat_log received the assistant response
        assert any(role == "assistant" and "calc.py" in msg for role, msg in app._bridge.history)
        chat_text = _collect_chat_text(app)
        assert "calc.py" in chat_text

        # 4. Real SQLite session store persisted the conversation
        orch = app._bridge._orchestrator
        assert orch is not None
        store = getattr(orch, "session_store", None)
        assert store is not None
        sessions = store.list_sessions()
        assert len(sessions) >= 1


@pytest.mark.asyncio
async def test_tui_e2e_interactive_bash_approval_deny_and_allow_buttons(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real background Orchestrator blocks on bash permission; clicking Deny in TUI unblocks & blocks execution."""
    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    # Force /share down the file-export path (never mutate the host clipboard in tests)
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "hello.txt").write_text("hi\n", encoding="utf-8")
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")

    canary = ws / "should_not_exist.txt"
    allowed_file = ws / "approved_output.txt"
    # Turn 1: user clicks Deny -> canary must NOT be created.
    _bind_scripted_llm(
        monkeypatch,
        app,
        [
            f"```yaml\nname: bash\narguments:\n  command: python3 -c \"from pathlib import Path; Path('{canary.name}').write_text('pwned')\"\n```",
            "Understood — the shell command was denied.",
        ],
        scenario_name="bash_deny_e2e",
    )

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(app, "Run a shell command to create should_not_exist.txt")

        def _find_button(prefixes: tuple[str, ...]) -> Button | None:
            for btn in app.query(Button):
                bid = btn.id or ""
                if any(bid.startswith(p) for p in prefixes):
                    return btn
            return None

        appeared = await _wait_until(
            pilot,
            lambda: _find_button(("btn_tool_perm_deny_", "btn_bash_deny_")) is not None,
            timeout=20.0,
        )
        assert appeared, "Interactive TUI approval Deny button never mounted for gated bash tool"

        deny_btn = _find_button(("btn_tool_perm_deny_", "btn_bash_deny_"))
        assert deny_btn is not None and deny_btn.id
        deny_btn.scroll_visible(animate=False)
        await pilot.pause(0.05)
        await pilot.click(f"#{deny_btn.id}")
        await pilot.pause(0.1)

        # If denial feedback prompt appears, skip it cleanly
        for btn in list(app.query(Button)):
            if (btn.id or "").startswith("btn_deny_fb_skip_"):
                btn.scroll_visible(animate=False)
                await pilot.pause(0.05)
                btn.press()
                await pilot.pause(0.05)

        finished_deny = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=60.0,
        )
        assert finished_deny, "Agent turn did not finish after clicking Deny"
        assert not canary.exists(), "Denied bash command must NOT have executed on disk"

        # Turn 2: real Allow button approves and executes the sandboxed bash tool
        _bind_scripted_llm(
            monkeypatch,
            app,
            [
                f"```yaml\nname: bash\narguments:\n  command: python3 -c \"from pathlib import Path; Path('{allowed_file.name}').write_text('approved-ok')\"\n```",
                "Approved shell command ran and created approved_output.txt.",
            ],
            scenario_name="bash_allow_e2e",
        )
        _submit_chat(app, "Now create approved_output.txt via bash")
        allow_appeared = await _wait_until(
            pilot,
            lambda: _find_button(("btn_tool_perm_allow_", "btn_bash_allow_")) is not None,
            timeout=20.0,
        )
        assert allow_appeared, "Interactive TUI approval Allow button never mounted for second bash tool"

        allow_btn = _find_button(("btn_tool_perm_allow_", "btn_bash_allow_"))
        assert allow_btn is not None and allow_btn.id
        allow_btn.scroll_visible(animate=False)
        await pilot.pause(0.05)
        await pilot.click(f"#{allow_btn.id}")
        await pilot.pause(0.1)

        finished_allow = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 4,
            timeout=60.0,
        )
        assert finished_allow, "Agent turn did not finish after clicking Allow"
        assert allowed_file.exists(), "Approved bash command should have executed and created approved_output.txt"
        assert "approved-ok" in allowed_file.read_text(encoding="utf-8")
        from tui.tui_src.ui.components import BashBlock

        assert len(list(app.query(BashBlock))) >= 1, "Expected real BashBlock widget mounted in #chat_log"


@pytest.mark.asyncio
async def test_tui_e2e_slash_commands_diff_status_doctor_share_redaction_and_new(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real slash commands via TUI input: /status, /diff, /doctor, /share (secret redaction), /new."""
    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    # Force /share down the file-export path (never mutate the host clipboard in tests)
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "app.py").write_text("X = 1\n", encoding="utf-8")
    _init_git_repo(ws)
    (ws / "app.py").write_text("X = 2\n", encoding="utf-8")

    # Stub doctor diagnosis probe so /doctor runs fast & offline through the real bridge + _doctor_markup
    monkeypatch.setattr(
        "src.cli.doctor_cmd.build_doctor_diagnosis",
        lambda _args: {
            "status": "healthy",
            "system": {"version": "e2e", "python": "3.11", "os": "test", "workdir": str(ws), "git_branch": "main"},
            "hardware": {"ram_gb": 16, "vram_gb": 0, "cpu_cores": 8, "cpu_threads": 8, "machine": "arm64", "recommended_context": {"compact_9b_14b": 32768, "standard_15b_70b": 32768}},
            "sandbox": {"level": "workspace", "available": True, "enforced": True},
            "providers": [{"provider": "ollama", "status": "healthy", "endpoint": "http://127.0.0.1:11434"}],
            "recommendations": [],
        },
    )

    app = AgentApp(working_dir=ws, trusted=True)

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)

        # Seed a secret into conversation history so /share proves end-to-end redaction
        secret_token = "sk-proj-E2E-SUPERSECRETKEY1234567890ABCDEF"
        app._bridge.history.append(("user", f"Check token {secret_token}"))
        app._bridge.history.append(("assistant", f"Using bearer {secret_token}"))

        # 1. /diff displays real git diff against workspace
        _submit_chat(app, "/diff")
        await pilot.pause(0.25)
        assert "app.py" in _collect_chat_text(app)

        # 2. /doctor renders via BridgeUiServicesMixin -> _doctor_markup
        _submit_chat(app, "/doctor")
        rendered_doctor = await _wait_until(
            pilot,
            lambda: "CodingAgent Doctor" in _collect_chat_text(app),
            timeout=10.0,
        )
        assert rendered_doctor, "/doctor output did not render in TUI"

        # 3. /share exports redacted markdown into data_dir (secret MUST be masked!)
        _submit_chat(app, "/share")
        exported = await _wait_until(
            pilot, lambda: bool(list(data_dir.glob("export_*.md"))), timeout=10.0
        )
        assert exported, "/share did not write transcript file into data_dir"
        export_path = next(iter(data_dir.glob("export_*.md")))
        exported_text = export_path.read_text(encoding="utf-8")
        assert secret_token not in exported_text, "/share leaked unredacted secret!"
        assert "REDACTED" in exported_text

        # 4. /new resets bridge history cleanly
        _submit_chat(app, "/new")
        cleared = await _wait_until(pilot, lambda: len(app._bridge.history) == 0, timeout=10.0)
        assert cleared, "/new did not clear conversation history"


@pytest.mark.asyncio
async def test_tui_e2e_mid_run_cancel_recovers_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Triggering force_interrupt mid-run terminates the worker and restores TUI idle state."""
    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    # Force /share down the file-export path (never mutate the host clipboard in tests)
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "demo.py").write_text("VAL = 1\n", encoding="utf-8")
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")

    entered_llm = threading.Event()

    async def _slow_call_model(messages, model=None, provider=None, *args, **kwargs):
        entered_llm.set()
        cancel_ev = kwargs.get("cancel_event") or app._bridge._cancel_event
        for _ in range(100):
            if cancel_ev is not None and cancel_ev.is_set():
                from src.core.errors import TaskCancelledError

                raise TaskCancelledError("Cancelled by TUI E2E test")
            await asyncio.sleep(0.05)
        return {"ok": True, "choices": [{"message": {"role": "assistant", "content": "Late"}}]}

    for target in _CALL_MODEL_TARGETS:
        try:
            monkeypatch.setattr(target, _slow_call_model)
        except AttributeError:
            pass

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(app, "Refactor demo.py")

        reached = await _wait_until(pilot, entered_llm.is_set, timeout=10.0)
        assert reached, "Background worker never reached call_model"

        app._bridge.force_interrupt()
        idle = await _wait_until(pilot, lambda: not app.agent_running, timeout=15.0)
        assert idle, "TUI stayed stuck in agent_running=True after force_interrupt()"
        assert (ws / "demo.py").read_text(encoding="utf-8") == "VAL = 1\n"


@pytest.mark.asyncio
async def test_tui_e2e_real_session_screen_timeline_fork_and_git_revert(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real SessionScreen, TimelineScreen, /fork, and RevertConfirmScreen git revert on disk."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    target = ws / "app.py"
    target.write_text("VERSION = 1\n", encoding="utf-8")
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")
    _bind_scripted_llm(
        monkeypatch,
        app,
        ["Recorded version 1 snapshot."],
        scenario_name="session_modals_e2e",
    )

    from tui.tui_src.ui.screens.session_screen import RevertConfirmScreen, SessionScreen
    from tui.tui_src.ui.screens.timeline import TimelineScreen

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        # Run a real turn so AgentApp persists a real session snapshot with commit v1's git_sha
        _submit_chat(app, "Say hello at version 1")
        done = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=20.0,
        )
        assert done
        app._save_session_snapshot()
        await pilot.pause(0.1)

        # Advance the real git repo to commit v2
        target.write_text("VERSION = 2\n", encoding="utf-8")
        subprocess.run(["git", "add", "app.py"], cwd=ws, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "bump to v2"], cwd=ws, check=True)
        assert target.read_text(encoding="utf-8") == "VERSION = 2\n"

        # /timeline opens real TimelineScreen with the real turn
        _submit_chat(app, "/timeline")
        timeline_open = await _wait_until(
            pilot, lambda: isinstance(app.screen, TimelineScreen), timeout=5.0
        )
        assert timeline_open, "/timeline should push real TimelineScreen"
        await pilot.press("escape")
        await pilot.pause(0.1)
        assert not isinstance(app.screen, TimelineScreen)

        # /fork creates a real forked session
        orig_sid = app._session_id
        _submit_chat(app, "/fork")
        await pilot.pause(0.2)
        assert app._session_id != orig_sid or any(
            "fork" in str(getattr(w, "render", lambda: "")()).lower()
            for w in app.query_one("#chat_log").children
        )

        # /sessions opens real SessionScreen populated from isolated sessions_dir
        _submit_chat(app, "/sessions")
        sessions_open = await _wait_until(
            pilot, lambda: isinstance(app.screen, SessionScreen), timeout=5.0
        )
        assert sessions_open, "/sessions should push real SessionScreen"
        loaded = await _wait_until(
            pilot,
            lambda: isinstance(app.screen, SessionScreen) and len(app.screen._filtered) >= 2,
            timeout=5.0,
        )
        assert loaded, "SessionScreen did not load both original and forked snapshots"
        # Select the v1 snapshot that captured git_sha (accounting for optional "Start new session" row)
        assert isinstance(app.screen, SessionScreen)
        offset = 1 if getattr(app.screen, "_show_new_session", False) else 0
        sha_idx = next(
            i for i, (_p, meta) in enumerate(app.screen._filtered) if meta.get("git_sha")
        )
        app.screen._selected = sha_idx + offset

        # Click Revert -> pushes real RevertConfirmScreen -> click Confirm -> real git checkout v1!
        await pilot.click("#btn_session_revert")
        confirm_open = await _wait_until(
            pilot, lambda: isinstance(app.screen, RevertConfirmScreen), timeout=5.0
        )
        assert confirm_open, "Revert button must push real RevertConfirmScreen"

        await pilot.click("#btn_confirm")
        reverted = await _wait_until(
            pilot,
            # is_file() guard: the revert worker stashes/checks out in a
            # background thread, so the target can transiently not exist
            # mid-checkout — a wait predicate must keep waiting, not raise.
            lambda: target.is_file()
            and target.read_text(encoding="utf-8") == "VERSION = 1\n",
            timeout=10.0,
        )
        assert reverted, "Confirming RevertConfirmScreen should restore app.py to VERSION = 1 via real git"


@pytest.mark.asyncio
async def test_tui_e2e_real_settings_and_setup_screens_and_theme_persist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real SettingsScreen (ctrl+s), SetupScreen (/setup), and /theme persistence."""
    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "readme.txt").write_text("ok\n", encoding="utf-8")
    _init_git_repo(ws)

    from tui.tui_src.ui.features.settings.screen import SettingsScreen
    from tui.tui_src.ui.features.setup.screen import SetupScreen

    app = AgentApp(working_dir=ws, trusted=True)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)

        # Real ctrl+s keybinding opens SettingsScreen; edit a real base_url field and save
        await pilot.press("ctrl+s")
        opened_settings = await _wait_until(
            pilot, lambda: isinstance(app.screen, SettingsScreen), timeout=5.0
        )
        assert opened_settings, "ctrl+s should push real SettingsScreen"
        assert app.screen.query_one("#settings_box") is not None
        assert app.screen.query_one("#field_theme") is not None
        from textual.widgets import Input as _Input

        edited_pid: str | None = None
        for inp in app.screen.query(_Input):
            if (inp.id or "").startswith("baseurl_"):
                inp.value = "http://127.0.0.1:11435"
                edited_pid = (inp.id or "")[len("baseurl_") :]
                break
        await pilot.click("#save_btn")
        closed_settings = await _wait_until(
            pilot, lambda: not isinstance(app.screen, SettingsScreen), timeout=5.0
        )
        assert closed_settings, "Clicking Save should dismiss SettingsScreen"
        if edited_pid is not None:
            saved_ok = await _wait_until(
                pilot,
                lambda: (data_dir / "prefs.json").exists()
                and "11435" in (data_dir / "prefs.json").read_text(encoding="utf-8"),
                timeout=5.0,
            )
            assert saved_ok, f"Expected SettingsScreen Save to persist {edited_pid} base_url to prefs.json"

        # Real /setup opens SetupScreen
        _submit_chat(app, "/setup")
        opened_setup = await _wait_until(
            pilot, lambda: isinstance(app.screen, SetupScreen), timeout=5.0
        )
        assert opened_setup, "/setup should push real SetupScreen"
        assert app.screen.query_one("#setup_box") is not None
        assert app.screen.query_one("#setup_endpoint_input") is not None
        skip_btn = app.screen.query_one("#setup_skip_btn", Button)
        skip_btn.scroll_visible(animate=False)
        await pilot.pause(0.05)
        await pilot.click("#setup_skip_btn")
        closed_setup = await _wait_until(
            pilot, lambda: not isinstance(app.screen, SetupScreen), timeout=5.0
        )
        assert closed_setup, "Clicking Skip/Close should dismiss SetupScreen"

        # Real /theme switches theme and saves to isolated settings store
        _submit_chat(app, "/theme dracula")
        await pilot.pause(0.15)
        assert app.theme == "dracula"
        assert (data_dir / "prefs.json").exists() or app._settings.get("theme") == "dracula"


@pytest.mark.asyncio
async def test_tui_e2e_role_cycle_at_file_picker_undo_compact_and_queue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real Shift+Tab role cycle, @file picker discovery, /queue, /undo, and /compact."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "calculator.py").write_text("def add(a, b): return a + b\n", encoding="utf-8")
    (ws / "notes.md").write_text("# Notes\n", encoding="utf-8")
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    _bind_scripted_llm(
        monkeypatch,
        app,
        ["First answer.", "Second answer."],
        scenario_name="controls_e2e",
    )

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)

        # Real Shift+Tab keybinding toggles planning vs execution mode (priority=True)
        assert getattr(app, "_plan_mode_active", False) is False
        await pilot.press("shift+tab")
        await pilot.pause(0.1)
        assert getattr(app, "_plan_mode_active", False) is True
        assert app.active_role == "strategic"
        await pilot.press("shift+tab")
        await pilot.pause(0.1)
        assert getattr(app, "_plan_mode_active", False) is False
        assert app.active_role == "operational"

        # Real @file picker discovers actual workspace files via real typing into ChatTextArea
        ta = app.query_one("#user_input", ChatTextArea)
        ta.focus()
        await pilot.pause(0.05)
        await pilot.press("@", "c", "a", "l", "c")
        picker_ready = await _wait_until(
            pilot,
            lambda: app._at_picker_active and any("calculator.py" in m for m in app._at_picker_matches),
            timeout=5.0,
        )
        assert picker_ready, f"Expected @calc picker to match calculator.py, got active={app._at_picker_active} matches={app._at_picker_matches}"
        ta.clear()
        await pilot.pause(0.05)

        # Real /queue management
        _submit_chat(app, "/queue follow up on calculator")
        await pilot.pause(0.1)
        assert len(app._queued_messages) == 1
        _submit_chat(app, "/queue ls")
        await pilot.pause(0.1)
        _submit_chat(app, "/queue clear")
        await pilot.pause(0.1)
        assert len(app._queued_messages) == 0

        # Run a real turn, then verify real /compact and /undo
        _submit_chat(app, "Explain calculator.py")
        done = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=20.0,
        )
        assert done

        _submit_chat(app, "/compact")
        await pilot.pause(0.2)

        before_undo = len(app._bridge.history)
        _submit_chat(app, "/undo")
        undo_modal_open = await _wait_until(
            pilot,
            lambda: any(
                b.id == "btn_yes"
                and b.region.width > 0
                and b.region.height > 0
                and app.screen.region.contains_region(b.region)
                for b in app.screen.query(Button)
            ),
            timeout=8.0,
        )
        assert undo_modal_open, "/undo should push the real confirmation modal with #btn_yes"
        await pilot.click("#btn_yes")
        undone = await _wait_until(
            pilot,
            lambda: len(app._bridge.history) < before_undo
            and not any((b.id or "") == "btn_yes" for b in app.screen.query(Button)),
            timeout=8.0,
        )
        assert undone, "Confirming /undo modal should remove the last turn from bridge.history"


@pytest.mark.asyncio
async def test_tui_e2e_real_eventbus_streaming_todo_and_bash_widgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Backend EventBus -> MessageBus -> AgentBridge -> AgentApp renders StreamView, TodoListWidget, BashBlock."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "a.txt").write_text("x\n", encoding="utf-8")
    _init_git_repo(ws)

    from src.core.messaging.event_types import (
        ResponseStreamChunk,
        ToolExecuteFinish,
        ToolExecuteStart,
    )
    from tui.tui_src.ui.components import BashBlock, StreamView, TodoListWidget

    app = AgentApp(working_dir=ws, trusted=True)
    orch = app._bridge._orchestrator
    assert orch is not None

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)

        # Flow real typed streaming chunks over backend EventBus -> MessageBus -> Bridge -> App
        orch.event_bus.publish_typed(ResponseStreamChunk(chunk="Working on ", is_reasoning=False))
        orch.event_bus.publish_typed(ResponseStreamChunk(chunk="the fix...", is_reasoning=False))
        has_stream = await _wait_until(
            pilot, lambda: len(list(app.query(StreamView))) >= 1, timeout=5.0
        )
        assert has_stream, "StreamView did not mount from real backend ResponseStreamChunk events"

        # Flow real manage_todo tool lifecycle over backend EventBus
        orch.event_bus.publish_typed(
            ToolExecuteStart(tool="manage_todo", args={"action": "update"}, tool_call_id="todo_e2e_1")
        )
        todo_payload = json.dumps(
            [
                {"content": "Inspect module", "status": "completed"},
                {"content": "Verify tests", "status": "in_progress"},
            ]
        )
        orch.event_bus.publish_typed(
            ToolExecuteFinish(
                session_update="tool_call_update",
                tool_call_id="todo_e2e_1",
                title="manage_todo",
                status="completed",
                content=todo_payload,
                raw_output={"ok": True, "result": todo_payload},
                workdir=str(ws),
            )
        )
        has_todo = await _wait_until(
            pilot, lambda: len(list(app.query(TodoListWidget))) >= 1, timeout=5.0
        )
        assert has_todo, "TodoListWidget did not mount from real backend ToolExecute* events"

        # Flow real bash tool lifecycle over backend EventBus
        orch.event_bus.publish_typed(
            ToolExecuteStart(tool="bash", args={"command": "pytest -q"}, tool_call_id="bash_e2e_1")
        )
        orch.event_bus.publish_typed(
            ToolExecuteFinish(
                session_update="tool_call_update",
                tool_call_id="bash_e2e_1",
                title="bash",
                status="completed",
                content="2 passed in 0.12s",
                raw_output={"ok": True, "stdout": "2 passed in 0.12s"},
                workdir=str(ws),
            )
        )
        has_bash = await _wait_until(
            pilot, lambda: len(list(app.query(BashBlock))) >= 1, timeout=5.0
        )
        assert has_bash, "BashBlock did not mount from real backend ToolExecute* events"


@pytest.mark.asyncio
async def test_tui_e2e_keyboard_approval_bar_alt_y_and_alt_n_without_mouse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Docked ApprovalBar supports pure-keyboard Alt+N (deny) and Alt+Y (allow) even when #chat_log is scrolled."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "hello.txt").write_text("hi\n", encoding="utf-8")
    _init_git_repo(ws)

    from tui.tui_src.ui.components import ApprovalBar

    app = AgentApp(working_dir=ws, trusted=True)
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")

    canary = ws / "kb_denied.txt"
    allowed_file = ws / "kb_allowed.txt"

    _bind_scripted_llm(
        monkeypatch,
        app,
        [
            f"```yaml\nname: bash\narguments:\n  command: python3 -c \"from pathlib import Path; Path('{canary.name}').write_text('no')\"\n```",
            "Denied via keyboard.",
        ],
        scenario_name="kb_deny_e2e",
    )

    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.pause(0.1)
        # Fill chat_log so inline chat rows would normally scroll off-screen
        chat_log = app.query_one("#chat_log")
        for i in range(20):
            await chat_log.mount(Static(f"Prior line {i}", classes="system_msg"))
        await pilot.pause(0.05)

        bar = app.query_one("#approval_bar", ApprovalBar)
        assert not bar.has_class("visible")

        # Turn 1: Alt+N denies via keyboard without clicking any mouse button
        _submit_chat(app, "Create kb_denied.txt via bash")
        bar_shown = await _wait_until(pilot, lambda: bar.has_class("visible"), timeout=20.0)
        assert bar_shown, "Docked ApprovalBar did not become visible for gated bash tool"
        assert "Approvals: 1" in str(app.query_one("#sb_session").render())

        await pilot.press("alt+n")
        bar_hidden = await _wait_until(pilot, lambda: not bar.has_class("visible"), timeout=5.0)
        assert bar_hidden, "ApprovalBar should hide immediately after Alt+N"
        finished_deny = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=60.0,
        )
        assert finished_deny
        assert "Approvals:" not in str(app.query_one("#sb_session").render())
        assert not canary.exists(), "Alt+N denied bash command must not execute"

        # Turn 2: Alt+Y approves via keyboard and runs real sandboxed bash
        _bind_scripted_llm(
            monkeypatch,
            app,
            [
                f"```yaml\nname: bash\narguments:\n  command: python3 -c \"from pathlib import Path; Path('{allowed_file.name}').write_text('kb-ok')\"\n```",
                "Approved via keyboard.",
            ],
            scenario_name="kb_allow_e2e",
        )
        _submit_chat(app, "Create kb_allowed.txt via bash")
        bar_shown2 = await _wait_until(pilot, lambda: bar.has_class("visible"), timeout=20.0)
        assert bar_shown2, "Docked ApprovalBar did not become visible for second gated bash tool"
        assert "Approvals: 1" in str(app.query_one("#sb_session").render())

        await pilot.press("alt+y")
        finished_allow = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 4,
            timeout=60.0,
        )
        assert finished_allow
        assert "Approvals:" not in str(app.query_one("#sb_session").render())
        assert allowed_file.exists() and allowed_file.read_text(encoding="utf-8") == "kb-ok"


@pytest.mark.asyncio
async def test_tui_e2e_live_thinking_coalescing_scoped_bus_and_session_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ThinkingProcess coalescing + non-negative elapsed, per-app bus isolation, dynamic CODINGAGENT_DATA_DIR, and real session_id persistence."""
    data_dir = tmp_path / "dynamic_data"
    monkeypatch.setenv("CODINGAGENT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("CODINGAGENT_PREFS", str(data_dir / "prefs.json"))
    monkeypatch.setenv("CODINGAGENT_OFFLINE_TEST_ISOLATION", "1")
    monkeypatch.setattr(
        "src.core.memory.distiller.generate_session_title",
        lambda _msg: "Scoped Session",
    )

    ws1 = tmp_path / "repo1"
    ws2 = tmp_path / "repo2"
    ws1.mkdir()
    ws2.mkdir()
    (ws1 / "a.py").write_text("A = 1\n", encoding="utf-8")
    (ws2 / "b.py").write_text("B = 2\n", encoding="utf-8")
    _init_git_repo(ws1)
    _init_git_repo(ws2)

    from src.core.messaging.event_types import ResponseStreamChunk
    from tui.tui_src.ui.components import StreamView, ThinkingProcess

    app1 = AgentApp(working_dir=ws1, trusted=True)
    app2 = AgentApp(working_dir=ws2, trusted=True)

    # Scoped per-bridge EventBus & MessageBus (no shared singleton cross-talk)
    assert app1._bridge._bus is not app2._bridge._bus
    assert app1._bridge._typed_bus is not app2._bridge._typed_bus
    assert app1._bridge._orchestrator is not None
    assert app1._bridge._orchestrator.event_bus is app1._bridge._bus

    _bind_scripted_llm(monkeypatch, app1, ["Done with scoped session."], scenario_name="scoped_sid_e2e")

    async with app1.run_test(size=(120, 30)) as pilot:
        await pilot.pause(0.1)
        # Multiple reasoning chunks coalesce into ONE ThinkingProcess with elapsed >= 0.0
        app1._bridge._bus.publish_typed(ResponseStreamChunk(chunk="Step 1: inspect ", is_reasoning=True))
        app1._bridge._bus.publish_typed(ResponseStreamChunk(chunk="a.py carefully.", is_reasoning=True))
        has_thinking = await _wait_until(
            pilot,
            lambda: len(list(app1.query(ThinkingProcess))) == 1
            and "a.py carefully." in list(app1.query(ThinkingProcess))[0].raw_content,
            timeout=5.0,
        )
        assert has_thinking, "Expected reasoning chunks to coalesce into a single ThinkingProcess"
        tp = list(app1.query(ThinkingProcess))[0]
        assert tp.elapsed >= 0.0, f"ThinkingProcess elapsed must be non-negative, got {tp.elapsed}"

        # Switching to non-reasoning chunk mounts StreamView cleanly
        app1._bridge._bus.publish_typed(ResponseStreamChunk(chunk="Final answer.", is_reasoning=False))
        has_stream = await _wait_until(
            pilot, lambda: len(list(app1.query(StreamView))) >= 1, timeout=5.0
        )
        assert has_stream

        # Real turn persists under app1._session_id in SqliteSessionStore AND writes history inside dynamic CODINGAGENT_DATA_DIR
        _submit_chat(app1, "Check a.py")
        done = await _wait_until(
            pilot,
            lambda: (not app1.agent_running) and len(app1._bridge.history) >= 2,
            timeout=20.0,
        )
        assert done
        store = app1._bridge._orchestrator.session_store
        assert store is not None
        assert app1._session_id in store.list_sessions(), (
            f"Expected turn persisted under app._session_id={app1._session_id}, got {store.list_sessions()}"
        )
        assert (data_dir / "tui_conversation_history.json").exists()

    app2._bridge.cleanup()


@pytest.mark.asyncio
async def test_tui_e2e_oauth_device_flow_modal_renders_and_cancels_cleanly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real DeploymentSelectScreen & OAuthDeviceFlowScreen mount, display code/URI, and cancel cleanly."""
    _isolate_tui_env(monkeypatch, tmp_path)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "x.txt").write_text("ok\n", encoding="utf-8")
    _init_git_repo(ws)

    from tui.tui_src.ui.features.oauth.screen import (
        DeploymentSelectScreen,
        OAuthDeviceFlowScreen,
    )

    app = AgentApp(working_dir=ws, trusted=True)
    async with app.run_test(size=(120, 35)) as pilot:
        await pilot.pause(0.1)

        await app.push_screen(DeploymentSelectScreen())
        await pilot.pause(0.1)
        assert isinstance(app.screen, DeploymentSelectScreen)
        await pilot.press("escape")
        await pilot.pause(0.1)
        assert not isinstance(app.screen, DeploymentSelectScreen)

        modal = OAuthDeviceFlowScreen(
            user_code="ABCD-1234",
            verification_uri="https://github.com/login/device",
            expires_in=900,
        )
        await app.push_screen(modal)
        await pilot.pause(0.1)
        assert isinstance(app.screen, OAuthDeviceFlowScreen)
        assert "ABCD-1234" in str(modal.query_one("#oauth_code", Static).render())
        assert "github.com/login/device" in str(modal.query_one("#oauth_link", Static).render())
        await pilot.press("escape")
        await pilot.pause(0.1)
        assert not isinstance(app.screen, OAuthDeviceFlowScreen)


def _ollama_loaded_model(preferred: str = "qwen3.5:9b") -> str | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=2) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        models = [
            str(m.get("name") or m.get("model") or "")
            for m in (data.get("models") or [])
            if isinstance(m, dict)
        ]
        for m in models:
            if preferred in m:
                return m
        return models[0] if models else None
    except Exception:
        return None


@pytest.mark.real_llm
@pytest.mark.ollama
@pytest.mark.asyncio
async def test_tui_e2e_live_ollama_full_stack_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Live full-stack TUI E2E against a loaded local Ollama model (opt-in marker)."""
    model = _ollama_loaded_model("qwen3.5:9b")
    if not model:
        pytest.skip("No loaded Ollama model found at http://127.0.0.1:11434/api/ps")

    data_dir = _isolate_tui_env(monkeypatch, tmp_path)
    # Force /share down the file-export path (never mutate the host clipboard in tests)
    monkeypatch.setitem(sys.modules, "pyperclip", None)
    ws = tmp_path / "repo"
    ws.mkdir()
    (ws / "greeter.py").write_text(
        'def greet(name: str) -> str:\n    return f"Goodbye, {name}!"\n',
        encoding="utf-8",
    )
    (ws / "test_greeter.py").write_text(
        'from greeter import greet\n\ndef test_greet():\n    assert greet("World") == "Hello, World!"\n',
        encoding="utf-8",
    )
    _init_git_repo(ws)

    app = AgentApp(working_dir=ws, trusted=True)
    app.active_role = "full_stack_engineer"
    app._bridge.set_active_role("full_stack_engineer")

    from src.core.inference.adapters.ollama_adapter import OllamaAdapter

    orch = app._bridge._orchestrator
    assert orch is not None
    adapter = OllamaAdapter()
    adapter.default_model = model
    orch.adapter = adapter
    orch._provider_name = "ollama"

    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause(0.1)
        _submit_chat(
            app,
            'In greeter.py, change "Goodbye" to "Hello" so greet("World") returns "Hello, World!".',
        )

        finished = await _wait_until(
            pilot,
            lambda: (not app.agent_running) and len(app._bridge.history) >= 2,
            timeout=150.0,
            interval=0.2,
        )
        assert finished, "Live Ollama TUI turn did not finish within 150s"
        assert 'Hello, {name}!' in (ws / "greeter.py").read_text(encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=ws,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
