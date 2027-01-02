import threading

import pytest

from src.tools.todo_tools import manage_todo, _todo_json_path, _todo_path


@pytest.fixture(autouse=True)
def ticketing_plugin_enabled(monkeypatch):
    """AU-3 seam: ``manage_todo``'s create accepts ticket dicts only when
    the ticketing plugin is named in ``plugin_tools``.  This file lives in
    the plugin's world (ticket-dict steps), so enable it file-wide;
    plain-string tests behave identically in both modes.  The real ``get``
    is wrapped so other config keys keep their real values.
    """
    from src.core import config_loader

    real_get = config_loader.get

    def fake_get(key, default=None, *args, **kwargs):
        if key == "plugin_tools":
            return ["src.plugins.ticketing"]
        return real_get(key, default, *args, **kwargs)

    monkeypatch.setattr(config_loader, "get", fake_get)


def test_atomic_save_and_read(tmp_path):
    workdir = tmp_path
    # Create a TODO list
    res = manage_todo(
        "create", str(workdir), steps=["a", "b", "c"], depends_on=[[], [0], [1]]
    )
    assert res["status"] == "ok"

    # Read it back
    r = manage_todo("read", str(workdir))
    assert r["status"] == "ok"
    assert r["total"] == 3

    # Check files exist
    assert _todo_json_path(str(workdir)).exists()
    assert _todo_path(str(workdir)).exists()


def test_concurrent_writes(tmp_path):
    workdir = tmp_path

    def writer(i):
        for _ in range(5):
            manage_todo(
                "create", str(workdir), steps=[f"task-{i}-{_}"], depends_on=[[]]
            )

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Final read should succeed and produce a valid list
    r = manage_todo("read", str(workdir))
    assert r["status"] == "ok"
    # At least one list exists
    assert r["total"] >= 1


def test_create_rejects_out_of_range_dep(tmp_path):
    workdir = tmp_path
    # depends_on references index 5 which is out of range for 2 steps
    res = manage_todo("create", str(workdir), steps=["a", "b"], depends_on=[[], [5]])
    assert res["status"] == "error"
    assert "out-of-range" in res["error"] or "out of range" in res["error"]


def test_create_rejects_cycle(tmp_path):
    workdir = tmp_path
    # Simple 2-node cycle: 0 -> 1, 1 -> 0
    res = manage_todo("create", str(workdir), steps=["a", "b"], depends_on=[[1], [0]])
    assert res["status"] == "error"
    assert "cycle" in res["error"]


def test_threaded_concurrent_create_and_check(tmp_path):
    workdir = tmp_path

    # Start by creating an initial list of steps
    res = manage_todo(
        "create",
        str(workdir),
        steps=["s1", "s2", "s3", "s4"],
        depends_on=[[], [0], [1], [2]],
    )
    assert res["status"] == "ok"

    stop = False

    def creator():
        # Repeatedly create small lists
        for i in range(10):
            manage_todo(
                "create",
                str(workdir),
                steps=[f"c{i}-a", f"c{i}-b"],
                depends_on=[[], [0]],
            )

    def checker():
        # Repeatedly mark next available step as done if any
        for _ in range(20):
            cur = manage_todo("read", str(workdir))
            if cur["total"]:
                # try to check step 0 if exists
                try:
                    manage_todo("check", str(workdir), step_id=0)
                except Exception:
                    pass

    threads = []
    for _ in range(3):
        threads.append(threading.Thread(target=creator))
        threads.append(threading.Thread(target=checker))

    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Final read should succeed and produce a valid list structure
    r = manage_todo("read", str(workdir))
    assert r["status"] == "ok"
    assert isinstance(r.get("steps", []), list)


# ---------------------------------------------------------------------------
# SEC23-M4: model-written secrets must never persist to the artifacts
# ---------------------------------------------------------------------------


def _secret() -> str:
    # Matches the nvidia NIM provider pattern (nvapi- + 20+ chars).
    return "nvapi-AAAA1111BBBB2222CCCC3333"


def test_create_redacts_secrets_in_steps_goal_and_sidecar(tmp_path):
    secret = _secret()
    res = manage_todo(
        "create",
        str(tmp_path),
        goal=f"Deploy with token {secret}",
        steps=[
            {
                "description": f"Deploy using {secret}",
                "acceptance_criteria": ["deploy succeeds"],
                "verify": [f"curl -H 'Authorization: Bearer {secret}' https://example.invalid"],
            },
        ],
    )
    assert res["status"] == "ok"

    ctx = tmp_path / ".codingAgent"
    blobs = {
        "todo.json": (ctx / "todo.json").read_text(encoding="utf-8"),
        "TODO.md": (ctx / "TODO.md").read_text(encoding="utf-8"),
        "todo_goal.txt": (ctx / "todo_goal.txt").read_text(encoding="utf-8"),
    }
    for name, blob in blobs.items():
        assert secret not in blob, f"secret leaked into {name}"
        assert "[REDACTED]" in blob, f"no redaction marker in {name}"


def test_save_redacts_block_reason_without_mutating_caller_data(tmp_path):
    # The block reason is model-influenced (it quotes rejected verify
    # commands); it must be redacted on disk while the caller's in-memory
    # structures keep their original values (redact_data copies).
    secret = _secret()
    steps = [
        {
            "description": "d",
            "acceptance_criteria": ["ok"],
            "verify": ["true"],
        }
    ]
    res = manage_todo("create", str(tmp_path), steps=steps)
    assert res["status"] == "ok"

    reason = f"verify commands rejected as non-exact shell: rm -rf . && echo {secret}"
    res = manage_todo("block", str(tmp_path), step_id=0, reason=reason)
    assert res["status"] == "ok"

    raw = (tmp_path / ".codingAgent" / "todo.json").read_text(encoding="utf-8")
    assert secret not in raw
    assert "[REDACTED]" in raw
    # Caller's list is untouched by the save-side redaction.
    assert steps[0]["description"] == "d"
