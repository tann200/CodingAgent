"""AppSlashCommandsMixin — all /-command handlers for AgentApp.

Extracted from ``tui/src/ui/app.py`` (lines 115–137, 1916–2754) to reduce
AgentApp to a ≤400-line core.
"""

from __future__ import annotations

import asyncio
from difflib import get_close_matches
from typing import Any

from rich.markup import escape
from textual import on
from textual.widgets import Label, Static

from .events import SlashCommand
from .logging import get_logger

from ._app_protocol import AgentAppProtocol
from ._slash_model_commands_mixin import _SlashModelCommandsMixin
from ._slash_session_commands_mixin import _SlashSessionCommandsMixin
from .components.chat_input import SLASH_COMMANDS
from .slash_command_registry import resolve_simple_slash_handler

logger = get_logger("app_slash")

SLASH_HELP = """\
Available commands:

Task
  /interrupt       stop the running task (Esc twice)
  /queue [ls|pop|clear|<text>]   follow-up tasks, run one after the other
  /continue        go on with the previous task
  /unfinished [N]  list work that was not finished, or go on with number N
  /tasks           the to-do list of the agent (also in the sidebar)
  /status          what is running, with which model and settings

Project
  /project [folder]   the setup of this project, or open another project

Changes
  /diff            what was changed in the project
  /notes           the test notes of the last run
  /security-review [folder]   the S1 to S3 review of the current change or a folder, read-only
  /revert [id]     list saved states of the project, or go back to one
  /undo            remove your last message from the conversation
  /worktree [list|create|remove <id>]   work in a separate copy of the project

Conversation
  /new             start a new conversation (also /reset)
  /clear           empty the screen; the conversation goes on
  /compact         shorten the conversation to free context
  /sessions        open a saved conversation
  /timeline        jump to a message
  /fork, /rename <name>     copy or name this conversation
  /copy [code [N]|all]      copy the last answer, a code block or everything
  /share, /export           the conversation as Markdown

Model
  /model [n]       list the models, or choose one (also /models)
  /provider [n]    list the providers, or choose one
  /fast            choose the smallest model
  /thoughts        show or hide the thoughts of the model
  /reasoning [off|low|medium|high|unset]   how much the model thinks (also /effort, /thinking)

Setup
  /settings        providers, API keys, models, autonomy, display
  /setup           connect a model server on this computer
  /doctor          find problems with the setup
  /theme [name]    colors
  /mcp             open the MCP server screen; or: list | add <name> <cmd…> | status | approve
  /turbo [on|off]  run commands without asking, until you switch it off
  /skills [name]   list the skills; run one with /<skill-name> <task> (also /skill)
  /security [all|diff|secrets|sast|deps] [path]   look for security problems

/help shows this list, /quit (or /exit) ends the program."""


