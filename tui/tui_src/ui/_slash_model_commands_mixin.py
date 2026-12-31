"""Model, provider, skills, theme, reasoning, and queue slash commands.

Extracted from ``tui/tui_src/ui/_app_slash_commands_mixin.py`` (TASK-43).
"""

from __future__ import annotations

import re
from pathlib import Path

import anyio
from rich.markup import escape
from textual.widgets import Static

from ._app_protocol import AgentAppProtocol
from ._bridge_ui_services import BridgeUiServicesMixin
from .logging import get_logger

logger = get_logger("app_slash")

#: A small model by its name. The size stands alone: ``35b``, ``31b`` and ``a3b`` are parts of large ones.
_SMALL = re.compile(r"(?i)nano|tiny|(?<![\w.])[13]b(?![\w])")


class _SlashModelCommandsMixin(AgentAppProtocol):
    """Slash commands for model/provider switching, diagnostics, skills, and side tools."""

    async def _slash_doctor(self: AgentAppProtocol) -> None:
        """Run system & model capability diagnosis and mount report in chat."""
        import asyncio

        self.notify("Running doctor diagnostics…", severity="information")
        wdir = getattr(self._bridge, "working_dir", None)

        loop = asyncio.get_running_loop()
        try:
            markup_text = await loop.run_in_executor(
                None, BridgeUiServicesMixin.build_doctor_markup, wdir
            )
            w = Static(markup_text, classes="system_msg doctor_report", markup=True)
            await self._mount_chat_widget(w)
        except Exception as exc:
            from rich.markup import escape as _escape

            logger.exception("Failed to run doctor in TUI: %s", exc)
            err_w = Static(f"[bold red]Doctor audit failed:[/] {_escape(str(exc))}", classes="system_msg", markup=True)
            await self._mount_chat_widget(err_w)

    async def _slash_skills(self: AgentAppProtocol, args: str) -> None:
        """Inspect and display discovered skills (workspace, user, bundled) in the chat panel."""
        wdir = getattr(self._bridge, "working_dir", None)
        skill_arg = args.strip()
        if not skill_arg:
            skills = BridgeUiServicesMixin.list_all_skills(workdir=wdir)
            lines = [
                f"[bold cyan]Available Agent Skills[/] ({len(skills)} discovered)",
                "[dim]Scopes: .codingagent > .agents > .claude > ~/.codingagent > bundled[/]",
                "",
            ]
            for s in skills:
                name = escape(str(s.get("name", "unknown")))
                desc_raw = str(s.get("description", "")).split("\n")[0]
                desc = escape(desc_raw)
                scope = escape(str(s.get("source_scope", "bundled")))
                lines.append(f"  • [bold]{name}[/] [dim]({scope})[/]")
                if desc:
                    lines.append(f"    {desc}")
            lines.append("")
            lines.append("[dim]Use '/skills <name>' to inspect, or '/<skill-name> <request>' to invoke directly.[/]")
            w = Static("\n".join(lines), classes="system_msg skills_list", markup=True)
            await self._mount_chat_widget(w)
        else:
            meta = BridgeUiServicesMixin.get_skill_metadata(skill_arg, workdir=wdir)
            if not meta:
                self.notify(f"Skill '{skill_arg}' not found", severity="warning")
                w = Static(
                    f"[bold yellow]Skill '{escape(skill_arg)}' not found.[/] Type [bold]/skills[/] to list all packaged skills.",
                    classes="system_msg",
                    markup=True,
                )
                await self._mount_chat_widget(w)
                return

            doc_path = meta.get("path")
            content = ""
            if doc_path and await anyio.Path(doc_path).exists():
                try:
                    content = await anyio.Path(doc_path).read_text(encoding="utf-8")
                except Exception:
                    pass

            name_esc = escape(str(meta.get("name", skill_arg)))
            tier_esc = escape(str(meta.get("tier_recommendation", "compact")))
            ver_esc = escape(str(meta.get("version", "1.0.0")))
            desc_esc = escape(str(meta.get("description", "—")))

            lines = [
                f"[bold cyan]Skill: {name_esc}[/] (v{ver_esc})",
                f"Tier Target: [bold]{tier_esc}[/]",
                f"Description: {desc_esc}",
                "",
            ]
            if content:
                max_preview = 2500
                if len(content) > max_preview:
                    preview = content[:max_preview] + f"\n... [truncated: {len(content) - max_preview} chars omitted]"
                else:
                    preview = content
                file_name = Path(doc_path).name if doc_path else "SKILL.md"
                lines.append(f"[dim]── Instructions ({escape(file_name)}) ──[/]\n{escape(preview)}")

            w = Static("\n".join(lines), classes="system_msg skill_detail", markup=True)
            await self._mount_chat_widget(w)

    async def _slash_theme(self: AgentAppProtocol, args: str) -> None:
        """TASK-38: /theme [name] — list or switch built-in Textual themes, persisted in SettingsStore."""
        available = sorted(getattr(self, "available_themes", {}).keys())
        arg = (args or "").strip()
        if not arg:
            current = str(getattr(self, "theme", "textual-dark"))
            listing = ", ".join(available) if available else "textual-dark, textual-light"
            w = Static(
                f"[bold]Active theme:[/] {escape(current)}\n"
                f"[dim]Available ({len(available)}):[/] {escape(listing)}\n"
                f"[dim]Usage: /theme <name> (e.g. /theme textual-light, /theme nord)[/]",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        if available and arg not in available:
            w = Static(
                f"[red]Unknown theme:[/] {escape(arg)}\n"
                f"[dim]Available:[/] {escape(', '.join(available))}",
                classes="error_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        try:
            self._theme_user_selected = True  # type: ignore[attr-defined]
            self.theme = arg  # type: ignore[misc]
            if getattr(self, "_settings", None) is not None:
                if hasattr(self._settings, "update"):
                    self._settings.update({"theme": arg})
                if hasattr(self._settings, "save"):
                    self._settings.save()
            w = Static(f"[green]✓ Theme switched to[/] [bold]{escape(arg)}[/]", classes="system_msg", markup=True)
            await self._mount_chat_widget(w)
        except Exception as exc:
            w = Static(f"[red]Failed to switch theme:[/] {escape(str(exc))}", classes="error_msg", markup=True)
            await self._mount_chat_widget(w)

    def _use_model_of_mode(self: AgentAppProtocol) -> None:
        """Plan mode may have a model of its own in the settings."""
        if self._settings.get("strategic_model", "none") in ("none", ""):
            return
        model = self._settings.get(f"{self.active_role}_model", "none")
        provider = self._settings.get(f"{self.active_role}_provider", "none")
        if model in ("none", ""):
            model, provider = self._settings.get("default_model", "none"), self._settings.get("default_provider", "none")
        if model not in ("none", ""):
            self._bridge.update_role_model(model, provider_id="" if provider == "none" else provider)

    async def _slash_thoughts(self: AgentAppProtocol, args: str) -> None:
        """Show or hide what the model thinks."""
        word = args.strip().lower()
        if word not in ("", "show", "hide"):
            self.notify("Use /thoughts, /thoughts show or /thoughts hide", severity="warning")
            return
        from .components.thinking import ThinkingProcess

        self._show_thoughts = not self._show_thoughts if not word else word != "hide"
        for widget in self.query(ThinkingProcess).exclude(".undone"):
            widget.display = self._show_thoughts
        self._settings.set("show_thoughts", self._show_thoughts)
        self._settings.save()
        self.notify("Thoughts are shown" if self._show_thoughts else "Thoughts are hidden")

    async def _slash_tasks(self: AgentAppProtocol) -> None:
        """The to-do list in the chat, for a narrow window without the sidebar."""
        words = {"done": "done", "in_progress": "now", "blocked": "blocked"}
        text = "\n".join(f"  [{words.get(state, 'open'):>7}] {task}" for state, task in self._tasks)
        await self._mount_chat_widget(Static(text or "The agent has no to-do list.", classes="system_msg", markup=False))

    async def _slash_project(self: AgentAppProtocol, args: str) -> None:
        """S8 item 4: ``/project`` shows where the profiles and required
        points of this project come from; ``/project <folder>`` opens another
        project. The program starts anew in it, so nothing goes along."""
        folder = (args or "").strip()
        if not folder:
            await self._show_project_setup()
            return
        if self.agent_running:
            self.notify("Wait for the running task, or stop it with Esc twice", severity="warning")
            return
        from .screens.projects import ProjectScreen, typed_folder

        def leave(chosen: str | None) -> None:
            if not chosen or self._shutdown_completion is not None:
                return
            if chosen == str(Path(self._bridge.working_dir or ".").resolve()):
                self.notify("This project is open already")
                return
            self._save_session_snapshot()
            self._begin_shutdown()
            self.exit(chosen)

        path = typed_folder(folder)
        if path is not None and BridgeUiServicesMixin.is_project(path):
            leave(str(path.resolve()))
        else:
            self.push_screen(ProjectScreen(str(Path(self._bridge.working_dir or ".").resolve()), folder), leave)

    async def _show_project_setup(self: AgentAppProtocol) -> None:
        """S8 item 4: the profiles of this project and its required points —
        where each comes from (found, chosen, always) and since when."""
        from ._bridge_security import BridgeSecurityMixin

        wdir = str(getattr(self._bridge, "working_dir", None) or ".")
        try:
            prov = BridgeSecurityMixin.project_provenance(wdir)
        except Exception:
            self.notify("The project setup is not available for this workspace.", severity="error")
            return
        lines = ["[bold]Project[/]"]
        if prov.get("off"):
            lines.append("  Security review is off for this project (the user turned it off).")
        else:
            stored = prov.get("profiles") or []
            if stored:
                for one in stored:
                    since = f", since {one.get('since')}" if one.get("since") else ""
                    lines.append(
                        f"  Profile: {escape(str(one.get('id')))} — {escape(str(one.get('from')))}{since}"
                    )
            else:
                lines.append("  Profile: none found — the defaults apply.")
            for one in prov.get("points") or []:
                since = f", since {one.get('since')}" if one.get("since") else ""
                lines.append(
                    f"  Required: {escape(str(one.get('point')))} — {escape(str(one.get('from')))}{since}"
                )
        w = Static("\n".join(lines), classes="system_msg", markup=True)
        await self._mount_chat_widget(w)

    async def _slash_reasoning(self: AgentAppProtocol, args: str) -> None:
        """TASK-29: /reasoning [off|low|medium|high|unset|reset|status] (aliases: /effort, /thinking)."""
        arg = (args or "").strip().lower()
        if not arg or arg == "status":
            label, budget = BridgeUiServicesMixin.reasoning_status()
            b_str = f" ({budget:,} tok budget)" if budget is not None else ""
            w = Static(
                f"[bold]Reasoning effort:[/] {escape(label)}{b_str}\n"
                f"  Usage: /reasoning [off|low|medium|high|unset|status]",
                classes="system_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        try:
            resolved_label, budget = BridgeUiServicesMixin.set_reasoning_effort(arg)
        except ValueError:
            w = Static(
                f"[red]Invalid reasoning level:[/] {escape(arg)} "
                f"(expected: off | low | medium | high | unset | reset | status)",
                classes="error_msg",
                markup=True,
            )
            await self._mount_chat_widget(w)
            return

        b_str = f" ({budget:,} tok budget)" if budget is not None else ""
        w = Static(
            f"[green]✓ Reasoning effort set to[/] [bold]{escape(resolved_label)}[/]{b_str}",
            classes="system_msg",
            markup=True,
        )
        await self._mount_chat_widget(w)

    async def _slash_fast(self: AgentAppProtocol) -> None:
        """S8-C: /fast — switch to the smallest/fastest configured model (NANO tier)."""
        try:
            result = self._bridge.get_fast_model()
            nano_model = result.get("model") if result else None
            if not nano_model:
                all_models = self._settings.get_all_models_flat()
                for m in all_models:
                    if _SMALL.search(m.get("model", "")):
                        nano_model = m["model"]
                        break
            if nano_model and str(nano_model).lower() != "none":
                if not self._settings.save({"default_model": nano_model}):
                    self.notify("Could not save fast model settings.", severity="error")
                    return
                _prov = self._settings.get("default_provider", "")
                if hasattr(self._bridge, "update_role_model"):
                    try:
                        self._bridge.update_role_model(nano_model, provider_id=_prov or None)
                    except Exception:
                        pass
                self._bridge.publish_model_routing(_prov, nano_model, [nano_model])
                try:
                    self.query_one("#sb_model_info", Static).update(nano_model)
                except Exception:
                    pass
                self.notify(f"Fast mode: {nano_model} (NANO tier)")
            else:
                self.notify(
                    "No fast model configured — add model_routing.nano_model to config",
                    severity="warning",
                )
        except Exception as exc:
            self.notify(f"/fast error: {exc}", severity="warning")

    async def _slash_provider(self: AgentAppProtocol, args: str) -> None:
        """Without a word the list of models; with the name of a provider its first model that can be used."""
        wanted = args.strip()
        if not wanted:
            self._open_model_list("")
            return
        from .settings import SettingsStore

        found = next((p for p in self._settings.available_providers if SettingsStore._provider_matches(p, wanted)), None)
        if found is None:
            self.notify(f"Provider not found: {wanted}", severity="warning")
            return
        self._open_model_list(str(found.get("name") or wanted))

    async def _slash_model(self: AgentAppProtocol, args: str) -> None:
        """Without a word a list to choose from; with a word that fits one model, that model."""
        text = args.strip()
        provider, _ = self._model_in_use()
        known = self._settings.get_all_models_flat()
        same = [m for m in known if m["model"].lower() == text.lower()]
        fits = same or [m for m in known if text and text.lower() in m["model"].lower()]
        fits = [m for m in fits if m["provider_id"] == provider] or fits
        if len({m["model"] for m in fits}) == 1:
            self._use_model(str(fits[0]["provider_id"]), str(fits[0]["model"]))
        else:
            self._open_model_list(text)

    def _model_in_use(self: AgentAppProtocol) -> tuple[str, str]:
        adapter = getattr(self._bridge._orchestrator, "adapter", None)
        model = str(getattr(adapter, "default_model", "") or "")
        return BridgeUiServicesMixin.active_provider_name(), model

    def _open_model_list(self: AgentAppProtocol, text: str) -> None:
        from .screens.models import ModelScreen

        if isinstance(getattr(self, "screen", None), ModelScreen):
            return

        def chosen(choice: tuple[str, str] | None) -> None:
            if choice is not None:
                self._use_model(*choice)

        provider, model = self._model_in_use()
        self.push_screen(ModelScreen(provider, model, text), chosen)

    def _use_model(self: AgentAppProtocol, provider: str, model: str) -> None:
        """Switch now and remember the choice. A model that plan mode has for itself is changed in plan mode only."""
        own = self._settings.get("strategic_model", "none") not in ("none", "")
        role = self.active_role if own else "operational"
        updates = {f"{role}_model": model, f"{role}_provider": provider}
        if role == "operational":
            updates |= {"default_model": model, "default_provider": provider}
        if not self._settings.save(updates):
            self.notify("The choice could not be saved. It holds until you close CodingAgent.", severity="warning")
            self._settings.update(updates)
        self._bridge.update_role_model(model, provider_id=provider)
        self._bridge.publish_model_routing(provider, model, self._settings.get_models_for_provider(provider) or [model])
        for widget, words in (("#sb_model_info", model), ("#sb_provider", provider)):
            self.query_one(widget, Static).update(words)
        self._bridge.refresh_context_size()
        self.notify(f"Now using {model} on {provider}")

    def _own_server_changed(self: AgentAppProtocol, what: str, key: str) -> None:
        """The list of providers is read again; settings that name a removed server are cleared."""
        if what == "removed":
            gone = [role for role in ("default", "operational", "strategic") if self._settings.get(f"{role}_provider") == key]
            if gone:
                self._settings.save({f"{role}_{part}": "none" for role in gone for part in ("provider", "model")})
        self._bridge._publish_system_settings()

    async def _slash_queue(self: AgentAppProtocol, args: str) -> None:
        """Inspect, pop, clear, or enqueue follow-up prompts (/queue [ls|pop|clear|<prompt>])."""
        from collections import deque

        q = getattr(self, "_queued_messages", None)
        if not isinstance(q, deque):
            q = deque(q) if isinstance(q, list) else deque()
            self._queued_messages = q

        raw = args.strip()
        lower = raw.lower()
        if not raw or lower in ("ls", "list"):
            if not q:
                msg = "Prompt queue is empty."
            else:
                lines = [f"Queued prompts ({len(q)}):"] + [f"  {i + 1}. {item}" for i, item in enumerate(q)]
                msg = "\n".join(lines)
        elif lower == "pop":
            if q:
                removed = q.pop()
                msg = f"Popped queued prompt: {removed}"
            else:
                msg = "Prompt queue is already empty."
        elif lower == "clear":
            count = len(q)
            q.clear()
            msg = f"Cleared {count} queued prompt(s)."
        else:
            q.append(raw)
            msg = f"Queued prompt #{len(q)}: {raw}"
            if not getattr(self, "agent_running", True):
                msg += "\nNothing is running now. It is sent after the next run ends; to start now, type it without /queue."

        self._update_queue_display()
        await self._mount_chat_widget(Static(msg, classes="system_msg queue_msg", markup=False))
