"""A script passed as ``python - <<'EOF'`` becomes ``python -c`` (FA26-77).

Models often test an idea that way.  Without a shell it was refused, and the model then
wrote a file, ran it and deleted it.  The new text means the same and is what every check
and every approval sees afterwards, so nothing gets through that ``python -c`` would not.
"""

from __future__ import annotations

import re
import shlex

_SCRIPT = re.compile(
    r"(?P<before>(?:[^\n<]*&&\s*)?)(?P<program>python3?|py|node)(?:[ \t]+-)?[ \t]*"
    r"<<[ \t]*(?P<quote>['\"]?)(?P<tag>\w+)(?P=quote)(?P<after>[^\n<]*)\n(?P<body>.*?)\n(?P=tag)[ \t]*\s*",
    re.DOTALL,
)
_MOST_CHARS = 20_000  # a command line on Windows holds 32,767


def script_as_argument(command: str) -> str:
    """*command* without its here-document; unchanged when it is anything else."""
    if "<<" not in command or len(command) > _MOST_CHARS:
        return command
    found = _SCRIPT.fullmatch(command.strip().replace("\r\n", "\n"))
    if found is None:
        return command
    body = found["body"]
    if not found["quote"] and re.search(r"[$`\\]", body):
        return command  # the shell would change this text
    option = "-e" if found["program"] == "node" else "-c"
    return f"{found['before']}{found['program']} {option} {shlex.quote(body)}{found['after']}"


def deletion_hint(command: str) -> str:
    """What to use instead, for a refused command that deletes files."""
    if re.search(r"(?:^|[;&|]\s*)(?:rm|rmdir|del)\s", command):
        return " To delete a file or a folder, use the delete_file tool."
    return ""


__all__ = ["deletion_hint", "script_as_argument"]
