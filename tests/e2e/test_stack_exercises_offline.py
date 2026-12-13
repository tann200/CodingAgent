"""Use the production CLI and Pilot with only the model response scripted."""
import json

import pytest

from tests.e2e.test_tui_system_e2e import _CALL_MODEL_TARGETS, _isolate_tui_env, _wait_until
from tests.exercises.catalog import EXERCISES
from tests.exercises.harness import assess, classify_turn, headless_turn, init_repo, missing_tools, seed


@pytest.mark.asyncio
@pytest.mark.parametrize("interface", ["headless", "tui"])
@pytest.mark.parametrize("failure", ["timeout", "incomplete_turn", "missing_toolchain"])
async def test_driver_records_failure_without_raw_output(tmp_path, monkeypatch, interface, failure):
    from tests.e2e import test_stack_exercises_live as driver

    exercise = EXERCISES[0]
    properties = {}
    secret = "synthetic-sensitive-error"
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-test-only")
    monkeypatch.setattr(driver, "missing_tools", lambda _: ["example"] if failure == "missing_toolchain" else [])

    async def failing(*args):
        if failure == "timeout":
            raise TimeoutError(secret)
        raise RuntimeError(secret)

    monkeypatch.setattr(driver, "_drive", failing)
    expected = pytest.skip.Exception if failure == "missing_toolchain" else pytest.fail.Exception
    with pytest.raises(expected) as caught:
        await driver.run_google_exercise(interface, exercise, tmp_path, monkeypatch, properties.__setitem__)
    assert secret not in str(caught.value) and secret not in str(properties)
    assert properties["category"] == failure and properties["interface"] == interface
    assert properties["exercise"] == exercise.id
    if failure == "missing_toolchain":
        assert properties["phase"] == "preflight" and properties["verification"] == "not_run"
    else:
        assert properties["phase"] == "turn" and properties["verification"] == "no_source_change"
        assert len(properties["final_revision"]) == 64


@pytest.mark.parametrize("interface", ["headless", "tui"])
@pytest.mark.parametrize("exercise", EXERCISES[2:], ids=lambda ex: ex.id)
@pytest.mark.asyncio
async def test_scripted_stack(exercise, interface, monkeypatch, tmp_path, capsys):
    import asyncio

    from src.cli.headless_runner import run_headless
    from src.tools.sandbox import sandbox_enforces_fs_and_network
    from tui.tui_src.ui.app import AgentApp

    if missing_tools(exercise):
        pytest.skip("Missing local toolchain")
    if not sandbox_enforces_fs_and_network():
        pytest.skip("Enforced verifier sandbox unavailable")
    _isolate_tui_env(monkeypatch, tmp_path)
    root = tmp_path / "workspace"
    seed(exercise, root)
    init_repo(root)
    name, replacement = next(iter(exercise.solutions.items()))
    replies = iter([
        f"```yaml\nname: read_file\narguments:\n  path: {name}\n```",
        "```yaml\nname: edit_file_atomic\narguments:\n"
        f"  path: {name}\n  old_string: {json.dumps(exercise.files[name].rstrip())}\n"
        f"  new_string: {json.dumps(replacement.rstrip())}\n```",
    ])

    async def scripted(*args, **kwargs):
        content = next(replies, f"Fixed {name}.")
        return {"choices": [{"message": {"role": "assistant", "content": content}}]}

    for target in _CALL_MODEL_TARGETS:
        monkeypatch.setattr(target, scripted)
    if interface == "headless":
        rc = await asyncio.to_thread(run_headless, exercise.prompt, "json", str(root), trusted=True)
        output = capsys.readouterr().out
        turn = headless_turn(rc, output)
        receipt = json.loads(output)["receipt"]
    else:
        app = AgentApp(working_dir=root, trusted=True)
        app.active_role = "full_stack_engineer"
        app._bridge.set_active_role("full_stack_engineer")
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.click("#user_input")
            app.query_one("#user_input").load_text(exercise.prompt)
            await pilot.press("enter")
            assert await _wait_until(pilot, lambda: bool(getattr(app, "_latest_receipt", None)), timeout=60)
            receipt = app._latest_receipt
            turn = classify_turn(receipt, finished=any(r == "assistant" and t for r, t in app._bridge.history))
    report = assess(exercise, root, turn)
    assert report["category"] == "passed", (report, receipt.get("checks_failed"))
    assert ("go_test" if exercise.stack == "go" else "js_tests") in receipt["checks_passed"]
