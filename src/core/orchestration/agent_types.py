"""agent_types.py — Typed agent definitions and built-in agent registry."""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Set

from src.core.paths import get_agents_path

logger = logging.getLogger(__name__)

AgentMode = Literal["primary", "subagent", "internal"]


@dataclass
class AgentDefinition:
    """Specification for a role/mode preset or internal utility agent."""

    id: str
    name: str
    description: str
    mode: AgentMode = "primary"
    prompt_override: Optional[str] = None
    include_dynamic_prompt: bool = True
    toolset: Optional[str] = None
    allowed_tools: Optional[Set[str]] = None
    denied_tools: Set[str] = field(default_factory=set)
    temperature: Optional[float] = None
    max_rounds: int = 20
    hidden: bool = False
    extra: Dict[str, Any] = field(default_factory=dict)
    permission_rules: List[Dict[str, Any]] = field(default_factory=list)

    def is_tool_permitted(self, tool_name: str) -> bool:
        """Return False if *tool_name* is denied or outside the allowlist."""
        if tool_name in self.denied_tools:
            return False
        if self.allowed_tools is not None and tool_name not in self.allowed_tools:
            return False
        return True

    def get_merged_policy(self, base_policy: "Any | None" = None) -> "Any | None":
        """Merge *base_policy* rules with this agent's ``permission_rules`` (last-match-wins)."""
        if not self.permission_rules:
            return base_policy
        try:
            from src.core.orchestration.permission_policy import (
                PermissionPolicy,
                PermissionRule,
            )

            base_rules: list = (
                list(getattr(base_policy, "_rules", []))
                if base_policy is not None
                else []
            )
            agent_rules = [PermissionRule.from_dict(r) for r in self.permission_rules]
            return PermissionPolicy(rules=base_rules + agent_rules)
        except Exception as exc:
            logger.debug("AgentDefinition.get_merged_policy: error %s", exc)
            return base_policy

    def effective_max_rounds(self) -> int:
        return self.max_rounds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "mode": self.mode,
            "prompt_override": self.prompt_override,
            "include_dynamic_prompt": self.include_dynamic_prompt,
            "toolset": self.toolset,
            "allowed_tools": sorted(self.allowed_tools)
            if self.allowed_tools is not None
            else None,
            "denied_tools": sorted(self.denied_tools),
            "temperature": self.temperature,
            "max_rounds": self.max_rounds,
            "hidden": self.hidden,
            "extra": self.extra,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AgentDefinition":
        allowed = data.get("allowed_tools")
        denied = data.get("denied_tools", [])
        return cls(
            id=data["id"],
            name=data["name"],
            description=data.get("description", ""),
            mode=data.get("mode", "primary"),
            prompt_override=data.get("prompt_override"),
            include_dynamic_prompt=data.get("include_dynamic_prompt", True),
            toolset=data.get("toolset"),
            allowed_tools=set(allowed) if allowed is not None else None,
            denied_tools=set(denied),
            temperature=data.get("temperature"),
            max_rounds=data.get("max_rounds", 20),
            hidden=data.get("hidden", False),
            extra=data.get("extra", {}),
        )


# ---------------------------------------------------------------------------
# Shared tool sets for built-in role presets
# ---------------------------------------------------------------------------

_WRITE_DENIED: frozenset[str] = frozenset(
    {
        "write_file",
        "edit_file",
        "edit_file_atomic",
        "edit_by_line_range",
        "multiedit",
        "delete_file",
        "apply_patch",
        "generate_patch",
        "git_commit",
    }
)

_READONLY_ALLOWED: frozenset[str] = frozenset(
    {
        "read_file",
        "read_tool_output",
        "list_files",
        "glob",
        "grep",
        "search_code",
        "find_symbol",
        "find_references",
        "bash_readonly",
        "git_read",
        "git_status",
        "git_diff",
        "git_log",
        "lsp",
        "lsp_diagnostics",
        "lsp_references",
        "lsp_definition",
        "analyze_repository",
        "load_skill",
        "read_web_page",
        "web_search",
    }
)

_READONLY_DENIED: frozenset[str] = _WRITE_DENIED | {
    "bash",
    "run_tests",
    "run_linter",
    "run_js_tests",
    "run_ts_check",
    "ask_user",
    "submit_plan_for_review",
    "manage_todo",
}


# ---------------------------------------------------------------------------
# Built-in agent definitions
# ---------------------------------------------------------------------------

