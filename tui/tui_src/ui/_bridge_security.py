"""S8: the bridge-side project-setup services.

The TUI's project-setup surface — the one line that announces the profile
the harness found, F6 to change it, and ``/project`` to show where each
point comes from — reaches the backend through this mixin, exactly as S7's
``security_project`` does: a lazy ``_load_backend_module`` adapter, so mock
mode keeps working when the project ``src`` package is unavailable.  The
services live here and not in ``_bridge_ui_services`` because that module
sits at its 800-line ceiling.
"""

from __future__ import annotations

from typing import Any

from ._bridge_protocol import AgentBridgeProtocol
from ._bridge_ui_services import _load_backend_module

_PROFILES = "src.core.security.change_review.profiles"
_PROFILES_PATH = "src/core/security/change_review/profiles.py"
_PREFS = "src.core.user_prefs"
_PREFS_PATH = "src/core/user_prefs.py"
_SETUP = "src.core.security.change_review.setup_questions"
_SETUP_PATH = "src/core/security/change_review/setup_questions.py"


class BridgeSecurityMixin(AgentBridgeProtocol):
    """The project-setup services the TUI needs (S8)."""

    @staticmethod
    def show_settings_notices(show: Any) -> None:
        """What goes wrong with the settings file is said in the window, not only in the log."""
        _load_backend_module(_PREFS, _PREFS_PATH).on_notice = show

    @staticmethod
    def project_setup_notice(workdir: Any) -> Any:
        """S8 items 1 and 3: find the project's profile(s) from the packs,
        the packages and the areas in the code, store them additively, and
        return the detection result plus the assumption line for the one
        line above the input.  The line is empty when the review is off."""
        mod = _load_backend_module(_PROFILES, _PROFILES_PATH)
        result = mod.detect_and_store(workdir)
        note = mod.profile_assumption_note(workdir)
        return {"result": result, "note": note}

    @staticmethod
    def project_provenance(workdir: Any) -> Any:
        """S8 item 4: where each required point of the project comes from
        (found, chosen, always) and since when, for ``/project``."""
        mod = _load_backend_module(_PROFILES, _PROFILES_PATH)
        return mod.provenance(workdir)

    @staticmethod
    def project_setup_questions(workdir: Any, task_text: Any) -> Any:
        """S8 item 2: the questions an empty folder still needs and what the
        task already says — ``(questions, pre_applied)``."""
        mod = _load_backend_module(_SETUP, _SETUP_PATH)
        return mod.setup_questions(workdir, task_text)

    @staticmethod
    def project_setup_apply(workdir: Any, answers: Any, pre: Any) -> Any:
        """S8 item 2: store the answers to the setup questions."""
        mod = _load_backend_module(_SETUP, _SETUP_PATH)
        return mod.apply_setup_answers(workdir, answers, pre)

    @staticmethod
    def project_setup_skip(workdir: Any) -> Any:
        """S8 item 2: ``Esc`` skipped the questions; the project is not
        asked again."""
        mod = _load_backend_module(_SETUP, _SETUP_PATH)
        return mod.skip_setup_questions(workdir)


__all__ = ["BridgeSecurityMixin"]