class AppSlashCommandsMixin(_SlashModelCommandsMixin, _SlashSessionCommandsMixin):
    """Slash-command dispatcher and individual command implementations.

    Expects the host class to expose:
    - ``self._bridge`` (AgentBridge)
    - ``self._settings`` (SettingsStore)
    - ``self.agent_running``, ``self.active_role``, ``self.total_tokens``,
      ``self.context_window`` (reactives)
    - ``self._last_task_text`` (str)
    - ``self._continue_state`` (dict | None)
    - ``self._worktree_mgr`` (GitWorktreeManager, optional)
    - ``self._clear_chat_panel``, ``self._reset_sidebar``, ``self._save_session_snapshot``
    - ``self._mount_chat_widget``, ``self._finalize_stream``
    - ``self.query_one``, ``self.notify``, ``self.push_screen``
    - ``self.action_quit_app``, ``self.action_open_settings``, ``self.action_open_sessions``
    """

    # ── Slash command dispatcher (§11) ────────────────────────────────────

    @on(SlashCommand)
    async def handle_slash_command(self: AgentAppProtocol, event) -> None:
        cmd = event.command.lower()
        args = event.args.strip()
        logger.info(f"Slash command: /{cmd} {args}")

        if cmd == "help":
            w = Static(SLASH_HELP, classes="system_msg help_msg", markup=False)
            await self._mount_chat_widget(w)

        elif cmd == "clear":
            self._clear_chat_panel()
            self.notify("Chat cleared")

        elif cmd in ("new", "reset"):
            if self.agent_running:
                self.notify("Wait for the current task to finish or interrupt it first", severity="warning")
                return
            self._save_session_snapshot()
            self._bridge.clear_history()
            self._clear_chat_panel()
            self._reset_sidebar()
            self._session_custom_title = None
            try:
                import uuid as _uuid

                self._session_id = str(_uuid.uuid4())[:8]
                self.sub_title = ""
            except Exception:
                pass
            self._bridge.start_new_session()
            self.notify("New session started")

        elif cmd == "compact":
            self.notify("Compacting context…", severity="information")
            compacted = self._bridge.compact_context()
            if compacted:
                msg = "Context compacted — context window freed."
                divider = Static(
                    "[dim]══════════════ Compaction ══════════════[/]",
                    classes="system_msg compaction_divider",
                    markup=True,
                )
                await self._mount_chat_widget(divider)
                w = Static(f"[dim]{msg}[/]", classes="system_msg", markup=True)
            else:
                msg = "Context compaction failed or nothing to compact — see logs for details."
                self.notify(msg, severity="warning")
                w = Static(f"[bold yellow]{msg}[/]", classes="system_msg", markup=True)
            await self._mount_chat_widget(w)

        elif cmd == "continue":
            if self.agent_running:
                self.notify("Task already running", severity="warning")
            elif not self._last_task_text:
                self.notify("No previous task to continue", severity="warning")
            else:
                self._bridge.restore_and_continue(
                    self._last_task_text, self._continue_state
                )

        elif cmd == "undo":
            if self.agent_running:
                self.notify(
                    "Cannot undo while agent is running — use /interrupt first",
                    severity="warning",
                )
            else:
                await self._slash_undo_with_confirm()

        elif cmd == "revert":
            await self._slash_revert(args)

        elif cmd == "interrupt":
            self._bridge.force_interrupt()
            self.notify("Interrupt signal sent")

        elif cmd == "status":
            st = self._bridge.get_status()
            pol_info = ""
            p = st.get("policy")
            if isinstance(p, dict) and p:
                pol_info = (
                    f"  Policy Tier: [bold cyan]{str(p.get('policy_tier', '—')).upper()}[/]\n"
                    f"  Flat Toolset:{p.get('toolset_name', '—')} ({p.get('tool_limit', '—')} tools)\n"
                    f"  Verify Mode: {p.get('verification_mode', '—')} (SHA-256 deduplicated)\n"
                    f"  Parallel:    {p.get('max_parallel_reads', 1)} read waves\n"
                    f"  Turn Limit:  {p.get('turn_limit', '—')} turns\n"
                    f"  Output Cap:  {p.get('tool_output_max_chars', 24_000):,} chars\n"
                )

            prov_str = ""
            if st.get("provider") or st.get("model"):
                prov_str = (
                    f"  Provider:    [bold]{escape(str(st.get('provider') or '—'))}[/]\n"
                    f"  Model:       [cyan]{escape(str(st.get('model') or '—'))}[/]\n"
                )

            used_in, used_out = (int(getattr(self, name, 0) or 0) for name in ("_session_input_tokens", "_session_output_tokens"))
            route_str = f"  Used so far: {used_in:,} in, {used_out:,} out\n"
            r = st.get("route")
            if isinstance(r, dict) and r:
                ep = r.get("endpoint") or {}
                dest = r.get("destination") or {}
                cred = r.get("credential") or {}
                perm = r.get("permission_mode") or {}
                size = r.get("context") or {}
                if ep.get("value"):
                    route_str += (
                        f"  Endpoint:    {escape(str(ep['value']))} "
                        f"({escape(str(dest.get('value', 'unknown')))}, from {escape(str(ep.get('source', 'none')))})\n"
                    )
                else:
                    route_str += f"  Destination: {escape(str(dest.get('value', 'unknown')))}\n"
                if str(size.get("value") or "").isdigit():
                    route_str += f"  Context:     {int(size['value']):,} tokens ({escape(str(size.get('detail')))})\n"
                route_str += (
                    f"  Credential:  {escape(str(cred.get('value', 'unknown')))} "
                    f"({escape(str(cred.get('source', 'none')))})\n"
                )
                route_str += (
                    f"  Permission:  {escape(str(perm.get('value', 'workspace_write')))} "
                    f"({escape(str(perm.get('source', 'default')))}) | "
                    f"Workspace: {'trusted' if r.get('trusted') else 'untrusted'}\n"
                )
                if r.get("error"):
                    route_str += f"  [bold red]Config Err:  {escape(str(r['error']))}[/]\n"
                for ig in r.get("ignored") or []:
                    route_str += (
                        f"  [yellow]Ignored:[/]     {escape(str(ig.get('key', '')))} "
                        f"from {escape(str(ig.get('source', '')))} "
                        f"({escape(str(ig.get('reason', '')))})\n"
                    )

            w = Static(
                f"[bold]CodingAgent Status[/]\n"
                f"  Running:     {'yes' if self.agent_running else 'no'}\n"
                f"  Task ID:     {escape(str(st['task_id']))}\n"
                f"{prov_str}"
                f"{route_str}"
                f"{pol_info}"
                f"  Role:        {escape(str(self.active_role))}\n"
                f"  Tokens:      {self.total_tokens:,} / {self.context_window:,}\n"
                f"  History:     {st['history_len']} messages\n"
                f"  WorkDir:     {escape(str(st['working_dir']))}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)

        else:
            simple = resolve_simple_slash_handler(self, cmd)
            if simple is not None:
                result = simple.handler(args) if simple.pass_args else simple.handler()
                if asyncio.iscoroutine(result):
                    await result
            elif cmd == "settings":
                self.action_open_settings()
            elif cmd == "setup":
                self.action_open_setup()
            elif cmd == "sessions":
                self.action_open_sessions()
            elif cmd == "timeline":
                from .screens.timeline import TimelineScreen

                async def show_turn(turn: tuple[str, str] | None) -> None:
                    if turn is None:
                        return
                    role, content = turn
                    label = "User" if role == "user" else "Asst"
                    snippet = content[:200].replace("\n", " ")
                    marker = Static(
                        f"── timeline jump ──\n{label}: {snippet}",
                        classes="system_msg timeline_jump", markup=False,
                    )
                    await self._mount_chat_widget(marker)
                    marker.scroll_visible(animate=False)
                    self._set_jump_banner_visible(False)

                self.push_screen(TimelineScreen(self._bridge.history), show_turn)
            elif cmd == "quit":
                self.action_quit_app()
            else:
                # TASK-32: Check if /<cmd> matches a discovered skill before plain-text fallback
                _skill_meta = None
                try:
                    from ._bridge_ui_services import BridgeUiServicesMixin

                    _wd = getattr(self._bridge, "working_dir", None)
                    _skill_meta = BridgeUiServicesMixin.find_skill(cmd, _wd)
                except Exception:
                    _skill_meta = None

                if _skill_meta is not None:
                    if self.agent_running:
                        self.notify(
                            f"Cannot invoke skill /{_skill_meta.name} while agent is running",
                            severity="warning",
                        )
                    else:
                        try:
                            skill_body = BridgeUiServicesMixin.read_skill(_skill_meta)
                        except Exception as exc:
                            self.notify(f"Failed to load skill '{_skill_meta.name}': {exc}", severity="error")
                            return
                        notice = Static(
                            f"[bold cyan]Skill loaded:[/] {escape(_skill_meta.name)} "
                            f"[dim]({escape(_skill_meta.source_scope)})[/]",
                            classes="system_msg",
                            markup=True,
                        )
                        await self._mount_chat_widget(notice)
                        if args:
                            user_w = Label(
                                f"/{escape(_skill_meta.name)} {escape(args)}",
                                classes="user_msg",
                                markup=True,
                            )
                            await self._mount_chat_widget(user_w)
                            prompt_text = (
                                f"Apply the `{_skill_meta.name}` skill below to this request:\n\n"
                                f"{skill_body}\n\nUser request:\n{args}"
                            )
                            self._bridge.send_prompt(prompt_text)
                        else:
                            await self._slash_skills(_skill_meta.name)
                elif close := get_close_matches(f"/{cmd}", SLASH_COMMANDS, n=1, cutoff=0.75):
                    # A typing mistake must not start a run.  Other unknown
                    # words after a slash are still sent as a message.
                    self.notify(f"Unknown command /{cmd}. Did you mean {close[0]}?", severity="warning")
                elif not self.agent_running:
                    val = (
                        event.command if not event.args else f"{event.command} {event.args}"
                    )
                    widget = Label(
                        f"/{escape(val)}",
                        classes="user_msg",
                        markup=True,
                    )
                    await self._mount_chat_widget(widget)
                    self._bridge.send_prompt(f"/{val}")
                else:
                    self.notify(f"Unknown command: /{cmd}", severity="warning")

    async def _slash_unfinished(self: AgentAppProtocol, args: str) -> None:
        """List unfinished work of this project, or start the follow-up task of one entry."""
        task, text = self._bridge.unfinished_work(args)
        if task is None:
            await self._mount_chat_widget(Static(text, classes="system_msg", markup=False))
        elif self.agent_running:
            self.notify("Wait for the current task to finish first", severity="warning")
        else:
            words = Label(f"/unfinished {escape(args)}", classes="user_msg", markup=True)
            await self._mount_chat_widget(words)
            self._bridge.send_prompt(task)

    async def _slash_security(self: AgentAppProtocol, args: str) -> None:
        """Run deterministic workspace security scan via BridgeUiServicesMixin."""
        from ._bridge_ui_services import BridgeUiServicesMixin as _Services

        tokens = args.strip().split()
        valid_actions = {"all", "diff", "secrets", "sast", "deps"}
        action = "all"
        action_set = False
        target_path = "."
        include_external = False
        for tok in tokens:
            if tok == "--external":
                include_external = True
            elif not action_set and tok.lower() in valid_actions and target_path == ".":
                action = tok.lower()
                action_set = True
            else:
                target_path = tok

        wdir = (
            getattr(getattr(self._bridge, "_orchestrator", None), "working_dir", None)
            or getattr(self._bridge, "working_dir", None)
            or "."
        )
        try:
            report = _Services.run_security_scan(
                wdir,
                action=action,
                path=target_path,
                include_external=include_external,
            )
        except Exception as exc:
            w = Static(
                f"[bold red]Security scan error:[/] {escape(str(exc))}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        if report.get("status") != "ok":
            w = Static(
                f"[bold red]Security scan error:[/] {escape(str(report.get('error', 'unknown')))}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        counts = report.get("counts") or {}
        findings = list(report.get("findings") or [])
        lines = [
            f"[bold]Security Scan[/] ({escape(str(report.get('action', action)))}) — "
            f"{int(report.get('files_scanned', 0))} file(s) scanned",
            f"  [bold red]Critical: {counts.get('critical', 0)}[/]  "
            f"[red]High: {counts.get('high', 0)}[/]  "
            f"[yellow]Medium: {counts.get('medium', 0)}[/]  "
            f"[dim]Low: {counts.get('low', 0)}[/]",
        ]
        if not findings:
            lines.append("  [green]No security findings detected.[/]")
        else:
            for item in findings[:15]:
                sev = escape(str(item.get("severity", "")).upper())
                rule = escape(str(item.get("rule_id", "")))
                cwe = escape(str(item.get("cwe", "")))
                loc = escape(f"{item.get('file', '?')}:{item.get('line', 0)}")
                title = escape(str(item.get("title", "")))
                lines.append(f"  • [{sev}] {rule} ({cwe}) {loc} — {title}")
            if len(findings) > 15:
                lines.append(f"  [dim]… and {len(findings) - 15} more finding(s)[/]")
        w = Static("\n".join(lines), classes="system_msg", markup=True)
        await self._mount_chat_widget(w)

    async def _slash_security_review(self: AgentAppProtocol, args: str) -> None:
        """S7: the S1 to S3 read-only review of the current change or a folder."""
        from ._bridge_ui_services import BridgeUiServicesMixin as _Services

        wdir = (
            getattr(getattr(self._bridge, "_orchestrator", None), "working_dir", None)
            or getattr(self._bridge, "working_dir", None)
            or "."
        )
        folder = args.strip() or None
        try:
            text = await asyncio.wait_for(
                asyncio.to_thread(_Services.security_project, wdir, folder, review=True),
                timeout=60.0,
            )
        except Exception:
            self.notify("The security review is not available for this workspace.", severity="error")
            return
        w = Static(
            f"[bold]Security review (S1 to S3, read-only)[/]\n{escape(text)}",
            classes="system_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    async def _slash_revert(self: AgentAppProtocol, args: str) -> None:
        """Preview then restore an existing saved snapshot (DP-7a: conflict-aware)."""
        raw = args.strip()
        force = False
        parts = raw.split()
        if parts and parts[-1] in {"--force", "--yes"}:
            force = True
            parts = parts[:-1]
        snap_id = parts[0] if parts else ""

        from ._bridge_ui_services import BridgeUiServicesMixin as _Services

        wdir = (
            getattr(getattr(self._bridge, "_orchestrator", None), "working_dir", None)
            or getattr(self._bridge, "working_dir", None)
            or "."
        )
        orch = getattr(self._bridge, "_orchestrator", None)
        current_revision = None
        try:
            tracker = getattr(orch, "_validation_debt_tracker", None)
            if tracker is not None:
                current_revision = int(getattr(tracker, "revision", 0) or 0)
        except Exception:
            current_revision = None

        if not snap_id:
            try:
                snaps = await asyncio.to_thread(_Services.list_snapshots, wdir)
            except Exception as exc:
                w = Static(
                    f"[bold red]Could not list snapshots:[/] {escape(str(exc))}",
                    classes="system_msg",
                    markup=True,
                )
                await self._mount_chat_widget(w)
                return
            if not snaps:
                w = Static(
                    "[yellow]No workspace snapshots available.[/] `/revert` can only restore an existing saved snapshot.",
                    classes="system_msg",
                    markup=True,
                )
                await self._mount_chat_widget(w)
                return
            lines = ["[bold]Available snapshots[/] (use `/revert <id>`):"]
            for s in snaps[:20]:
                sid = escape(str(s.get('snapshot_id') or ''))
                ts = escape(str(s.get('timestamp') or ''))
                n = int(s.get('file_count') or 0)
                lines.append(f"  • {sid}  [dim]{ts}[/]  ({n} file(s))")
            if len(snaps) > 20:
                lines.append(f"  [dim]… and {len(snaps) - 20} more[/]")
            lines.append("[dim]Restore previews targets and refuses changed files unless --force is explicit.[/]")
            w = Static("\n".join(lines), classes="system_msg", markup=True)
            await self._mount_chat_widget(w)
            return

        if self.agent_running:
            self.notify(
                "Cannot revert while agent is running — use /interrupt first",
                severity="warning",
            )
            return

        try:
            preview = await asyncio.to_thread(
                _Services.preview_rollback_snapshot, wdir, snap_id, current_revision=current_revision
            )
        except Exception as exc:
            w = Static(
                f"[bold red]Revert preview failed:[/] {escape(str(exc))}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        if not preview.get("ok"):
            err = str(preview.get("error") or "Snapshot not found or could not be previewed")
            w = Static(
                f"[bold red]Revert failed ({escape(snap_id)}):[/] {escape(err)}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        conflicts = preview.get("conflicts") or []
        restorable = preview.get("restorable_paths") or []
        preview_lines = [f"[bold]Rollback preview[/] for {escape(snap_id)}"]
        preview_lines.append(f"  Restorable: {len(restorable)} file(s)")
        if restorable:
            for p in restorable[:10]:
                preview_lines.append(f"    • {escape(str(p))}")
            if len(restorable) > 10:
                preview_lines.append(f"    [dim]… and {len(restorable) - 10} more[/]")
        if conflicts:
            preview_lines.append(f"  [yellow]Conflicts (changed since snapshot): {len(conflicts)}[/]")
            for c in conflicts[:10]:
                if isinstance(c, dict):
                    conflict_path = c.get("path") or ""
                    conflict_reason = c.get("reason") or "conflict"
                    preview_lines.append(
                        f"    • {escape(str(conflict_path))} ({escape(str(conflict_reason))})"
                    )
            if len(conflicts) > 10:
                preview_lines.append(f"    [dim]… and {len(conflicts) - 10} more[/]")
            preview_lines.append("  [dim]Changed targets will be left untouched. Use `/revert <id> --force` only to override explicitly.[/]")
        meta_raw = preview.get("metadata")
        meta: dict[str, Any] = meta_raw if isinstance(meta_raw, dict) else {}
        notes = meta.get("non_revertible_effects") if isinstance(meta.get("non_revertible_effects"), list) else []
        if notes:
            preview_lines.append("  [dim]Not reverted by snapshot restore:[/]")
            for n in notes[:3]:
                preview_lines.append(f"    - {escape(str(n))}")
        await self._mount_chat_widget(Static("\n".join(preview_lines), classes="system_msg", markup=True))

        if conflicts and not force:
            w = Static(
                f"[bold yellow]Revert blocked for changed target(s).[/] No files were restored for {escape(snap_id)}.",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        try:
            res = await asyncio.to_thread(
                _Services.rollback_snapshot, wdir, snap_id, force=force, current_revision=current_revision
            )
        except Exception as exc:
            w = Static(
                f"[bold red]Revert failed:[/] {escape(str(exc))}",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        if res.get("ok"):
            restored = res.get("restored_files") or []
            w = Static(
                f"[green]Reverted snapshot {escape(snap_id)}[/] ({len(restored)} file(s) restored).",
                classes="system_msg",
                markup=True,
            )
        else:
            err = str(res.get("error") or "Snapshot not found or could not be restored")
            extra = ""
            if res.get("conflicts"):
                extra = f"\n[dim]Conflicts: {len(res.get('conflicts') or [])} changed target(s) were protected.[/]"
            w = Static(
                f"[bold red]Revert failed ({escape(snap_id)}):[/] {escape(err)}{extra}",
                classes="system_msg",
                markup=True,
            )
        await self._mount_chat_widget(w)
