"""TUI-16: nothing of ours stands between the message and the model, and the server reads nothing twice."""

import asyncio
import json
import threading
import time
from types import SimpleNamespace

import pytest

from src.core.context.message_assembly import append_task_message
from src.core.inference.sse_stream_consumer import consume_sse_stream
from src.core.inference.stream_choice import call_with_stream, wants_stream
from src.core.orchestration.graph.nodes import repo_context


class _Lines:
    def __init__(self, *lines):
        self._lines = lines

    def iter_lines(self):
        return iter(self._lines)


def _sent(history):
    return append_task_message(built_messages=[{"role": "system", "content": "s"}], truncated_conversation=history,
                               task_prompt_content="unused", use_native_tools=True)


def test_a_message_that_was_sent_does_not_change_later():
    history = [{"role": "user", "content": "first"}]
    before = _sent(history)
    history += [{"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]}, {"role": "tool", "tool_call_id": "1", "content": "x"}]
    during = _sent(history)
    history += [{"role": "assistant", "content": "done"}, {"role": "user", "content": "second"}]
    after = _sent(history)
    assert during[: len(before)] == before and after[: len(during)] == during
    assert history[0]["content"] == "first"


def test_notes_and_summaries_are_no_tasks():
    from src.core.memory.compaction_marker import serialize_compaction_summary

    note, summary = {"role": "user", "content": "<turn_state>\nx\n</turn_state>"}, serialize_compaction_summary("old things")
    sent = _sent([summary, note, {"role": "assistant", "content": "ok"}, {"role": "user", "content": "go"}])
    assert any(m == note for m in sent) and not any("old things" in str(m["content"]) and "<task>" in str(m["content"]) for m in sent)


def test_the_first_message_does_not_wait_for_a_long_index(tmp_path, monkeypatch):
    go = threading.Event()
    monkeypatch.setattr(repo_context, "_ensure_repo_index", lambda folder: go.wait(10))
    monkeypatch.setattr(repo_context, "_WAIT_FOR_INDEX_S", 0.05)
    monkeypatch.setattr(repo_context, "_PREPARING", {})
    worker = threading.Thread(target=repo_context.prepare_repo_index, args=(str(tmp_path),))
    worker.start()
    while not repo_context._PREPARING:
        time.sleep(0.01)
    started = time.monotonic()
    assert repo_context.build_repo_context_block({"working_dir": str(tmp_path)}, "fix it") == ""
    assert time.monotonic() - started < 2
    go.set()
    worker.join(5)
    assert repo_context._index_is_ready(str(tmp_path))


@pytest.mark.parametrize(("task", "looked_for"), [("fix the sum in the cart", []), ("rename `add_item` please", ["add_item"]), ("readme", ["readme"])])
def test_a_sentence_is_not_looked_for_in_every_file(tmp_path, monkeypatch, task, looked_for):
    from src.tools import repo_read_tools

    seen = []
    monkeypatch.setattr(repo_read_tools, "first_references", lambda name, folder, limit: seen.append(name))
    orchestrator = SimpleNamespace(tool_registry=SimpleNamespace(get=lambda name: None))
    asyncio.run(repo_context._retrieve_context({"task": task, "rounds": 0, "working_dir": str(tmp_path)}, orchestrator))
    assert seen == looked_for


def test_which_servers_stream():
    def agent(choice, **more):
        return SimpleNamespace(stream_responses=choice, **more)

    assert wants_stream(agent("auto"), "basalt", ["tool"]) and not wants_stream(agent("auto"), "basalt", None)
    assert not wants_stream(agent("auto"), "openai", ["tool"]) and not wants_stream(agent("auto", _no_stream=True), "basalt", ["tool"])
    assert wants_stream(agent(True), "openai_compat", None) and not wants_stream(agent(False), "basalt", ["tool"])


def test_a_server_that_cannot_stream_is_asked_in_the_usual_way():
    asked = []

    async def call(**options):
        asked.append(options)
        return {"ok": False, "error": "SSE stream ended before a terminal marker", "text": ""} if options.get("stream") else {"ok": True}

    agent = SimpleNamespace(stream_responses="auto")
    assert asyncio.run(call_with_stream(call, {"stream": True, "model": "m"}, agent)) == {"ok": True}
    assert asked[0]["stream_options"] == {"include_usage": True} and asked[1] == {"model": "m"} and agent._no_stream
    asked.clear()

    async def broken(**options):
        asked.append(options)
        return {"ok": False, "error": "SSE stream ended before a terminal marker", "text": "half an answer"}

    asyncio.run(call_with_stream(broken, {"stream": True}, SimpleNamespace(stream_responses="auto")))
    assert len(asked) == 1


def test_a_complete_answer_instead_of_a_stream_counts():
    body = {"choices": [{"message": {"content": "hi", "tool_calls": [{"id": "1"}], "reasoning_content": "hm"}, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "prompt_tokens_details": {"cached_tokens": 4}}}
    for lines in ([json.dumps(body).encode()], json.dumps(body, indent=1).encode().split(b"\n")):
        answer = consume_sse_stream(_Lines(*lines))
        assert answer == "hi" and answer.error is None and answer.tool_calls == [{"id": "1"}] and answer.reasoning_content == "hm"
        assert answer.usage["prompt_tokens"] == 5 and answer.usage["cache_read_input_tokens"] == 4
    assert consume_sse_stream(_Lines(b"<html>")).error
