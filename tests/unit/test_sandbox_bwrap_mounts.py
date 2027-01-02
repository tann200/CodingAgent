"""TOOL-H1 (2026-11-09 tools audit §4): bwrap container mount isolation for
non-standard Python runtimes.  The bwrap prefix must ro-bind the active
interpreter environment and base prefix when they sit outside the standard
system directories, keep ``/opt`` in the read-only system mount list, and
create ``--dir`` before ``--bind`` for /tmp-rooted working directories.

Added under the Nov 3/Nov 9 DP-10 revalidation (2027-01-02): the mechanism
was confirmed in source (``src/tools/sandbox.py`` mount list, prefix loop
and ``--dir``-before-``--bind`` ordering) but had no dedicated regression
test.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from src.tools.sandbox import _build_bwrap_args

_STANDARD_BASES = ("/usr", "/lib", "/lib64", "/bin", "/sbin", "/opt")


def _is_nonstandard(prefix: str) -> bool:
    """Mirror the source contract: an existing prefix outside the standard
    system directory bases must be ro-bound into the container."""
    if not prefix:
        return False
    p_res = str(Path(prefix).resolve())
    return Path(p_res).exists() and not any(
        p_res == base or p_res.startswith(base + "/") for base in _STANDARD_BASES
    )


def test_bwrap_ro_binds_nonstandard_python_prefixes() -> None:
    args = _build_bwrap_args(Path.cwd(), "workspace")
    assert "--ro-bind" in args
    for prefix in (sys.prefix, getattr(sys, "base_prefix", None)):
        if _is_nonstandard(prefix or ""):
            p_res = str(Path(prefix).resolve())
            assert p_res in args, f"non-standard prefix {p_res} not ro-bound"


def test_bwrap_keeps_opt_in_readonly_mount_list() -> None:
    args = _build_bwrap_args(Path.cwd(), "workspace")
    # /opt stays in the read-only system directory list; it is mounted when
    # the host has it (the audit's non-standard-runtime scenario).
    if Path("/opt").exists():
        assert "/opt" in args


@pytest.mark.skipif(os.name != "posix", reason="POSIX /tmp path ordering")
def test_bwrap_dir_precedes_bind_for_tmp_rooted_cwd() -> None:
    cwd = Path("/tmp/ca-bwrap-order-probe")
    args = _build_bwrap_args(cwd, "workspace")
    cwd_str = str(cwd.resolve())
    if not cwd_str.startswith("/tmp/"):
        pytest.skip("resolve() moved the probe cwd outside /tmp/")
    dir_positions = [
        i for i, a in enumerate(args)
        if a == "--dir" and i + 1 < len(args) and args[i + 1] == cwd_str
    ]
    bind_positions = [
        i for i, a in enumerate(args)
        if a == "--bind" and i + 1 < len(args) and args[i + 1] == cwd_str
    ]
    assert dir_positions, "no --dir created for the /tmp-rooted cwd"
    assert bind_positions, "no --bind for the cwd"
    assert dir_positions[0] < bind_positions[0]
