"""S8 item 2: the questions an empty folder is asked before its first task.

The harness looks first, decides, and shows one line; an empty folder is
what it cannot see, so it asks — at most three questions with buttons,
``Esc`` skips them, and what the task already says is not asked.  Without a
window (``--task``) nothing is asked: the receipt says what was assumed
(``profiles.profile_assumption_note``) and ``--profile`` sets it.

The answers choose a profile (stored as ``chosen``, additive), add required
points to what already counts — points are never removed — and store who
will use the project.  Everything lives in the user's preferences beside
the profile; a file in the project cannot answer these questions.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import profiles as _profiles

#: S8 item 2: the questions of an empty folder, in order — at most three.
#: Each choice maps to an effect: a profile to choose, required points to
#: add, or the audience stored for the user.
_SETUP_QUESTIONS: Tuple[Tuple[str, str, Tuple[Tuple[str, Dict[str, Any]], ...]], ...] = (
    (
        "what",
        "What will this project be?",
        (
            ("A website or web app", {"profile": "web-page"}),
            ("An API or backend service", {"profile": "web-api"}),
            ("A command-line tool", {"profile": "command-line"}),
            ("A library others install", {"profile": "library"}),
            ("A game", {"profile": "game"}),
            ("A desktop app", {"profile": "desktop"}),
        ),
    ),
    (
        "data",
        "Does it have sign-in, payments, or personal data?",
        (
            ("None of these", {}),
            ("Sign-in", {"points": ["sign-in"]}),
            ("Payments", {"points": ["payment"]}),
            # Personal data is rights on the data — the access point.
            ("Personal data", {"points": ["access"]}),
        ),
    ),
    (
        "who",
        "Who will use it?",
        (
            ("Just me", {"audience": "just me"}),
            ("A small team", {"audience": "a small team"}),
            ("The public", {"audience": "the public"}),
        ),
    ),
)

#: What the task may already say — a signal fills the answer and the
#: question is not asked.  Whole-word matching, best-effort: a task that
#: says nothing about a question still gets it.  Several signals may match
#: (a website with an API has both parts); the points add up.
_SETUP_SIGNALS: Tuple[Tuple[str, Tuple[Tuple[str, Dict[str, Any]], ...]], ...] = (
    (
        "what",
        (
            (r"\bweb\s?sites?\b|\bweb\s?apps?\b|\bwebpages?\b", {"profile": "web-page"}),
            (r"\bapis?\b|\bbackends?\b|\bservers?\b|\brest\b|\bmicroservices?\b", {"profile": "web-api"}),
            (r"\bcommand[-\s]?lines?\b|\bclis?\b|\bterminals?\b", {"profile": "command-line"}),
            (r"\blibrar(?:y|ies)\b|\bpackages?\b", {"profile": "library"}),
            (r"\bgame\b|\bvideo games?\b|\bboard games?\b", {"profile": "game"}),
            (r"\bdesktop\b|\bguis?\b|\bgraphical\b", {"profile": "desktop"}),
        ),
    ),
    (
        "data",
        (
            (
                r"\bpayments?\b|\bpaying\b|\bpay\b|\bstripe\b|\bpaypal\b|\bcheckout\b|\bbilling\b",
                {"points": ["payment"]},
            ),
            (
                r"\bsign[\s-]?ins?\b|\bsigning in\b|\blogin\b|\blog[\s-]?ins?\b|\blogging in\b"
                r"|\bauth\b|\bauthenticat\w*\b|\bauthori[sz]ation\b",
                {"points": ["sign-in"]},
            ),
            (
                r"\bpersonal data\b|\bpersonal information\b|\bprivacy\b|\bgdpr\b|\bpii\b",
                {"points": ["access"]},
            ),
        ),
    ),
    (
        "who",
        (
            (r"\bjust me\b|\bfor me\b|\bmyself\b|\bpersonal use\b|\bmy own\b", {"audience": "just me"}),
            (r"\bteams?\b|\bcolleagues\b|\bcompan\w*", {"audience": "a small team"}),
            (r"\bpublic\b|\beveryone\b|\busers?\b|\bcustomers?\b|\bworld\b|\banyone\b", {"audience": "the public"}),
        ),
    ),
)

_SIGNALS_BY_KEY: Dict[str, Tuple[Tuple[str, Dict[str, Any]], ...]] = dict(_SETUP_SIGNALS)
_CHOICES_BY_KEY: Dict[str, Tuple[Tuple[str, Dict[str, Any]], ...]] = {
    key: choices for key, _question, choices in _SETUP_QUESTIONS
}


def folder_is_empty(root: Any) -> bool:
    """S8 item 2: an empty folder — nothing but hidden entries at the top
    level.  A moved or copied folder is a new project: its key is new, and
    an empty folder there is empty again."""
    try:
        return not any(
            not entry.name.startswith(".") for entry in Path(str(root)).iterdir()
        )
    except (OSError, ValueError):
        return False


#: S8 item 2: a project is created by work, not by a word.  A greeting, a
#: plain question, or a lone word is chat: no project is created for it, so
#: it asks nothing — "hello" and "what is python?" get the safe setting and
#: their task runs.
_GREETING_RE = re.compile(
    r"^\s*(hi|hey|hello|howdy|yo|sup|good\s+(morning|afternoon|evening)"
    r"|thanks|thank\s+you|bye)\b",
    re.IGNORECASE,
)
_PLAIN_QUESTION_RE = re.compile(
    r"^\s*(what|why|how|when|where|who|which|whom|whose|is|are|was|were|am"
    r"|do|does|did)\b",
    re.IGNORECASE,
)


def _starts_a_project(task_text: Any) -> bool:
    """S8 item 2: does this message start a project?  A greeting, a plain
    question, or a lone word is chat; work creates the project and is asked."""
    text = str(task_text or "").strip()
    if len(text.split()) < 2:
        return False  # "hello", "ok", "yes" — a word is chat
    if text.endswith("?"):
        return False  # a question asks; it does not start work
    return not (_GREETING_RE.search(text) or _PLAIN_QUESTION_RE.search(text))


def _signals_for(key: str, text: str) -> List[Dict[str, Any]]:
    """The effects the task text already speaks for *key* — several may
    match (a website with an API has both parts)."""
    lowered = str(text or "").lower()
    effects: List[Dict[str, Any]] = []
    for pattern, effect in _SIGNALS_BY_KEY.get(key, ()):
        if re.search(pattern, lowered):
            effects.append(dict(effect))
    return effects


def _effect_of_answer(key: str, answer: str) -> Dict[str, Any]:
    """The effect of a typed answer: a choice label first, then the same
    signals the task scan uses, so free text counts like the task does."""
    text = str(answer or "").strip()
    if not text:
        return {}
    lowered = text.lower()
    for label, effect in _CHOICES_BY_KEY.get(key, ()):
        if label.lower() == lowered:
            return dict(effect)
    effects = _signals_for(key, text)
    if key == "data":
        picked: List[str] = []
        for effect in effects:
            for name in effect.get("points") or []:
                if str(name) not in picked:
                    picked.append(str(name))
        return {"points": picked} if picked else {}
    return dict(effects[0]) if effects else {}


def setup_questions(root: Any, task_text: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """S8 item 2: the questions this project still needs and what the task
    already says.  Returns ``(questions, pre_applied)``; both empty when the
    setup was already done or skipped, the folder holds a project, the user
    turned the review off, or the message is chat — a greeting or a plain
    question creates no project, so it is asked nothing.  Each question is
    ``{"key", "question", "choices"}``; *pre_applied* maps the question key
    to the effects the task already speaks for."""
    entry = _profiles.project_entry(root)
    if entry.get("setup") in ("done", "skipped"):
        return [], {}
    if entry.get("off") is True:
        return [], {}
    if not folder_is_empty(root):
        return [], {}
    if not _starts_a_project(task_text):
        return [], {}
    signals = {key: _signals_for(key, task_text) for key, _question, _choices in _SETUP_QUESTIONS}
    questions: List[Dict[str, Any]] = []
    for key, question, choices in _SETUP_QUESTIONS:
        if signals[key]:
            continue  # what the task says already is not asked
        if key == "what" and _profiles._stored_profile_ids(entry):
            continue  # a profile already stands: nothing to ask
        questions.append(
            {"key": key, "question": question, "choices": [label for label, _ in choices]}
        )
    pre: Dict[str, Any] = {key: effects for key, effects in signals.items() if effects}
    return questions, pre


def apply_setup_answers(
    root: Any,
    answers: Dict[str, str],
    pre: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """S8 item 2: store the answers to the empty-folder questions.  A
    profile is chosen (source ``chosen``, additive), the answered points are
    added to what already counts — never removed — and the audience is
    stored; the setup is marked done.  Free text is parsed by the same
    signals as the task scan.  Returns the stored entry.  S8 review, point 2:
    the entry is read, merged and stored on the file's fresh content inside
    the one locked read-modify-write."""
    from src.core.user_prefs import update_prefs

    pre = pre or {}
    known = _profiles.points()
    chosen: List[str] = []
    extra_points: List[str] = []
    audience = ""
    for key, _question, _choices in _SETUP_QUESTIONS:
        effects = list(pre.get(key) or [])
        if not effects and answers.get(key):
            effect = _effect_of_answer(key, answers[key])
            if effect:
                effects = [effect]
        for effect in effects:
            candidate = str(effect.get("profile") or "")
            if candidate and _profiles.profile(candidate) is not None and candidate not in chosen:
                chosen.append(candidate)
            for name in effect.get("points") or []:
                name = str(name)
                if name in known and name not in extra_points:
                    extra_points.append(name)
            if effect.get("audience") and not audience:
                audience = str(effect["audience"])

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(_profiles._entry_from_data(data, root))
        # 1. the profiles: chosen, additive, never removed.
        if chosen:
            stored = entry.get("profiles")
            plist = (
                [dict(one) for one in stored if isinstance(one, dict)]
                if isinstance(stored, list)
                else []
            )
            have = {str(one.get("id") or "") for one in plist}
            today = date.today().isoformat()
            for pid in chosen:
                if pid not in have:
                    plist.append({"id": pid, "source": "chosen", "since": today})
                    have.add(pid)
            entry["profiles"] = plist
            entry["profile"] = chosen[0]
        # 2. the points: added to what already counts under the new entry, so
        #    nothing is removed; the explicit list grows (S8: never removed).
        if extra_points:
            merged = [name for name in _profiles._effective_required_entry(entry) if name in known]
            for name in extra_points:
                if name not in merged:
                    merged.append(name)
            entry["required"] = merged
        # 3. the audience and the marker.
        if audience:
            entry["audience"] = audience[:200]
        entry["setup"] = "done"
        _profiles._put_entry_in_data(data, root, entry)
        return data

    saved = update_prefs(_apply)
    return dict(_profiles._entry_from_data(saved if isinstance(saved, dict) else {}, root))


def skip_setup_questions(root: Any) -> Dict[str, Any]:
    """S8 item 2: ``Esc`` skipped the questions — the safe setting stands
    (the defaults apply) and the project is not asked again.  S8 review,
    point 2: the marker is stored on the file's fresh content inside the
    one locked read-modify-write."""
    from src.core.user_prefs import update_prefs

    def _apply(data: Dict[str, Any]) -> Dict[str, Any]:
        entry = dict(_profiles._entry_from_data(data, root))
        entry["setup"] = "skipped"
        _profiles._put_entry_in_data(data, root, entry)
        return data

    saved = update_prefs(_apply)
    return dict(_profiles._entry_from_data(saved if isinstance(saved, dict) else {}, root))


__all__ = [
    "apply_setup_answers",
    "folder_is_empty",
    "setup_questions",
    "skip_setup_questions",
]
