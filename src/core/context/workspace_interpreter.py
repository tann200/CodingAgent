"""FA26-2 (audit 2026-12-26): shared workspace-interpreter resolver.

Verification, bare-``python`` resolution in ``bash()`` and the turn-1
bootstrap summary must all speak about the PROJECT's interpreter, not
CodingAgent's.  Before this resolver every consumer guessed differently:
verification always used ``sys.executable`` (CA's environment, so a
``src/``-layout project's installed copy got tested instead of the edit and
scratch tests could crash inside CA's own dependencies), the bootstrap text
only knew ``.venv/bin/python`` (Windows models were told to use bare
``python``), and bare ``python`` mapped to CA's interpreter.

One resolver, card order: the workspace venv (``.venv/Scripts/python.exe``,
then ``.venv/bin/python``), then ``sys.executable``.  A workspace venv is
repository-controlled code, so it is used only when the workspace is
trusted (``deferred_init.is_trusted``); the interpreter must pass the same
confinement check Gate 5 applies (``is_workspace_venv_python`` -- resolve-
based, so symlink/junction escapes are rejected).  A trusted venv without
pytest yields ``venv_without_pytest``: callers report ``skipped`` or
``unverified`` -- never a silent fallback to the host pytest.  Paths are
joined lexically (``os.path.abspath``), never resolved: a venv
``python.exe`` trampoline must stay a trampoline.

Cross-package imports are function-local on purpose: this module lives in
``src/core/context`` (a namespace package) and must not trigger the heavy
``src.tools`` package init at import time.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# Card order: the Windows layout first, then the POSIX ones.  The resolver
# is layout-driven, not platform-driven: both layouts are probed on every
# host.
_VENV_PYTHON_CANDIDATES: Tuple[Tuple[str, ...], ...] = (
    (".venv", "Scripts", "python.exe"),
    (".venv", "bin", "python"),
    (".venv", "bin", "python3"),
)

# Stat-only probe roots under the venv root, covering the standard-venv and
# uv layouts on both platforms.
_SITE_PACKAGE_SUBDIRS: Tuple[Tuple[str, ...], ...] = (
    ("Lib", "site-packages"),
    ("Scripts", "Lib", "site-packages"),
    ("lib", "site-packages"),
)


def _workspace_is_trusted() -> bool:
    """Trust gate for repository-controlled interpreter code (local import:
    ``src.core.orchestration`` package init is heavy and may not be loaded
    yet when context building runs)."""
    from src.core.orchestration.deferred_init import is_trusted

    return is_trusted()


def find_workspace_venv_python(workdir: object) -> Optional[str]:
    """Return the workspace venv interpreter as a workdir-relative path
    (``.venv/Scripts/python.exe`` / ``.venv/bin/python`` / ``.venv/bin/python3``),
    or ``None`` when the workspace is untrusted, has no venv, or the
    interpreter fails the Gate-5 confinement check.  Stat-only."""
    if not _workspace_is_trusted():
        return None
    from src.tools._security import is_workspace_venv_python

    wd = Path(str(workdir))
    for parts in _VENV_PYTHON_CANDIDATES:
        rel = "/".join(parts)
        if not (wd / Path(*parts)).is_file():
            continue
        if is_workspace_venv_python(rel, wd):
            return rel
    return None


def workspace_venv_python_abs(workdir: object) -> Optional[str]:
    """Absolute (lexically joined) path of the workspace venv interpreter,
    or ``None``.  Never resolves symlinks: a venv trampoline must stay one."""
    rel = find_workspace_venv_python(workdir)
    if rel is None:
        return None
    return os.path.abspath(os.path.join(str(workdir), rel))


def workspace_venv_has_pytest(workdir: object, venv_rel: str) -> bool:
    """Stat-only probe for pytest inside the workspace venv: never executes
    repository-controlled code just to decide.  Matches the ``pytest``
    package directory and ``pytest-*``/``pytest_*`` dist-info/egg-info
    entries in any standard site-packages layout."""
    wd = Path(str(workdir))
    parts = Path(venv_rel).parts
    venv_root = wd / parts[0] if parts else wd
    search: List[Path] = [venv_root / Path(*sub) for sub in _SITE_PACKAGE_SUBDIRS]
    lib = venv_root / "lib"
    if lib.is_dir():
        try:
            search.extend(sorted(lib.glob("python*/site-packages")))
        except OSError:
            pass
    for site_packages in search:
        if not site_packages.is_dir():
            continue
        try:
            entries = list(site_packages.glob("pytest*"))
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name == "pytest" or name.startswith(("pytest-", "pytest_")):
                return True
    return False


def resolve_test_interpreter(workdir: object) -> Tuple[Optional[str], str]:
    """Return ``(interpreter, source)`` for running the project's tests.

    ``source`` is one of:

    - ``"workspace_venv"`` -- trusted workspace venv with pytest;
      *interpreter* is the lexically-joined absolute path.
    - ``"venv_without_pytest"`` -- trusted workspace venv without pytest;
      *interpreter* is ``None`` and callers must report
      ``skipped``/``unverified`` -- never fall back silently.
    - ``"host"`` -- no usable workspace venv (untrusted or absent);
      *interpreter* is ``sys.executable`` (the historical behaviour).
    """
    venv_rel = find_workspace_venv_python(workdir)
    if venv_rel is None:
        return sys.executable, "host"
    if not workspace_venv_has_pytest(workdir, venv_rel):
        return None, "venv_without_pytest"
    return os.path.abspath(os.path.join(str(workdir), venv_rel)), "workspace_venv"