BUILD_AGENT = AgentDefinition(
    id="build",
    name="Build",
    description="Full-access primary coding agent. Default for all coding tasks.",
    mode="primary",
    toolset="standard-flat",
    denied_tools=set(),
    max_rounds=30,
)

PLAN_AGENT = AgentDefinition(
    id="plan",
    name="Plan",
    description="Plan-first agent. Reads the codebase and produces a structured plan without editing files.",
    mode="primary",
    toolset="compact-flat",
    allowed_tools=None,
    denied_tools=set(_WRITE_DENIED | {"bash"}),
    max_rounds=20,
)

GENERAL_AGENT = AgentDefinition(
    id="general",
    name="General",
    description="Full-access role preset for research and execution.",
    mode="subagent",
    toolset="standard-flat",
    max_rounds=15,
)

ANALYST_AGENT = AgentDefinition(
    id="analyst",
    name="Analyst",
    description="Read-only codebase exploration preset.",
    mode="subagent",
    toolset="compact-flat",
    denied_tools=set(_READONLY_DENIED),
    max_rounds=15,
)

STRATEGIC_AGENT = AgentDefinition(
    id="strategic",
    name="Strategic",
    description="Task decomposition and planning preset (read-only).",
    mode="subagent",
    toolset="compact-flat",
    denied_tools=set(_WRITE_DENIED | {"bash", "ask_user"}),
    max_rounds=20,
)

OPERATIONAL_AGENT = AgentDefinition(
    id="operational",
    name="Operational",
    description="Code implementation role preset.",
    mode="subagent",
    toolset="standard-flat",
    max_rounds=15,
)

REVIEWER_AGENT = AgentDefinition(
    id="reviewer",
    name="Reviewer",
    description="Code review and verification preset (read-only + tests/linters).",
    mode="subagent",
    toolset="compact-flat",
    denied_tools=set(_WRITE_DENIED | {"ask_user", "submit_plan_for_review", "manage_todo"}),
    max_rounds=10,
)

DEBUGGER_AGENT = AgentDefinition(
    id="debugger",
    name="Debugger",
    description="Root-cause analysis and bug fixing preset.",
    mode="subagent",
    toolset="standard-flat",
    denied_tools={"delete_file"},
    max_rounds=12,
)

SCOUT_AGENT = AgentDefinition(
    id="scout",
    name="Scout",
    description="Rapid read-only codebase exploration preset.",
    mode="subagent",
    toolset="compact-flat",
    allowed_tools=set(_READONLY_ALLOWED),
    denied_tools=set(_READONLY_DENIED),
    max_rounds=12,
)

TESTER_AGENT = AgentDefinition(
    id="tester",
    name="Tester",
    description="Test creation and execution preset.",
    mode="subagent",
    toolset="standard-flat",
    denied_tools={"delete_file", "apply_patch", "generate_patch", "ask_user", "submit_plan_for_review", "git_commit", "manage_todo"},
    max_rounds=15,
)

EXPLORE_AGENT = AgentDefinition(
    id="explore",
    name="Explore",
    description="Read-only codebase exploration preset.",
    mode="subagent",
    toolset="compact-flat",
    allowed_tools=set(_READONLY_ALLOWED),
    denied_tools=set(_READONLY_DENIED),
    max_rounds=12,
)

VERIFICATION_AGENT = AgentDefinition(
    id="verification",
    name="Verification",
    description="Read-only test and lint verification preset.",
    mode="subagent",
    toolset="compact-flat",
    allowed_tools=set(_READONLY_ALLOWED | {"bash", "run_tests", "run_linter", "syntax_check"}),
    denied_tools=set(_WRITE_DENIED | {"ask_user", "submit_plan_for_review"}),
    max_rounds=10,
)

COMPACTION_AGENT = AgentDefinition(
    id="compaction",
    name="Compaction",
    description="Internal. Summarises conversation history for context compaction.",
    mode="internal",
    toolset=None,
    allowed_tools=set(),
    denied_tools=set(),
    max_rounds=1,
    hidden=True,
    include_dynamic_prompt=False,
    prompt_override=(
        "You are a context compaction assistant. "
        "You will receive a conversation history. "
        "Produce a concise, structured summary that preserves:\n"
        "- The user's original task and goal\n"
        "- All decisions made and reasons why\n"
        "- All files created or modified (with paths)\n"
        "- Current state: what has been done, what still needs doing\n"
        "- Any blockers or open questions\n"
        "Be precise and terse. Use bullet points. Do not editorialize."
    ),
)

