"""FA26-11: scope a pytest re-run to the test files the cache actually names.

``run_tests(use_last_failed=True)`` used to run ``pytest --lf --co`` over the
whole repository.  Two failure modes, one root:

* any test file that cannot be imported (a missing optional package) becomes a
  collection error, so verification reported "Failed to collect last-failed
  tests" and rolled back good work;
* the pytest run rewrote the tracked ``.pytest_cache/v/cache/lastfailed``, so
  the revision check reported ``workspace_changed``.

This module reads that cache as JSON and returns the test FILES it names that
still exist inside the workspace.  The caller runs only those files with
``-p no:cacheprovider``, which leaves the cache untouched.  A named file that
exists but cannot be imported is still run and still reported -- the scope fix
must never turn a broken file into a silent skip.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

_LASTFAILED_RELPATH = ".pytest_cache/v/cache/lastfailed"


def last_failed_test_files(workdir: "str | Path") -> List[str]:
    """Return the workspace-relative test files named by the lastfailed cache.

    Cache keys are pytest node ids (``tests/test_a.py::test_a``) or bare file
    paths.  Keys that escape the workspace, name a missing path, or arrive in a
    malformed cache are dropped; duplicates collapse to one file.  An existing
    named file is always kept, importable or not.
    """
    root = Path(workdir)
    try:
        data = json.loads((root / _LASTFAILED_RELPATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []

    root_resolved = root.resolve()
    files: List[str] = []
    seen: set = set()
    for node_id in data:
        if not isinstance(node_id, str) or not node_id:
            continue
        rel = node_id.split("::", 1)[0]
        if not rel or rel in seen:
            continue
        target = (root / rel).resolve()
        # Fail closed on escapes and anything outside the workspace; a named
        # file that exists is kept even when it cannot be imported.
        if not target.is_relative_to(root_resolved) or not target.is_file():
            continue
        seen.add(rel)
        files.append(Path(rel).as_posix())
    return files
