from src.core.orchestration.graph.nodes.planning_helpers import (
    hydrate_repo_context_from_index,
)


def test_hydrate_repo_context_from_index_fills_missing_files_and_symbols():
    logged = []
    logger = type(
        "L",
        (),
        {"info": lambda *a, **k: logged.append(a[1] if len(a) > 1 else a[0]), "debug": lambda *a, **k: None},
    )()

    files, symbols, indexed = hydrate_repo_context_from_index(
        working_dir="/tmp/project",
        task="fix bug",
        relevant_files=[],
        key_symbols=[],
        get_symbols_for_task_fn=lambda wd, task, max_results=8: [
            {"file_path": "src/a.py", "name": "foo"},
            {"file_path": "src/b.py", "name": "bar"},
            {"file_path": "src/a.py", "name": "foo"},
        ],
        logger=logger,
    )

    assert files == ["src/a.py", "src/b.py"]
    assert symbols == ["foo", "bar"]
    assert len(indexed) == 3
    assert logged == ["planning_node: hydrated repo context from index (%d files, %d symbols)"]


def test_hydrate_repo_context_from_index_preserves_existing_context():
    logger = type("L", (), {"info": lambda *a, **k: None, "debug": lambda *a, **k: None})()

    files, symbols, indexed = hydrate_repo_context_from_index(
        working_dir="/tmp/project",
        task="fix bug",
        relevant_files=["src/existing.py"],
        key_symbols=["Existing"],
        get_symbols_for_task_fn=lambda wd, task, max_results=8: [{"file_path": "src/a.py", "name": "foo"}],
        logger=logger,
    )

    assert files == ["src/existing.py"]
    assert symbols == ["Existing"]
    assert indexed == []


def test_hydrate_repo_context_from_index_returns_existing_context_on_error():
    logged = []
    logger = type(
        "L",
        (),
        {"info": lambda *a, **k: None, "debug": lambda *a, **k: logged.append(a[1] if len(a) > 1 else a[0])},
    )()

    files, symbols, indexed = hydrate_repo_context_from_index(
        working_dir="/tmp/project",
        task="fix bug",
        relevant_files=["src/existing.py"],
        key_symbols=[],
        get_symbols_for_task_fn=lambda wd, task, max_results=8: (_ for _ in ()).throw(RuntimeError("boom")),
        logger=logger,
    )

    assert files == ["src/existing.py"]
    assert symbols == []
    assert indexed == []
    assert logged == ["planning_node: repo-context hydration failed (non-critical): %s"]