TITLE_AGENT = AgentDefinition(
    id="title",
    name="Title",
    description="Internal. Generates a short session title from the first user message.",
    mode="internal",
    toolset=None,
    allowed_tools=set(),
    denied_tools=set(),
    max_rounds=1,
    hidden=True,
    include_dynamic_prompt=False,
    temperature=0.5,
    prompt_override=(
        "Generate a concise 3-7 word title for a coding session based on the "
        "user's first message. Output only the title text, nothing else."
    ),
)


# ---------------------------------------------------------------------------
# AgentRegistry
# ---------------------------------------------------------------------------


class AgentRegistry:
    """Thread-safe registry of AgentDefinition instances."""

    _BUILTIN_AGENTS: List[AgentDefinition] = [
        BUILD_AGENT,
        GENERAL_AGENT,
        ANALYST_AGENT,
        STRATEGIC_AGENT,
        OPERATIONAL_AGENT,
        REVIEWER_AGENT,
        DEBUGGER_AGENT,
        SCOUT_AGENT,
        TESTER_AGENT,
        EXPLORE_AGENT,
        PLAN_AGENT,
        VERIFICATION_AGENT,
        COMPACTION_AGENT,
        TITLE_AGENT,
    ]

    def __init__(self) -> None:
        self._agents: Dict[str, AgentDefinition] = {
            agent.id: agent for agent in self._BUILTIN_AGENTS
        }

    def register(self, agent: AgentDefinition, *, allow_override: bool = False) -> None:
        """Register a custom agent; raises ValueError on built-in collision unless allowed."""
        builtin_ids = {a.id for a in self._BUILTIN_AGENTS}
        if agent.id in builtin_ids and not allow_override:
            raise ValueError(
                f"Agent id '{agent.id}' conflicts with a built-in agent. "
                "Pass allow_override=True to replace it."
            )
        self._agents[agent.id] = agent
        logger.info("AgentRegistry: registered agent '%s'", agent.id)

    def get(self, agent_id: str) -> Optional[AgentDefinition]:
        return self._agents.get(agent_id)

    def get_or_default(self, agent_id: Optional[str]) -> AgentDefinition:
        if agent_id:
            found = self._agents.get(agent_id)
            if found:
                return found
            logger.warning(
                "AgentRegistry: unknown agent id '%s'; using build agent", agent_id
            )
        return BUILD_AGENT

    def list(
        self, *, include_hidden: bool = False, mode: Optional[AgentMode] = None
    ) -> List[AgentDefinition]:
        result = list(self._agents.values())
        if not include_hidden:
            result = [a for a in result if not a.hidden]
        if mode is not None:
            result = [a for a in result if a.mode == mode]
        return result

    def list_ids(self) -> List[str]:
        return list(self._agents.keys())

    def load_custom_agents(self, path: Optional[Path] = None) -> int:
        if path is None:
            path = get_agents_path()
        if not path.exists():
            return 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                logger.warning("AgentRegistry: agents.json must be a JSON array; skipping")
                return 0
            count = 0
            for item in data:
                try:
                    self.register(AgentDefinition.from_dict(item), allow_override=True)
                    count += 1
                except Exception as exc:
                    logger.warning("AgentRegistry: failed to load agent from dict: %s", exc)
            logger.info("AgentRegistry: loaded %d custom agent(s) from %s", count, path)
            return count
        except Exception as exc:
            logger.warning("AgentRegistry: failed to read %s: %s", path, exc)
            return 0

    def save_custom_agents(self, path: Optional[Path] = None) -> None:
        if path is None:
            path = get_agents_path()
        builtin_ids = {a.id for a in self._BUILTIN_AGENTS}
        custom = [a.to_dict() for a in self._agents.values() if a.id not in builtin_ids]
        path.parent.mkdir(parents=True, exist_ok=True)
        from src.core.io_utils import atomic_write_json

        if not atomic_write_json(path, custom, logger=logger):
            logger.warning("AgentRegistry: failed to persist custom agents to %s", path)


_REGISTRY: Optional[AgentRegistry] = None
_REGISTRY_LOCK: threading.Lock = threading.Lock()


def get_agent_registry() -> AgentRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        with _REGISTRY_LOCK:
            if _REGISTRY is None:
                _REGISTRY = AgentRegistry()
                _REGISTRY.load_custom_agents()
    return _REGISTRY


def get_agent(agent_id: str) -> Optional[AgentDefinition]:
    return get_agent_registry().get(agent_id)


def get_agent_or_default(agent_id: Optional[str]) -> AgentDefinition:
    return get_agent_registry().get_or_default(agent_id)
