"""Runs of the command line are conversations like those of the window (FE30-8)."""

from __future__ import annotations

import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)


def save_run(workdir: Optional[str], messages: List[Dict[str, Any]], result: Any, usage: Mapping[str, Any], session_id: str = "") -> None:
    """Store the messages of a run with its answer, for ``session list``, ``--resume-session`` and ``--continue``."""
    from src.core.session_snapshot import StoredSession, save_session

    answer = str(result.get("assistant_message") or "") if isinstance(result, Mapping) else ""
    talk = [
        {"role": message["role"], "content": message["content"]}
        for message in messages if message.get("role") in ("user", "assistant") and isinstance(message.get("content"), str)
    ]
    if not talk:
        return
    if answer:
        talk.append({"role": "assistant", "content": answer})
    first = next((" ".join(one["content"].split()) for one in talk if one["role"] == "user"), "")
    try:
        save_session(StoredSession(
            version=1, session_id=session_id or str(uuid.uuid4()), task_name=first[:60],
            working_dir=str(Path(workdir or ".").resolve()), messages=talk, message_count=len(talk),
            turn_count=int(usage.get("turns") or 0), input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0), created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        ))
    except Exception as exc:  # noqa: BLE001 -- the run is done; its answer counts
        logger.warning("the conversation could not be saved: %s", type(exc).__name__)


__all__ = ["save_run"]
