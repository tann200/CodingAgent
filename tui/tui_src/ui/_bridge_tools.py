"""BridgeToolsMixin — tool execution, plan, and permission event handlers.

Contains: _on_tool_start, _on_tool_finish, _on_tool_error, _on_delegation_start,
_on_delegation_finish, _on_diff_preview, _on_file_modified, _on_file_deleted,
_on_plan_progress, _on_plan_requested, _on_mcp_server_status,
_on_tool_permission_required, _on_spawn_permission_required,
_on_doom_loop_detected, _on_agent_message, approve_plan, reject_plan,
bash_approved, bash_denied, confirm_file_preview, reject_file_preview.
"""

from __future__ import annotations

import re

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass

from ._bridge_protocol import AgentBridgeProtocol

_ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_MAX_TUI_OUTPUT_CHARS = 100_000

TIER3_PREFIXES = (
    "pip ",
    "pip3 ",
    "curl ",
    "wget ",
    "npm install",
    "npm i ",
    "cargo install",
    "go install",
    "go get",
    "apt ",
    "apt-get ",
    "yum ",
    "dnf ",
    "brew ",
    "sudo ",
    "su ",
    "chmod ",
    "chown ",
    "rm ",
    "del ",
)


class BridgeToolsMixin(AgentBridgeProtocol):
    """Mixin providing tool, plan, file and permission event handlers."""

    def _on_tool_start(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import ToolCallStartEvent, BashApprovalEvent

        tool_name = payload.get("title") or payload.get("tool", "unknown")
        tool_args = payload.get("rawInput") or payload.get("args", {})
        tool_id = payload.get("tool_call_id") or payload.get("toolCallId", "")
        if not isinstance(tool_args, dict):
            tool_args = {}

        # §16.1 — bash tier-3 gate: in real orchestrator mode _check_tier3_approval
        # emits BashApprovalRequired with the gate's exact tool_id. Keep the mock
        # fallback only when running without an orchestrator (MockEngine).
        if tool_name == "bash" and not getattr(self, "_orchestrator", None):
            cmd = tool_args.get("command", "").lower().strip()
            if any(cmd.startswith(p) for p in TIER3_PREFIXES):
                self._post(
                    BashApprovalEvent(
                        tool_id=tool_id, command=tool_args.get("command", "")
                    )
                )
                return

        self._post(
            ToolCallStartEvent(
                tool_name=tool_name, tool_args=tool_args, tool_id=tool_id
            )
        )

    def _on_tool_finish(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import ToolCallFinishEvent

        tool_name = payload.get("title") or payload.get("tool", "unknown")
        tool_id = payload.get("tool_call_id") or payload.get("toolCallId", "")
        if self._shown_already(str(tool_name), str(tool_id)):
            return
        content = payload.get("content", [])
        result_text = ""
        if content and isinstance(content, list) and isinstance(content[0], dict):
            result_text = content[0].get("text", "")

        if not result_text:
            formatted = payload.get("result_formatted")
            if not formatted:
                formatted = payload.get("result")
            if formatted:
                result_text = str(formatted)

        if not result_text:
            raw_output = payload.get("rawOutput") or payload.get("raw_output")
            if raw_output is not None:
                if isinstance(raw_output, dict):
                    raw_result = raw_output.get("result") or raw_output.get("error")
                    if raw_result is None:
                        raw_result = raw_output
                    result_text = str(raw_result)
                else:
                    result_text = str(raw_output)

        if not result_text:
            result_text = "(no output)"
        else:
            result_text = _ANSI_ESCAPE_RE.sub("", result_text)
            if len(result_text) > _MAX_TUI_OUTPUT_CHARS:
                extra = len(result_text) - _MAX_TUI_OUTPUT_CHARS
                result_text = (
                    result_text[:_MAX_TUI_OUTPUT_CHARS]
                    + f"\n... [{extra} characters truncated for display]"
                )
        raw_res_obj = payload.get("result")
        res_dict: dict = raw_res_obj if isinstance(raw_res_obj, dict) else {}
        ok = bool(payload.get("ok", res_dict.get("ok", True)))
        if res_dict.get("ok") is False or res_dict.get("error"):
            ok = False
        self._post(
            ToolCallFinishEvent(
                tool_name=tool_name, tool_id=tool_id, result_text=result_text, ok=ok,
                data=next((d for d in (payload.get("rawOutput"), payload.get("raw_output"), raw_res_obj) if isinstance(d, dict)), None),
            )
        )

    def _on_agent_thought(self, payload: dict) -> None:
        """One finished thought: a line of its own, before the tools that follow it."""
        import time

        from tui.tui_src.ui.bus import DisplayReasoning

        text = _ANSI_ESCAPE_RE.sub("", str(payload.get("text") or ""))
        if text:
            self._post(DisplayReasoning(content=text, start_time=time.monotonic(), complete=True))

    def _shown_already(self, tool_name: str, tool_id: str) -> bool:
        """A tool reports its end with its id, and the loop reports the same call once more without."""
        from tui.tui_src.ui.tool_view import base_name

        name = base_name(tool_name)
        waiting: dict[str, int] = getattr(self, "_finished_calls", None) or {}
        if tool_id:
            waiting[name] = waiting.get(name, 0) + 1
        elif waiting.get(name):
            waiting[name] -= 1
            return True
        self._finished_calls = waiting
        return False

    def _on_tool_error(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import ToolCallErrorEvent

        tool_name = payload.get("title") or payload.get("tool", "unknown")
        tool_id = payload.get("tool_call_id") or payload.get("toolCallId", "")
        if self._shown_already(str(tool_name), str(tool_id)):
            return
        err_msg = str(payload.get("error", "Unknown error"))
        err_msg = _ANSI_ESCAPE_RE.sub("", err_msg)
        if len(err_msg) > _MAX_TUI_OUTPUT_CHARS:
            extra = len(err_msg) - _MAX_TUI_OUTPUT_CHARS
            err_msg = (
                err_msg[:_MAX_TUI_OUTPUT_CHARS]
                + f"\n... [{extra} characters truncated]"
            )
        self._post(
            ToolCallErrorEvent(
                tool_name=tool_name,
                tool_id=tool_id,
                error=err_msg,
            )
        )

    def _on_diff_preview(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import DiffPreviewEvent

        self._post(
            DiffPreviewEvent(
                path=payload.get("path", ""),
                diff=payload.get("diff", ""),
                is_new_file=payload.get("is_new_file", False),
                requires_confirmation=payload.get("requires_confirmation", False),
                preview_id=payload.get("preview_id", ""),
                truncated=bool(payload.get("preview_truncated", False)),
                redacted=bool(payload.get("preview_redacted", False)),
            )
        )

    def _on_file_modified(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import FileModifiedEvent

        self._post(FileModifiedEvent(file_path=payload.get("path", ""), diff=""))

    def _on_file_deleted(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import FileModifiedEvent

        self._post(
            FileModifiedEvent(file_path=f"[deleted] {payload.get('path', '')}", diff="")
        )

    def _on_plan_progress(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import PlanProgressEvent

        # Accept both ACP and legacy schemas (§12.3).
        # Use explicit int() coercion with a guaranteed int fallback so pyright
        # knows step/total are always int (payload values are Any/Unknown).
        _raw_step = (
            payload.get("currentStep")
            if payload.get("currentStep") is not None
            else payload.get("step")
        )
        _raw_total = (
            payload.get("totalSteps")
            if payload.get("totalSteps") is not None
            else payload.get("total")
        )
        step: int = int(_raw_step) if _raw_step is not None else 0
        total: int = int(_raw_total) if _raw_total is not None else 0
        desc = payload.get("stepDescription") or payload.get("description", "")
        self._post(PlanProgressEvent(step=step, total=total, description=desc))

    def _on_plan_requested(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import PlanRequestedEvent

        plan_val = payload.get("plan") if payload.get("plan") is not None else payload.get("plan_text", "")
        if isinstance(plan_val, list):
            lines = []
            for i, step in enumerate(plan_val, 1):
                if isinstance(step, dict):
                    desc = step.get("description") or step.get("task") or step.get("title") or str(step)
                    status = "[x]" if step.get("completed") else "[ ]"
                    lines.append(f"{i}. {status} {desc}")
                else:
                    lines.append(f"{i}. {step}")
            plan_str = "\n".join(lines)
        else:
            plan_str = str(plan_val or "")

        self._post(PlanRequestedEvent(plan_text=plan_str))

    def _on_mcp_server_status(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import McpServerStatusEvent

        self._post(
            McpServerStatusEvent(
                running=payload.get("running", False),
                count=payload.get("count", 0),
                server_names=payload.get("server_names", []),
                has_error=payload.get("has_error", False),
                servers=payload.get("servers"),
            )
        )

    def _on_tool_permission_required(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import ToolPermissionEvent

        self._post(
            ToolPermissionEvent(
                tool=payload.get("tool", "unknown"),
                args=payload.get("args", {}),
                tool_id=payload.get("tool_id", ""),
                action_digest=str(payload.get("action_digest") or ""),
            )
        )

    def _on_bash_approval_required(self, payload: dict) -> None:
        from tui.tui_src.ui.bus import BashApprovalEvent

        self._post(
            BashApprovalEvent(
                tool_id=str(payload.get("tool_id", "")),
                command=str(payload.get("command", "")),
                action_digest=str(payload.get("action_digest") or ""),
            )
        )

    def _on_doom_loop_detected(self, payload: dict) -> None:
        """PERM-W3: forward doom-loop detection to TUI for user confirmation."""
        from tui.tui_src.ui.bus import DoomLoopEvent

        self._post(
            DoomLoopEvent(
                tool_name=str(payload.get("tool") or payload.get("tool_name", "")),
                fingerprint=str(payload.get("fingerprint", "")),
                count=int(payload.get("count", 3)),
                tool_id=str(payload.get("tool_id", "")),
            )
        )

    def _on_agent_message(self, payload: dict) -> None:
        """CP-15: route send_user_message bus events to the chat panel.

        ``send_user_message`` publishes ``agent.message`` with keys:
          message, attachments, status ("normal" | "proactive").
        Route as AgentFinalResponse so the chat panel renders it immediately.
        """
        from tui.tui_src.ui.bus import AgentFinalResponse

        text = payload.get("message", "")
        if text:
            self._post(AgentFinalResponse(content=text))

    def _on_waiting_for_user(self, payload: dict) -> None:
        """Route ``agent.waiting_for_user`` (``ask_user`` tool) to the TUI prompt bar."""
        from tui.tui_src.ui.bus import AskUserEvent

        raw_choices = payload.get("choices") or []
        choices = [str(c) for c in raw_choices if c is not None]
        question = str(payload.get("raw_question") or payload.get("question") or "")
        request_id = str(payload.get("request_id") or "")
        self._post(
            AskUserEvent(
                question=question,
                choices=choices,
                request_id=request_id,
            )
        )

    def submit_user_answer(
        self, answer: str, request_id: str = "", cancelled: bool = False
    ) -> None:
        """Publish the operator's reply to unblock ``ask_user``."""
        self._bus.publish(
            "user.response",
            {
                "request_id": request_id,
                "answer": answer,
                "cancelled": bool(cancelled),
            },
        )

    # ── Plan approval ─────────────────────────────────────────────────────

    def approve_plan(self) -> None:
        from src.core.messaging.event_types import PreviewConfirmed

        if self._orchestrator:
            self._orchestrator.approve_plan()
        self._bus.publish_typed(PreviewConfirmed(preview_id="plan"))

    def reject_plan(self) -> None:
        from src.core.messaging.event_types import PreviewRejected

        if self._orchestrator:
            self._orchestrator.reject_plan()
        self._bus.publish_typed(PreviewRejected(preview_id="plan"))

    def current_session_id(self) -> str:
        """Return the orchestrator's current task/session ID for gate binding."""
        orch = getattr(self, "_orchestrator", None)
        if orch is None:
            return ""
        try:
            getter = getattr(orch, "get_current_task_id", None)
            task_id = getter() if callable(getter) else getattr(orch, "_current_task_id", None)
            return str(task_id or getattr(orch, "session_id", None) or "")
        except Exception:
            return ""

    def bash_approved(
        self, tool_id: str, session_id: str = "", action_digest: str = ""
    ) -> None:
        from src.core.messaging.event_types import BashApprovalGranted, PreviewConfirmed

        self._bus.publish_typed(
            BashApprovalGranted(
                tool_id=tool_id,
                session_id=session_id,
                action_digest=action_digest,
            )
        )
        # Legacy preview event for backwards-compat
        self._bus.publish_typed(PreviewConfirmed(preview_id=tool_id))

    def bash_denied(
        self, tool_id: str, session_id: str = "", action_digest: str = ""
    ) -> None:
        from src.core.messaging.event_types import BashApprovalDenied, PreviewRejected

        self._bus.publish_typed(
            BashApprovalDenied(
                tool_id=tool_id,
                session_id=session_id,
                action_digest=action_digest,
            )
        )
        # Legacy preview event for backwards-compat
        self._bus.publish_typed(PreviewRejected(preview_id=tool_id))

    def confirm_file_preview(self, path: str, *, preview_id: str = "") -> None:
        """User accepted the diff preview for a file write — resolve the gate.

        Publishes ``preview.confirmed`` with a ``path`` key so that
        ``PreviewCoordinator._on_confirmed`` can resolve the threading.Event
        gate registered in ``file_tools.register_preview_gate()``.
        """
        from src.core.messaging.event_types import PreviewConfirmed

        self._bus.publish_typed(PreviewConfirmed(preview_id=preview_id or path, path=path))

    def reject_file_preview(self, path: str, *, preview_id: str = "") -> None:
        """User rejected the diff preview for a file write — resolve the gate.

        Publishes ``preview.rejected`` with a ``path`` key so that
        ``PreviewCoordinator._on_rejected`` can set the rejected flag in
        ``file_tools._preview_rejected`` and unblock the gate.
        """
        from src.core.messaging.event_types import PreviewRejected

        self._bus.publish_typed(PreviewRejected(preview_id=preview_id or path, path=path))


def update_words() -> str:
    """One line when a newer release exists (TUI-19)."""
    from src.core.releases import update_words as ask

    return ask()


# ── Files of the project for the ``@`` list (TUI-35) ──────────────────────


def project_files(workdir: Any) -> list[str]:
    from src.core.indexing.project_files import project_files as read_names

    return read_names(workdir)


def best_matches(names: list[str], words: str, most: int) -> list[str]:
    from src.core.indexing.project_files import best_matches as rank

    return rank(names, words, most)
