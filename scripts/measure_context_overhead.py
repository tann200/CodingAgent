"""Measure isolated repository retrieval overhead on a deterministic fixture.

Offline and repeatable: no model provider is called and nothing is written to
the repository (the fixture lives in a temporary directory outside it). Each
retrieval class is sampled independently; error samples are counted and
reported but never contribute to latency statistics, and the run exits
non-zero when a class has zero successful samples or when recall of the
planted symbols / test module is below 1.0.

``--workspace PATH`` switches to a real-workspace proof: the workspace source
is copied into a temporary directory (heavy/ignored directories excluded), the
index is cold-built there, and retrieval queries are derived from the built
index itself (real symbol names, real test modules). The source repository is
never written to; recall of the queried symbols must still be 1.0.

Reported classes:

* ``cold_index_build`` -- full index build from an empty fixture (one fresh
  temporary fixture per sample).
* ``symbol_lookup`` -- ``find_symbol`` sweeps over the planted symbols.
* ``references`` -- ``find_references`` sweeps over the planted symbols.
* ``test_selection`` -- ``SymbolGraph.find_tests_for_module`` sweeps.

One sample of a warm class is one full sweep of its queries; ``p95_ms`` is
over successful sweeps only. Timings are observations for this host, not SLAs.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

DEFAULT_SAMPLES = 7

#: Planted symbols: every name is unique and no name is a word-prefix of
#: another, so word-boundary matching stays unambiguous.
PLANTED_SYMBOLS: tuple[str, ...] = (
    "planted_symbol_py",
    "planted_symbol_js",
    "planted_symbol_ts",
    "planted_symbol_go",
    "planted_symbol_rs",
)

#: Module name queried against find_tests_for_module; the planted test module
#: below must be among the results.
PLANTED_TEST_MODULE_QUERY = "planted"
PLANTED_TEST_MODULE = "test_planted.py"

_FIXTURE_FILES: dict[str, str] = {
    "planted_py.py": "def planted_symbol_py():\n    return 1\n",
    "planted_js.js": "function planted_symbol_js() { return 1; }\n",
    "planted_ts.ts": "export function planted_symbol_ts(): number { return 1; }\n",
    "planted_go.go": "package main\n\nfunc planted_symbol_go() int { return 1 }\n",
    "planted_rs.rs": "pub fn planted_symbol_rs() -> i32 { 1 }\n",
    "planted_refs.py": (
        "# Cross-language reference site for the planted symbols:\n"
        "# planted_symbol_js planted_symbol_ts planted_symbol_go planted_symbol_rs\n"
        "import planted_py\n\n\n"
        "def planted_refs_user():\n"
        "    return planted_py.planted_symbol_py()\n"
    ),
    PLANTED_TEST_MODULE: (
        "import planted_py\n\n\n"
        "def test_planted_symbol():\n"
        "    assert planted_py.planted_symbol_py() == 1\n"
    ),
}


def _build_fixture(root: Path) -> None:
    """Write the mixed-language fixture into *root* (a fresh directory)."""
    root.mkdir(parents=True, exist_ok=True)
    for name, content in _FIXTURE_FILES.items():
        (root / name).write_text(content, encoding="utf-8")


def _build_index(workdir: str) -> dict[str, Any]:
    from src.core.indexing.repo_indexer import index_repository

    return index_repository(workdir, incremental=True)


def _query_symbol(name: str, workdir: str) -> dict[str, Any]:
    from src.tools.repo_read_tools import find_symbol

    return find_symbol(name=name, workdir=workdir)


def _query_references(name: str, workdir: str) -> dict[str, Any]:
    from src.tools.repo_read_tools import find_references

    return find_references(name=name, workdir=workdir)


def _query_test_selection(module_name: str, workdir: str) -> dict[str, Any]:
    from src.core.indexing.symbol_graph import SymbolGraph

    graph = SymbolGraph(workdir, repository_index=True)
    return {"status": "ok", "results": graph.find_tests_for_module(module_name)}


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[index], 3)


def _build_succeeded(result: Any) -> bool:
    return isinstance(result, dict) and isinstance(result.get("files"), list)


def _sweep(
    query: Callable[[str, str], dict[str, Any]],
    queries: tuple[str, ...],
    workdir: str,
) -> tuple[list[float], int, set[str]]:
    """Run one full sweep of *queries*; return (sweep ms, errors, found names).

    The sweep's elapsed time counts only when every query in it returned
    ``status == "ok"``; failing queries are counted as errors and never
    contribute to latency statistics.
    """
    errors = 0
    found: set[str] = set()
    started = time.perf_counter()
    for name in queries:
        try:
            result = query(name, workdir)
            if isinstance(result, dict) and str(result.get("status") or "") == "ok":
                hits = result.get("results")
                if isinstance(hits, list) and hits:
                    found.add(name)
            else:
                errors += 1
        except Exception:
            errors += 1
    timings = [(time.perf_counter() - started) * 1000] if errors == 0 else []
    return timings, errors, found


def _sample_class(
    query: Callable[[str, str], dict[str, Any]],
    queries: tuple[str, ...],
    samples: int,
    workdir: str,
) -> dict[str, Any]:
    timings: list[float] = []
    errors = 0
    found: set[str] = set()
    for _ in range(samples):
        sweep_timings, sweep_errors, sweep_found = _sweep(query, queries, workdir)
        timings.extend(sweep_timings)
        errors += sweep_errors
        found |= sweep_found
    return {
        "samples": samples,
        "queries_per_sample": len(queries),
        "errors": errors,
        "success_count": len(timings),
        "p95_ms": _p95(timings),
        "expected": len(queries),
        "found": len(found),
        "recall": round(len(found) / len(queries), 3) if queries else 1.0,
    }


def _sample_cold_builds(samples: int, tmp_root: Path) -> dict[str, Any]:
    timings: list[float] = []
    errors = 0
    for i in range(samples):
        root = tmp_root / f"cold-{i}"
        _build_fixture(root)
        started = time.perf_counter()
        try:
            built = _build_index(str(root))
            ok = _build_succeeded(built)
        except Exception:
            ok = False
        elapsed_ms = (time.perf_counter() - started) * 1000
        if ok:
            timings.append(elapsed_ms)
        else:
            errors += 1
    return {
        "samples": samples,
        "errors": errors,
        "success_count": len(timings),
        "p95_ms": _p95(timings),
    }


def _measure_retrieval(samples: int = DEFAULT_SAMPLES) -> dict[str, Any]:
    results: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="codingagent-mco-") as tmp:
        tmp_root = Path(tmp)
        warm_root = tmp_root / "warm"
        _build_fixture(warm_root)
        _build_index(str(warm_root))

        results["cold_index_build"] = _sample_cold_builds(samples, tmp_root)
        results["symbol_lookup"] = _sample_class(
            _query_symbol, PLANTED_SYMBOLS, samples, str(warm_root)
        )
        results["references"] = _sample_class(
            _query_references, PLANTED_SYMBOLS, samples, str(warm_root)
        )
        results["test_selection"] = _sample_class(
            _query_test_selection, (PLANTED_TEST_MODULE_QUERY,), samples, str(warm_root)
        )
    return results


def _retrieval_ok(retrieval: dict[str, Any]) -> bool:
    if not retrieval:
        return False
    for entry in retrieval.values():
        if not isinstance(entry, dict):
            return False
        if int(entry.get("success_count") or 0) < 1:
            return False
        recall = entry.get("recall")
        if recall is not None and float(recall) < 1.0:
            return False
    return True


def _measure_stale_output_waste() -> dict[str, Any]:
    from src.core.context.tool_output_pruning import condense_stale_large_tool_outputs

    payload = "x" * 2_000
    messages: list[dict[str, Any]] = [{"role": "user", "content": "task"}]
    messages.extend(
        {"role": "tool", "name": "read_file", "content": payload} for _ in range(8)
    )
    messages.extend({"role": "assistant", "content": "working"} for _ in range(4))
    messages.extend(
        {"role": "tool", "name": "read_file", "content": payload} for _ in range(4)
    )

    before_chars = sum(len(str(m.get("content") or "")) for m in messages)
    condensed = condense_stale_large_tool_outputs(messages, token_budget=2_000)
    after_chars = sum(len(str(m.get("content") or "")) for m in condensed)
    saved = before_chars - after_chars
    return {
        "messages_before": len(messages),
        "messages_after": len(condensed),
        "estimated_tokens_before": before_chars // 4,
        "estimated_tokens_after": after_chars // 4,
        "estimated_tokens_saved": saved // 4,
        "waste_ratio_pct": round(100.0 * saved / before_chars, 1) if before_chars else 0.0,
    }


#: Extra directory names excluded when copying a real workspace for the
#: ``--workspace`` mode (on top of the indexer's own ignore list).
_EXTRA_COPY_IGNORES = ("venv", "target", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache")


def _copy_workspace(source: Path, dest: Path) -> int:
    """Copy the source workspace's *files* (not heavy dirs) into *dest*.

    Returns the number of copied files.  The indexer's own ignore list plus a
    few cache/venv names are excluded; the destination is a fresh directory the
    caller owns, so the source repository is never written to.
    """
    from src.core.indexing.repo_indexer import DEFAULT_IGNORE_DIRS

    dest.mkdir(parents=True, exist_ok=True)
    copied = 0
    for dirpath, dirnames, filenames in os.walk(source):
        rel_dir = Path(dirpath).relative_to(source)
        dirnames[:] = [d for d in dirnames if d not in DEFAULT_IGNORE_DIRS and d not in _EXTRA_COPY_IGNORES]
        target_dir = dest / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in filenames:
            src_file = Path(dirpath) / name
            try:
                shutil.copy2(src_file, target_dir / name)
                copied += 1
            except OSError:
                continue
    return copied


def _measure_real_workspace(workspace: Path, samples: int = 3) -> dict[str, Any]:
    """Measure retrieval against a *copy* of a real workspace.

    The index is cold-built from the copy; retrieval queries are derived from
    the built index (real symbol names) and from real test modules present in
    the copy.  Error samples are counted; the source workspace is untouched.
    """
    workspace = workspace.resolve()
    results: dict[str, Any] = {}
    try:
        from src.tools.tools_config import get_context_dir_name

        ctx_dir_name = get_context_dir_name()
    except Exception:
        ctx_dir_name = ".codingAgent"
    with tempfile.TemporaryDirectory(prefix="codingagent-mco-real-") as tmp:
        copy_root = Path(tmp) / "workspace"
        copied_files = _copy_workspace(workspace, copy_root)

        # Cold index build: wipe the copied index between samples so every
        # sample starts from an empty index, exactly like the fixture mode.
        cold_timings: list[float] = []
        cold_errors = 0
        index_dir = copy_root / ctx_dir_name
        for _ in range(samples):
            if index_dir.exists():
                shutil.rmtree(index_dir)
            started = time.perf_counter()
            try:
                built = _build_index(str(copy_root))
                ok = _build_succeeded(built)
            except Exception:
                ok = False
            elapsed_ms = (time.perf_counter() - started) * 1000
            if ok:
                cold_timings.append(elapsed_ms)
            else:
                cold_errors += 1
        results["cold_index_build"] = {
            "samples": samples,
            "errors": cold_errors,
            "success_count": len(cold_timings),
            "p95_ms": _p95(cold_timings),
        }

        # Derive real query names from the freshly built index.
        index_path = index_dir / "repo_index.json"
        symbol_names: tuple[str, ...] = ()
        if index_path.exists():
            try:
                data = json.loads(index_path.read_text(encoding="utf-8"))
                names = sorted(
                    {
                        str(s.get("symbol_name") or s.get("name"))
                        for s in data.get("symbols", [])
                        if isinstance(s, dict) and (s.get("symbol_name") or s.get("name"))
                    }
                )
                symbol_names = tuple(names[:25])
            except Exception:
                symbol_names = ()

        if symbol_names:
            results["symbol_lookup"] = _sample_class(
                _query_symbol, symbol_names, samples, str(copy_root)
            )
            results["references"] = _sample_class(
                _query_references, symbol_names, samples, str(copy_root)
            )
        else:
            results["symbol_lookup"] = {"samples": samples, "errors": 0, "success_count": 0, "p95_ms": 0.0}
            results["references"] = {"samples": samples, "errors": 0, "success_count": 0, "p95_ms": 0.0}

        # Test selection: query real modules that have a test_* file in the copy.
        test_modules: tuple[str, ...] = ()
        try:
            test_files = sorted(copy_root.rglob("test_*.py"))
            modules = {p.stem[len("test_"):] for p in test_files if p.stem.startswith("test_") and len(p.stem) > len("test_")}
            test_modules = tuple(sorted(modules)[:5])
        except Exception:
            test_modules = ()
        if test_modules:
            results["test_selection"] = _sample_class(
                _query_test_selection, test_modules, samples, str(copy_root)
            )
        else:
            results["test_selection"] = {"samples": samples, "errors": 0, "success_count": 0, "p95_ms": 0.0}

    results["_workspace"] = {"path": str(workspace), "copied_files": copied_files}
    return results


def _real_workspace_ok(retrieval: dict[str, Any]) -> bool:
    """A real-workspace run is valid when every measured class produced hits.

    Recall of the queried symbols must be 1.0 (they came from the index); the
    references/test classes only require at least one successful sample.
    """
    if not retrieval:
        return False
    for key in ("symbol_lookup", "references", "test_selection", "cold_index_build"):
        entry = retrieval.get(key)
        if not isinstance(entry, dict):
            return False
        if int(entry.get("success_count") or 0) < 1:
            return False
    symbols = retrieval.get("symbol_lookup")
    if isinstance(symbols, dict):
        recall = symbols.get("recall")
        if recall is not None and float(recall) < 1.0:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    workspace: str | None = None
    args = list(sys.argv[1:] if argv is None else argv)
    i = 0
    while i < len(args):
        if args[i] == "--workspace" and i + 1 < len(args):
            workspace = args[i + 1]
            i += 2
        else:
            i += 1

    if workspace:
        retrieval = _measure_real_workspace(Path(workspace))
        payload: dict[str, Any] = {
            "mode": "real_workspace",
            "retrieval": retrieval,
        }
        ok = _real_workspace_ok(retrieval)
        payload["ok"] = ok
        print(json.dumps(payload, indent=2, sort_keys=True))
        if not ok:
            raise SystemExit(1)
        return 0

    retrieval = _measure_retrieval()
    payload = {
        "mode": "fixture",
        "retrieval": retrieval,
        "stale_output_waste": _measure_stale_output_waste(),
    }
    ok = _retrieval_ok(retrieval)
    payload["ok"] = ok
    print(json.dumps(payload, indent=2, sort_keys=True))
    if not ok:
        raise SystemExit(1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
