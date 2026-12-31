"""What the message box needs from the backend: the files for ``@`` (TUI-35)."""

from __future__ import annotations

from typing import Any

from ._bridge_ui_services import _load_backend_module

_FILES, _FILES_PATH = "src.tools.project_files", "src/tools/project_files.py"


def project_files(workdir: Any) -> list[str]:
    return list(_load_backend_module(_FILES, _FILES_PATH).project_files(workdir))


def best_matches(names: list[str], words: str, most: int) -> list[str]:
    return list(_load_backend_module(_FILES, _FILES_PATH).best_matches(names, words, most))
